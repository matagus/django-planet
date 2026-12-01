import logging

from django.core.management.base import BaseCommand
from django.utils.translation import gettext_lazy as _
from django.db import transaction

from planet.backends import get_post_filter_backend
from planet.models import Feed, Post
from planet.settings import PLANET_CONFIG
from planet.utils import parse_feed

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = _("Update all active feeds")

    def add_arguments(self, parser):
        parser.add_argument(
            "--no-backfill",
            action="store_true",
            help=_("Only fetch original content for new posts; skip retrying older posts whose content is missing."),
        )

    def handle(self, *args, **options):
        post_filter = get_post_filter_backend()
        total = Feed.objects.active().count()
        logger.info("Starting feed update: %d active feeds.", total)

        feeds_checked = 0
        total_posts = 0
        errors = 0

        for feed in Feed.objects.active().iterator():
            try:
                feed_data = parse_feed(feed.url, etag=feed.etag, modified=feed.last_modified)
            except Exception as exc:
                logger.error("Error fetching feed %s: %s", feed.url, exc)
                errors += 1
                continue

            if getattr(feed_data, "status", None) == 304:
                logger.info("Feed %s not modified (304), skipping.", feed.url)
                feed.mark_checked()
                feeds_checked += 1
                continue

            if feed_data.bozo and not feed_data.entries:
                logger.warning("Feed %s returned bozo error: %s", feed.url, feed_data.bozo_exception)
                continue

            new_posts = 0
            new_post_ids = []
            with transaction.atomic():
                if feed.last_checked is None:
                    feed.update_metadata(feed_data)
                    feed.blog.update_metadata(feed_data)

                entries = post_filter.filter_entries(feed_data.entries, feed)
                for entry in entries:
                    # create_with_authors() already skips entries with no URL and URLs already stored.
                    post = Post.objects.create_with_authors(entry, feed)
                    if post is not None:
                        logger.debug("New post: %r (feed=%s)", entry.get("title"), feed.url)
                        new_posts += 1
                        new_post_ids.append(post.pk)

                feed.mark_checked(feed_data)

            if PLANET_CONFIG["FETCH_ORIGINAL_CONTENT"]:
                pending = Post.objects.for_feed(feed).filter(original_content__isnull=True)
                if options["no_backfill"]:
                    pending = pending.filter(pk__in=new_post_ids)
                # Without the flag, this also retries posts whose earlier fetch failed.
                pending.fetch_original_content()

            feeds_checked += 1
            total_posts += new_posts
            if new_posts > 0:
                logger.info("Feed %s: %d new post(s).", feed.url, new_posts)
            else:
                logger.debug("Feed %s: no new posts.", feed.url)

        logger.info(
            "Feed update complete: %d feeds checked, %d new posts, %d errors.", feeds_checked, total_posts, errors
        )
