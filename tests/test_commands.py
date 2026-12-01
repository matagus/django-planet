from io import StringIO
from unittest.mock import call, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from planet.models import Blog, Feed, Post
from planet.utils import md5_hash
from tests.factories import FeedFactory, PostFactory
from tests.helpers import mock_content_archiving, mock_parse_feed
from tests.mocks import _make_bozo_feed_data, _make_feed_data, _make_unreachable_feed_data, make_entry


class UpdateAllFeedsMetadataTest(TestCase):
    def test_stub_feed_gets_metadata_updated(self):
        """A stub feed (last_checked=None) should have title updated on first run."""
        feed = FeedFactory(title="example.com", last_checked=None)
        feed_data = _make_feed_data(title="Real Feed Title")

        with mock_parse_feed("planet_update_all_feeds", feed_data):
            call_command("planet_update_all_feeds")

        feed.refresh_from_db()
        self.assertEqual(feed.title, "Real Feed Title")

    def test_existing_feed_title_not_overwritten(self):
        """A feed with last_checked set should NOT have its title overwritten."""
        feed = FeedFactory(title="Existing Title", last_checked=timezone.now())
        feed_data = _make_feed_data(title="New Title From Feed")

        with mock_parse_feed("planet_update_all_feeds", feed_data):
            call_command("planet_update_all_feeds")

        feed.refresh_from_db()
        self.assertEqual(feed.title, "Existing Title")


class UpdateAllFeedsConditionalGetTest(TestCase):
    """The command must forward each feed's stored validators to parse_feed()."""

    def test_stored_etag_and_last_modified_are_forwarded(self):
        modified = timezone.now()
        feed = FeedFactory(etag="stored-etag", last_modified=modified)

        with mock_parse_feed("planet_update_all_feeds", _make_feed_data()) as mock_parse:
            call_command("planet_update_all_feeds")

        mock_parse.assert_called_once_with(feed.url, etag="stored-etag", modified=modified)

    def test_feed_without_validators_passes_none(self):
        feed = FeedFactory(etag=None, last_modified=None)

        with mock_parse_feed("planet_update_all_feeds", _make_feed_data()) as mock_parse:
            call_command("planet_update_all_feeds")

        mock_parse.assert_called_once_with(feed.url, etag=None, modified=None)

    def test_each_active_feed_is_parsed_with_its_own_url_and_validators(self):
        first = FeedFactory(etag="etag-1")
        second = FeedFactory(etag="etag-2")
        FeedFactory(is_active=False)  # inactive feeds must not be fetched

        with mock_parse_feed("planet_update_all_feeds", _make_feed_data()) as mock_parse:
            call_command("planet_update_all_feeds")

        self.assertEqual(
            mock_parse.call_args_list,
            [
                call(first.url, etag="etag-1", modified=None),
                call(second.url, etag="etag-2", modified=None),
            ],
        )


class UpdateAllFeedsErrorHandlingTest(TestCase):
    def test_fetch_exception_is_caught_and_continues(self):
        """A feed that raises during parse_feed should not abort the whole run."""
        FeedFactory()
        with mock_parse_feed("planet_update_all_feeds", side_effect=Exception("connection error")):
            # Should not raise
            call_command("planet_update_all_feeds")

    def test_304_skips_post_creation(self):
        """A 304 Not Modified response should call mark_checked() and create no posts."""
        feed = FeedFactory(last_checked=timezone.now())
        feed_data = _make_feed_data()
        feed_data.status = 304

        with mock_parse_feed("planet_update_all_feeds", feed_data):
            call_command("planet_update_all_feeds")

        self.assertEqual(Post.objects.count(), 0)
        feed.refresh_from_db()
        self.assertIsNotNone(feed.last_checked)

    def test_bozo_feed_without_entries_is_skipped(self):
        """A URL that answers 200 with a non-feed should log a warning and create nothing."""
        feed = FeedFactory()
        feed_data = _make_bozo_feed_data(href=feed.url)

        with (
            mock_parse_feed("planet_update_all_feeds", feed_data),
            self.assertLogs("planet.management.commands.planet_update_all_feeds", level="WARNING") as logs,
        ):
            call_command("planet_update_all_feeds")

        self.assertIn("bozo error", logs.output[0])
        self.assertEqual(Post.objects.count(), 0)
        feed.refresh_from_db()
        self.assertIsNone(feed.last_checked)

    def test_entry_with_no_url_is_skipped(self):
        """Entries that have no 'link' should be silently skipped."""
        feed = FeedFactory(last_checked=timezone.now())
        feed_data = _make_feed_data()
        feed_data.entries = [make_entry(link="", title="No URL entry")]

        with mock_parse_feed("planet_update_all_feeds", feed_data):
            call_command("planet_update_all_feeds")

        self.assertEqual(Post.objects.count(), 0)

    def test_entry_whose_url_already_exists_is_skipped(self):
        """A URL already imported under another feed must not be duplicated or raise."""
        existing_url = "https://example.com/already-imported"
        feed = FeedFactory(last_checked=timezone.now())
        # Only this feed is active, so the run visits it alone.
        existing_feed = FeedFactory(is_active=False)
        PostFactory(feed=existing_feed, url=existing_url, guid=md5_hash(existing_url))
        feed_data = _make_feed_data()
        feed_data.entries = [make_entry(link=existing_url, title="Duplicate Post")]

        with mock_parse_feed("planet_update_all_feeds", feed_data):
            call_command("planet_update_all_feeds")

        self.assertEqual(Post.objects.count(), 1)
        self.assertEqual(Post.objects.get().feed, existing_feed)

    def test_skipped_entries_do_not_stop_the_valid_ones(self):
        """Entries without a URL and already-known URLs are skipped; the rest are still created."""
        existing_url = "https://example.com/already-imported"
        feed = FeedFactory(last_checked=timezone.now())
        # Only this feed is active, so the run visits it alone.
        PostFactory(feed=FeedFactory(is_active=False), url=existing_url, guid=md5_hash(existing_url))
        feed_data = _make_feed_data()
        feed_data.entries = [
            make_entry(link="", title="No URL entry"),
            make_entry(link=existing_url, title="Duplicate Post"),
            make_entry(link="https://example.com/valid", title="Valid Post"),
        ]

        with mock_parse_feed("planet_update_all_feeds", feed_data):
            call_command("planet_update_all_feeds")

        self.assertEqual(Post.objects.for_feed(feed).count(), 1)
        self.assertTrue(Post.objects.filter(url="https://example.com/valid").exists())
        feed.refresh_from_db()
        self.assertIsNotNone(feed.last_checked)

    def test_fetch_original_content_called_for_new_posts(self):
        """When FETCH_ORIGINAL_CONTENT is True, fetch_post_content() is called for each new post."""
        feed = FeedFactory(last_checked=None)
        entry_url = "https://example.com/new-post"
        feed_data = _make_feed_data()
        feed_data.entries = [
            make_entry(
                link=entry_url,
                title="New Post",
                summary="content",
                published_parsed=None,
                tags=[],
                author_detail=None,
            )
        ]

        with (
            mock_parse_feed("planet_update_all_feeds", feed_data),
            mock_content_archiving("planet_update_all_feeds") as mock_fetch,
        ):
            call_command("planet_update_all_feeds")

        self.assertEqual(mock_fetch.call_args_list, [call(entry_url)])
        self.assertEqual(Post.objects.filter(original_content="<p>content</p>").count(), Post.objects.count())


class UpdateAllFeedsRetryArchivingTest(TestCase):
    def setUp(self):
        self.feed = FeedFactory(last_checked=timezone.now())
        self.post = PostFactory(
            feed=self.feed, url="https://example.com/known", guid=md5_hash("https://example.com/known")
        )
        self.feed_data = _make_feed_data()
        self.feed_data.entries = [make_entry(link=self.post.url, title="Known post")]

    def test_retries_posts_missing_original_content_even_without_new_posts(self):
        with (
            mock_parse_feed("planet_update_all_feeds", self.feed_data),
            mock_content_archiving("planet_update_all_feeds", fetched="<p>retried</p>") as mock_fetch,
        ):
            call_command("planet_update_all_feeds")

        mock_fetch.assert_called_once_with(self.post.url)
        self.post.refresh_from_db()
        self.assertEqual(self.post.original_content, "<p>retried</p>")

    def test_no_backfill_skips_old_posts_without_new_posts(self):
        with (
            mock_parse_feed("planet_update_all_feeds", self.feed_data),
            mock_content_archiving("planet_update_all_feeds") as mock_fetch,
        ):
            call_command("planet_update_all_feeds", "--no-backfill")

        mock_fetch.assert_not_called()
        self.post.refresh_from_db()
        self.assertIsNone(self.post.original_content)

    def test_no_backfill_still_fetches_new_posts(self):
        new_url = "https://example.com/brand-new"
        self.feed_data.entries.append(make_entry(link=new_url, title="Brand new post"))

        with (
            mock_parse_feed("planet_update_all_feeds", self.feed_data),
            mock_content_archiving("planet_update_all_feeds") as mock_fetch,
        ):
            call_command("planet_update_all_feeds", "--no-backfill")

        mock_fetch.assert_called_once_with(new_url)
        self.post.refresh_from_db()
        self.assertIsNone(self.post.original_content)
        self.assertEqual(Post.objects.get(url=new_url).original_content, "<p>content</p>")


class FetchPostContentCommandTest(TestCase):
    def test_backfills_only_posts_missing_original_content(self):
        missing = PostFactory.create_batch(size=2)
        already_fetched = PostFactory(original_content="<p>kept</p>")

        with patch("planet.models.fetch_post_content", return_value="<p>new</p>") as mock_fetch:
            call_command("planet_fetch_post_content")

        # The command does not promise an order, only which posts get fetched.
        self.assertCountEqual(mock_fetch.call_args_list, [call(post.url) for post in missing])
        for post in missing:
            post.refresh_from_db()
            self.assertEqual(post.original_content, "<p>new</p>")
        already_fetched.refresh_from_db()
        self.assertEqual(already_fetched.original_content, "<p>kept</p>")

    def test_feed_and_limit_options_narrow_the_queryset(self):
        feed = FeedFactory()
        PostFactory.create_batch(size=3, feed=feed)
        PostFactory()  # another feed's post

        with patch("planet.models.fetch_post_content", return_value="x") as mock_fetch:
            call_command("planet_fetch_post_content", feed=feed.pk, limit=2)

        fetched_urls = {c.args[0] for c in mock_fetch.call_args_list}
        self.assertEqual(len(fetched_urls), 2)
        self.assertTrue(fetched_urls <= set(Post.objects.for_feed(feed).values_list("url", flat=True)))
        self.assertEqual(Post.objects.for_feed(feed).filter(original_content="x").count(), 2)

    def test_nonexistent_feed_id_processes_nothing(self):
        PostFactory()  # a post that must not be touched

        with patch("planet.models.fetch_post_content") as mock_fetch:
            out = StringIO()
            call_command("planet_fetch_post_content", feed=99999, stdout=out)

        mock_fetch.assert_not_called()
        self.assertIn("0/0", out.getvalue())

    def test_empty_queue_is_a_noop_and_reports_zero(self):
        PostFactory(original_content="<p>already archived</p>")

        with patch("planet.models.fetch_post_content") as mock_fetch:
            out = StringIO()
            call_command("planet_fetch_post_content", stdout=out)

        mock_fetch.assert_not_called()
        self.assertIn("Done: fetched content for 0/0 posts.", out.getvalue())

    def test_reports_processed_and_total_counts(self):
        PostFactory.create_batch(size=2)

        with patch("planet.models.fetch_post_content", return_value="x") as mock_fetch:
            out = StringIO()
            call_command("planet_fetch_post_content", limit=1, stdout=out)

        mock_fetch.assert_called_once()  # limit=1 must fetch exactly one post
        self.assertIn("Done: fetched content for 1/1 posts.", out.getvalue())

    def test_sleeps_between_requests_when_delay_set(self):
        PostFactory.create_batch(size=2)

        with (
            patch("planet.managers.PLANET_CONFIG", {"FETCH_CONTENT_DELAY": 3}),
            patch("planet.models.fetch_post_content", return_value="x"),
            patch("planet.managers.time.sleep") as mock_sleep,
        ):
            call_command("planet_fetch_post_content")

        mock_sleep.assert_called_with(3)
        self.assertEqual(mock_sleep.call_count, 2)


class AddFeedCommandTestCase(TestCase):
    def test_add_feed_already_exists_logs_warning_no_exception(self):
        """Re-running planet_add_feed on an existing feed warns and reports, without IntegrityError or duplicates."""
        url = "https://fly.io/django-beats/feed.xml"
        feed_data = _make_feed_data()
        feed_data.href = url
        feed_data.feed["id"] = "urn:something:different"

        with mock_parse_feed("planet_add_feed", feed_data) as mock_parse:
            call_command("planet_add_feed", url)
            self.assertEqual(Feed.objects.count(), 1)

            # Second invocation must not raise IntegrityError and must not duplicate.
            out = StringIO()
            with self.assertLogs("planet.management.commands.planet_add_feed", level="WARNING") as cm:
                call_command("planet_add_feed", url, stdout=out)

        self.assertTrue(any("already exists" in line for line in cm.output))
        self.assertIn("already exists", out.getvalue())
        self.assertEqual(Feed.objects.count(), 1)
        self.assertEqual(mock_parse.call_args_list, [call(url), call(url)])

    def test_add_feed_skips_entries_whose_url_already_exists(self):
        """planet_add_feed skips entries whose URL already exists in another feed, without raising."""
        existing_url = "https://example.com/already-imported"
        existing_feed = FeedFactory()
        PostFactory(feed=existing_feed, url=existing_url, guid=md5_hash(existing_url))

        feed_data = _make_feed_data()
        feed_data.entries = [make_entry(link=existing_url, title="Duplicate Post")]

        with mock_parse_feed("planet_add_feed", feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")

        self.assertEqual(Post.objects.count(), 1)

    def test_add_feed_skips_entries_without_url_and_creates_the_rest(self):
        """Entries with no link are skipped (create_with_authors returns None); valid ones are created."""
        feed_data = _make_feed_data()
        feed_data.entries = [
            make_entry(link="", title="No URL entry"),
            make_entry(link="https://example.com/valid", title="Valid Post"),
        ]

        with mock_parse_feed("planet_add_feed", feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")

        self.assertEqual(Post.objects.count(), 1)
        self.assertTrue(Post.objects.filter(url="https://example.com/valid").exists())

    def test_add_feed_fetches_original_content_when_enabled(self):
        """With FETCH_ORIGINAL_CONTENT enabled, planet_add_feed archives content for the new posts."""
        feed_data = _make_feed_data()
        feed_data.entries = [make_entry(link="https://example.com/new", title="New Post")]
        with (
            mock_parse_feed("planet_add_feed", feed_data),
            mock_content_archiving("planet_add_feed", fetched="<p>archived</p>") as mock_fetch,
        ):
            call_command("planet_add_feed", "https://example.com/feed.xml")

        mock_fetch.assert_called_once_with("https://example.com/new")
        self.assertEqual(Post.objects.get().original_content, "<p>archived</p>")


class AddFeedUnreachableUrlTest(TestCase):
    """A URL that cannot be fetched must fail cleanly, not with a raw traceback."""

    def test_raises_command_error_mentioning_the_url(self):
        url = "https://example.invalid/feed.xml"
        feed_data = _make_unreachable_feed_data()
        with mock_parse_feed("planet_add_feed", feed_data):
            with self.assertRaises(CommandError) as ctx:
                call_command("planet_add_feed", url)
        self.assertIn(url, str(ctx.exception))

    def test_creates_nothing(self):
        feed_data = _make_unreachable_feed_data()
        with mock_parse_feed("planet_add_feed", feed_data):
            with self.assertRaises(CommandError):
                call_command("planet_add_feed", "https://example.invalid/feed.xml")
        self.assertFalse(Blog.objects.exists())
        self.assertFalse(Feed.objects.exists())
        self.assertFalse(Post.objects.exists())

    def test_parse_feed_exception_still_raises_command_error(self):
        with mock_parse_feed("planet_add_feed", side_effect=OSError("boom")):
            with self.assertRaises(CommandError):
                call_command("planet_add_feed", "https://example.com/feed.xml")


class AddFeedNonFeedUrlTest(TestCase):
    """A URL that answers with something other than a feed must be rejected.

    ``planet_update_all_feeds`` already skips bozo results with no entries;
    ``planet_add_feed`` used to report success and store an empty junk feed.
    """

    def test_raises_command_error_mentioning_the_url(self):
        url = "https://example.com/not-a-feed.html"
        feed_data = _make_bozo_feed_data(href=url)
        with mock_parse_feed("planet_add_feed", feed_data):
            with self.assertRaises(CommandError) as ctx:
                call_command("planet_add_feed", url)
        self.assertIn(url, str(ctx.exception))

    def test_creates_no_blog_feed_or_post(self):
        feed_data = _make_bozo_feed_data()
        with mock_parse_feed("planet_add_feed", feed_data):
            with self.assertRaises(CommandError):
                call_command("planet_add_feed", "https://example.com/not-a-feed.html")
        self.assertFalse(Blog.objects.exists())
        self.assertFalse(Feed.objects.exists())
        self.assertFalse(Post.objects.exists())

    def test_bozo_with_entries_is_still_imported(self):
        """Feeds with recoverable markup errors are common; entries mean usable data."""
        feed_data = _make_bozo_feed_data()
        feed_data.entries = [make_entry(title="Post")]
        with mock_parse_feed("planet_add_feed", feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")
        self.assertEqual(Post.objects.count(), 1)

    def test_valid_feed_without_bozo_is_unaffected(self):
        feed_data = _make_feed_data(title="Real Feed")
        feed_data.entries = [make_entry(title="Post")]
        with mock_parse_feed("planet_add_feed", feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")
        self.assertEqual(Feed.objects.count(), 1)
        self.assertEqual(Post.objects.count(), 1)
