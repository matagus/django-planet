from unittest.mock import patch

from django.test import TestCase

from planet.models import Blog, Feed

from tests.factories import AuthorFactory, BlogFactory, FeedFactory, PostAuthorDataFactory, PostFactory
from tests.mocks import _make_feed_data


class SlugTestCase(TestCase):
    """get_slug() falls back to "no-title" when the title cannot be slugified."""

    def test_slug_is_slugified_title(self):
        post = PostFactory(title="Hello, World!")

        self.assertEqual(post.get_slug(), "hello-world")

    def test_unslugifiable_titles_fall_back_to_no_title(self):
        blog = BlogFactory(title="!!!")
        feed = FeedFactory(title="???")
        post = PostFactory(title="...")
        author = AuthorFactory(name="***")

        for obj in (blog, feed, post, author):
            with self.subTest(model=type(obj).__name__):
                self.assertEqual(obj.get_slug(), "no-title")

    def test_fallback_slug_still_produces_a_detail_url(self):
        post = PostFactory(title="!!!")

        self.assertIn("/no-title/", post.get_absolute_url())


class StrTestCase(TestCase):
    def test_blog_and_feed_show_title_and_url(self):
        feed = FeedFactory(title="My Feed", url="https://example.com/feed.xml")

        self.assertEqual(str(feed), "My Feed (https://example.com/feed.xml)")
        self.assertEqual(str(feed.blog), f"{feed.blog.title} ({feed.blog.url})")

    def test_post_shows_title_and_feed_title(self):
        post = PostFactory(title="My Post")

        self.assertEqual(str(post), f"My Post [{post.feed.title}]")

    def test_author_shows_name_and_email(self):
        author = AuthorFactory(name="Ada Lovelace", email="ada@example.com")

        self.assertEqual(str(author), "Ada Lovelace (ada@example.com)")

    def test_post_author_data_shows_author_role_and_post_title(self):
        # Direct test: admin changelists only render __str__ on Django >= 5.0,
        # so relying on admin tests leaves this uncovered on 4.2.
        author = AuthorFactory(name="Ada Lovelace")
        post = PostFactory(title="My Post")

        for is_contributor, role in ((False, "Author"), (True, "Contributor")):
            with self.subTest(is_contributor=is_contributor):
                data = PostAuthorDataFactory(post=post, author=author, is_contributor=is_contributor)
                self.assertEqual(str(data), f"Ada Lovelace ({role} - My Post)")


class FeedMarkCheckedTestCase(TestCase):
    def test_sets_last_checked_and_persists_it(self):
        feed = FeedFactory(last_checked=None)

        feed.mark_checked()

        feed.refresh_from_db()
        self.assertIsNotNone(feed.last_checked)

    def test_without_feed_data_the_etag_is_left_untouched(self):
        feed = FeedFactory(etag="old-etag", last_checked=None)

        feed.mark_checked()

        feed.refresh_from_db()
        self.assertEqual(feed.etag, "old-etag")

    def test_with_feed_data_the_etag_is_updated(self):
        feed = FeedFactory(etag="old-etag")
        feed_data = _make_feed_data()
        feed_data.get = lambda key, default=None: {"etag": "new-etag"}.get(key, default)

        feed.mark_checked(feed_data)

        feed.refresh_from_db()
        self.assertEqual(feed.etag, "new-etag")

    def test_only_the_intended_fields_are_saved(self):
        feed = FeedFactory(title="Stored Title")
        feed.title = "Unsaved Edit"

        with patch.object(Feed, "save", autospec=True) as mock_save:
            feed.mark_checked()

        mock_save.assert_called_once_with(feed, update_fields=["last_checked"])

    def test_with_feed_data_only_last_checked_and_etag_are_saved(self):
        feed = FeedFactory(title="Stored Title")
        feed.title = "Unsaved Edit"
        feed_data = _make_feed_data()

        with patch.object(Feed, "save", autospec=True) as mock_save:
            feed.mark_checked(feed_data)

        mock_save.assert_called_once_with(feed, update_fields=["last_checked", "etag"])


class FeedUpdateMetadataTestCase(TestCase):
    def setUp(self):
        self.feed = FeedFactory(title="Stub Title", subtitle=None, rights=None, language=None)

    def test_copies_metadata_from_the_parsed_feed(self):
        feed_data = _make_feed_data(title="Real Title", subtitle="A tagline")
        feed_data.feed.update({"rights": "CC-BY", "language": "en-US"})

        self.feed.update_metadata(feed_data)

        self.feed.refresh_from_db()
        self.assertEqual(self.feed.title, "Real Title")
        self.assertEqual(self.feed.subtitle, "A tagline")
        self.assertEqual(self.feed.rights, "CC-BY")
        self.assertEqual(self.feed.language, "en")  # normalized

    def test_only_the_metadata_fields_are_saved(self):
        feed_data = _make_feed_data(title="Real Title")

        with patch.object(Feed, "save", autospec=True) as mock_save:
            self.feed.update_metadata(feed_data)

        mock_save.assert_called_once_with(self.feed, update_fields=["title", "subtitle", "rights", "language"])

    def test_license_is_used_when_rights_is_missing(self):
        feed_data = _make_feed_data()
        feed_data.feed["license"] = "MIT"

        self.feed.update_metadata(feed_data)

        self.feed.refresh_from_db()
        self.assertEqual(self.feed.rights, "MIT")

    def test_rights_wins_over_license(self):
        feed_data = _make_feed_data()
        feed_data.feed.update({"rights": "CC-BY", "license": "MIT"})

        self.feed.update_metadata(feed_data)

        self.feed.refresh_from_db()
        self.assertEqual(self.feed.rights, "CC-BY")


class BlogUpdateMetadataTestCase(TestCase):
    def test_non_empty_title_replaces_the_stub_title(self):
        blog = BlogFactory(title="example.com")
        feed_data = _make_feed_data(title="Real Blog Title")

        blog.update_metadata(feed_data)

        blog.refresh_from_db()
        self.assertEqual(blog.title, "Real Blog Title")

    def test_empty_title_does_not_overwrite_the_existing_one(self):
        blog = BlogFactory(title="Curated Title")
        feed_data = _make_feed_data(title="")

        blog.update_metadata(feed_data)

        blog.refresh_from_db()
        self.assertEqual(blog.title, "Curated Title")

    def test_empty_title_skips_the_save_entirely(self):
        blog = BlogFactory()
        feed_data = _make_feed_data(title="")

        with patch.object(Blog, "save", autospec=True) as mock_save:
            blog.update_metadata(feed_data)

        mock_save.assert_not_called()

    def test_only_the_title_field_is_saved(self):
        blog = BlogFactory(title="example.com")
        feed_data = _make_feed_data(title="Real Blog Title")

        with patch.object(Blog, "save", autospec=True) as mock_save:
            blog.update_metadata(feed_data)

        mock_save.assert_called_once_with(blog, update_fields=["title"])
