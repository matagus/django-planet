import logging

from django.core.management.base import CommandError, LabelCommand
from django.utils.translation import gettext as _t
from django.utils.translation import gettext_lazy as _
from django.db import transaction

from planet.backends import get_post_filter_backend
from planet.models import Blog, Feed, Post
from planet.settings import PLANET_CONFIG
from planet.utils import parse_feed

logger = logging.getLogger(__name__)


class Command(LabelCommand):
    help = _("Add a new feed to the database")
    label = "url"

    def handle_label(self, label, **options):
        feed_url = label
        logger.info("Adding feed: %s", feed_url)

        try:
            feed_data = parse_feed(feed_url)
        except Exception as e:
            raise CommandError(_t("Error retrieving feed %(url)s: %(error)s") % {"url": feed_url, "error": e})

        # feedparser reports fetch failures as a bozo result instead of raising, and
        # leaves out `href` entirely -- reading it later would blow up with AttributeError.
        if not getattr(feed_data, "href", None):
            raise CommandError(
                _t("Error retrieving feed %(url)s: %(error)s")
                % {"url": feed_url, "error": getattr(feed_data, "bozo_exception", _t("no response from server"))}
            )

        # A bozo result with no entries means the URL did not serve a usable feed
        # (an HTML page, a login wall, ...). Same rule as planet_update_all_feeds.
        if feed_data.bozo and not feed_data.entries:
            raise CommandError(
                _t("%(url)s is not a valid feed: %(error)s")
                % {"url": feed_url, "error": getattr(feed_data, "bozo_exception", _t("no entries found"))}
            )

        blog, created = Blog.objects.get_or_create_from_feed(feed_data)
        logger.info("Blog %r (created=%s)", blog, created)

        try:
            feed = Feed.objects.get_by_url(feed_url)
            logger.warning("Feed already exists: %s", feed_url)
            self.stdout.write(_t("Feed for url=%(url)s already exists!") % {"url": feed.url})
        except Feed.DoesNotExist:
            new_posts = 0
            with transaction.atomic():
                feed = Feed.objects.create_from(feed_data, blog=blog)
                post_filter = get_post_filter_backend()
                entries = post_filter.filter_entries(feed_data.entries, feed)
                for entry in entries:
                    post = Post.objects.create_with_authors(entry, feed)
                    if post is not None:
                        new_posts += 1

            if PLANET_CONFIG["FETCH_ORIGINAL_CONTENT"]:
                Post.objects.for_feed(feed).fetch_original_content()

            logger.info("Feed %s created with %d posts.", feed.url, new_posts)
            self.stdout.write(_t("Feed for url=%(url)s was successfully created!") % {"url": feed.url})
