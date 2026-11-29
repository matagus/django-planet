from io import StringIO
from unittest.mock import MagicMock, call, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from planet.models import Author, Blog, Feed, Post, PostAuthorData
from planet.utils import md5_hash
from tests.factories import FeedFactory, PostFactory
from tests.mocks import _make_bozo_feed_data, _make_feed_data, _make_unreachable_feed_data


class CreateAuthorsForPostTest(TestCase):
    def test_creates_author_and_link(self):
        post = PostFactory()
        Post.objects.create_authors_for_post(post, [{"name": "Jane Doe"}])
        self.assertEqual(PostAuthorData.objects.filter(post=post).count(), 1)
        self.assertTrue(Author.objects.filter(name="Jane Doe").exists())

    def test_skips_missing_name_key(self):
        post = PostFactory()
        Post.objects.create_authors_for_post(post, [{"email": "x@example.com"}])
        self.assertEqual(PostAuthorData.objects.filter(post=post).count(), 0)

    def test_skips_empty_name(self):
        post = PostFactory()
        Post.objects.create_authors_for_post(post, [{"name": "   "}])
        self.assertEqual(PostAuthorData.objects.filter(post=post).count(), 0)

    def test_handles_empty_authors_list(self):
        post = PostFactory()
        Post.objects.create_authors_for_post(post, [])
        self.assertEqual(PostAuthorData.objects.filter(post=post).count(), 0)

    def test_deduplicates_authors_via_get_or_create(self):
        post = PostFactory()
        Post.objects.create_authors_for_post(post, [{"name": "Alice"}, {"name": "Alice"}])
        self.assertEqual(Author.objects.filter(name="Alice").count(), 1)


class FeedModelDeadCodeRemovedTest(TestCase):
    def test_no_should_update_method(self):
        self.assertFalse(hasattr(Feed, "should_update"))

    def test_no_retrieve_and_update_method(self):
        self.assertFalse(hasattr(Feed, "retrieve_and_update"))


class UpdateAllFeedsMetadataTest(TestCase):
    def test_stub_feed_gets_metadata_updated(self):
        """A stub feed (last_checked=None) should have title updated on first run."""
        feed = FeedFactory(title="example.com", last_checked=None)
        feed_data = _make_feed_data(title="Real Feed Title")

        with patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data):
            call_command("planet_update_all_feeds")

        feed.refresh_from_db()
        self.assertEqual(feed.title, "Real Feed Title")

    def test_existing_feed_title_not_overwritten(self):
        """A feed with last_checked set should NOT have its title overwritten."""
        feed = FeedFactory(title="Existing Title", last_checked=timezone.now())
        feed_data = _make_feed_data(title="New Title From Feed")

        with patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data):
            call_command("planet_update_all_feeds")

        feed.refresh_from_db()
        self.assertEqual(feed.title, "Existing Title")


class UpdateAllFeedsErrorHandlingTest(TestCase):
    def test_fetch_exception_is_caught_and_continues(self):
        """A feed that raises during parse_feed should not abort the whole run."""
        FeedFactory()
        with patch(
            "planet.management.commands.planet_update_all_feeds.parse_feed",
            side_effect=Exception("connection error"),
        ):
            # Should not raise
            call_command("planet_update_all_feeds")

    def test_304_skips_post_creation(self):
        """A 304 Not Modified response should call mark_checked() and create no posts."""
        feed = FeedFactory(last_checked=timezone.now())
        feed_data = _make_feed_data()
        feed_data.status = 304

        with patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data):
            call_command("planet_update_all_feeds")

        self.assertEqual(Post.objects.count(), 0)
        feed.refresh_from_db()
        self.assertIsNotNone(feed.last_checked)

    def test_bozo_feed_without_entries_is_skipped(self):
        """A URL that answers 200 with a non-feed should log a warning and create nothing."""
        feed = FeedFactory()
        feed_data = _make_bozo_feed_data(href=feed.url)

        with (
            patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data),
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
        feed_data.entries = [{"title": "No URL entry", "link": ""}]

        with patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data):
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
        feed_data.entries = [{"link": existing_url, "title": "Duplicate Post", "authors": []}]

        with patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data):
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
            {"link": "", "title": "No URL entry", "authors": []},
            {"link": existing_url, "title": "Duplicate Post", "authors": []},
            {"link": "https://example.com/valid", "title": "Valid Post", "authors": []},
        ]

        with patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data):
            call_command("planet_update_all_feeds")

        self.assertEqual(Post.objects.for_feed(feed).count(), 1)
        self.assertTrue(Post.objects.filter(url="https://example.com/valid").exists())
        feed.refresh_from_db()
        self.assertIsNotNone(feed.last_checked)

    def test_add_feed_already_exists_logs_warning_no_exception(self):
        """planet_add_feed should report 'already exists' (no IntegrityError) when re-run on an existing feed."""
        url = "https://fly.io/django-beats/feed.xml"
        feed_data = _make_feed_data()
        feed_data.href = url
        feed_data.feed["id"] = "urn:something:different"

        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            call_command("planet_add_feed", url)
            initial_count = Feed.objects.count()
            self.assertEqual(initial_count, 1)

            # Second invocation must not raise IntegrityError and must not duplicate.
            call_command("planet_add_feed", url)

        self.assertEqual(Feed.objects.count(), initial_count)

    def test_fetch_original_content_called_for_new_posts(self):
        """When FETCH_ORIGINAL_CONTENT is True, fetch_post_content() is called for each new post."""
        feed = FeedFactory(last_checked=None)
        entry_url = "https://example.com/new-post"
        feed_data = _make_feed_data()
        feed_data.entries = [
            {
                "link": entry_url,
                "title": "New Post",
                "summary": "content",
                "published_parsed": None,
                "tags": [],
                "authors": [],
                "author_detail": None,
            }
        ]

        patched_config = {"FETCH_ORIGINAL_CONTENT": True, "FETCH_CONTENT_DELAY": 0}
        with (
            patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=feed_data),
            patch("planet.management.commands.planet_update_all_feeds.PLANET_CONFIG", patched_config),
            patch("planet.managers.PLANET_CONFIG", patched_config),
            patch("planet.models.fetch_post_content", return_value="<p>content</p>") as mock_fetch,
        ):
            call_command("planet_update_all_feeds")

        self.assertEqual(mock_fetch.call_count, Post.objects.count())
        self.assertEqual(Post.objects.filter(original_content="<p>content</p>").count(), Post.objects.count())


class UpdateAllFeedsRetryArchivingTest(TestCase):
    def setUp(self):
        self.feed = FeedFactory(last_checked=timezone.now())
        self.post = PostFactory(
            feed=self.feed, url="https://example.com/known", guid=md5_hash("https://example.com/known")
        )
        self.feed_data = _make_feed_data()
        self.feed_data.entries = [{"link": self.post.url, "title": "Known post", "authors": []}]
        self.patched_config = {"FETCH_ORIGINAL_CONTENT": True, "FETCH_CONTENT_DELAY": 0}

    def test_retries_posts_missing_original_content_even_without_new_posts(self):
        with (
            patch("planet.management.commands.planet_update_all_feeds.parse_feed", return_value=self.feed_data),
            patch("planet.management.commands.planet_update_all_feeds.PLANET_CONFIG", self.patched_config),
            patch("planet.models.fetch_post_content", return_value="<p>retried</p>") as mock_fetch,
        ):
            call_command("planet_update_all_feeds")

        mock_fetch.assert_called_once_with(self.post.url)
        self.post.refresh_from_db()
        self.assertEqual(self.post.original_content, "<p>retried</p>")


class FetchPostContentCommandTest(TestCase):
    def test_backfills_only_posts_missing_original_content(self):
        missing = PostFactory.create_batch(size=2)
        already_fetched = PostFactory(original_content="<p>kept</p>")

        with patch("planet.models.fetch_post_content", return_value="<p>new</p>") as mock_fetch:
            call_command("planet_fetch_post_content")

        self.assertEqual(mock_fetch.call_count, 2)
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

        self.assertEqual(mock_fetch.call_count, 2)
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

        with patch("planet.models.fetch_post_content", return_value="x"):
            out = StringIO()
            call_command("planet_fetch_post_content", limit=1, stdout=out)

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

    def test_add_feed_skips_entries_whose_url_already_exists(self):
        """planet_add_feed skips entries whose URL already exists in another feed, without raising."""
        existing_url = "https://example.com/already-imported"
        existing_feed = FeedFactory()
        PostFactory(feed=existing_feed, url=existing_url, guid=md5_hash(existing_url))

        feed_data = _make_feed_data()
        feed_data.entries = [{"link": existing_url, "title": "Duplicate Post", "authors": []}]

        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")

        self.assertEqual(Post.objects.count(), 1)

    def test_add_feed_skips_entries_without_url_and_creates_the_rest(self):
        """Entries with no link are skipped (create_with_authors returns None); valid ones are created."""
        feed_data = _make_feed_data()
        feed_data.entries = [
            {"link": "", "title": "No URL entry", "authors": []},
            {"link": "https://example.com/valid", "title": "Valid Post", "authors": []},
        ]

        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")

        self.assertEqual(Post.objects.count(), 1)
        self.assertTrue(Post.objects.filter(url="https://example.com/valid").exists())

    def test_add_feed_fetches_original_content_when_enabled(self):
        """With FETCH_ORIGINAL_CONTENT enabled, planet_add_feed archives content for the new posts."""
        feed_data = _make_feed_data()
        feed_data.entries = [{"link": "https://example.com/new", "title": "New Post", "authors": []}]
        patched_config = {"FETCH_ORIGINAL_CONTENT": True, "FETCH_CONTENT_DELAY": 0}

        with (
            patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data),
            patch("planet.management.commands.planet_add_feed.PLANET_CONFIG", patched_config),
            patch("planet.managers.PLANET_CONFIG", patched_config),
            patch("planet.models.fetch_post_content", return_value="<p>archived</p>") as mock_fetch,
        ):
            call_command("planet_add_feed", "https://example.com/feed.xml")

        mock_fetch.assert_called_once_with("https://example.com/new")
        self.assertEqual(Post.objects.get().original_content, "<p>archived</p>")


class AddFeedUnreachableUrlTest(TestCase):
    """A URL that cannot be fetched must fail cleanly, not with a raw traceback."""

    def test_raises_command_error_mentioning_the_url(self):
        url = "https://example.invalid/feed.xml"
        feed_data = _make_unreachable_feed_data()
        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            with self.assertRaises(CommandError) as ctx:
                call_command("planet_add_feed", url)
        self.assertIn(url, str(ctx.exception))

    def test_creates_nothing(self):
        feed_data = _make_unreachable_feed_data()
        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            with self.assertRaises(CommandError):
                call_command("planet_add_feed", "https://example.invalid/feed.xml")
        self.assertFalse(Blog.objects.exists())
        self.assertFalse(Feed.objects.exists())
        self.assertFalse(Post.objects.exists())

    def test_parse_feed_exception_still_raises_command_error(self):
        with patch("planet.management.commands.planet_add_feed.parse_feed", side_effect=OSError("boom")):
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
        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            with self.assertRaises(CommandError) as ctx:
                call_command("planet_add_feed", url)
        self.assertIn(url, str(ctx.exception))

    def test_creates_no_blog_feed_or_post(self):
        feed_data = _make_bozo_feed_data()
        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            with self.assertRaises(CommandError):
                call_command("planet_add_feed", "https://example.com/not-a-feed.html")
        self.assertFalse(Blog.objects.exists())
        self.assertFalse(Feed.objects.exists())
        self.assertFalse(Post.objects.exists())

    def test_bozo_with_entries_is_still_imported(self):
        """Feeds with recoverable markup errors are common; entries mean usable data."""
        feed_data = _make_bozo_feed_data()
        feed_data.entries = [{"link": "https://example.com/post", "title": "Post", "authors": []}]
        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")
        self.assertEqual(Post.objects.count(), 1)

    def test_valid_feed_without_bozo_is_unaffected(self):
        feed_data = _make_feed_data(title="Real Feed")
        feed_data.entries = [{"link": "https://example.com/post", "title": "Post", "authors": []}]
        with patch("planet.management.commands.planet_add_feed.parse_feed", return_value=feed_data):
            call_command("planet_add_feed", "https://example.com/feed.xml")
        self.assertEqual(Feed.objects.count(), 1)
        self.assertEqual(Post.objects.count(), 1)
