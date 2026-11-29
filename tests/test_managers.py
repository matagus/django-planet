import warnings
from unittest.mock import call, patch
from urllib.parse import urlparse

from django.test import TestCase
from django.utils import timezone

from tests.factories import AuthorFactory, BlogFactory, FeedFactory, FeedWithPostsFactory, PostFactory
from tests.mocks import _make_entry_data, _make_feed_data
from planet.models import Author, Blog, Feed, Post, PostAuthorData
from planet.utils import md5_hash


class FeedGuidConsistencyTestCase(TestCase):
    """Regression tests: get_by_url() must find feeds created via create_from()."""

    def test_create_from_guid_uses_url_not_feed_id(self):
        """FeedQuerySet.create_from() guid must equal md5(url), ignoring feed['id']."""
        blog = BlogFactory.create()
        url = "https://fly.io/django-beats/feed.xml"
        feed_data = _make_feed_data(href=url, link=url, feed_id="urn:something:different")

        feed = Feed.objects.create_from(feed_data, blog)

        self.assertEqual(feed.guid, md5_hash(url))
        self.assertNotEqual(feed.guid, md5_hash("urn:something:different"))

    def test_get_by_url_finds_feed_created_by_create_from(self):
        """Feed.objects.get_by_url(url) must find a feed created by create_from() even when feed['id'] differs."""
        blog = BlogFactory.create()
        url = "https://fly.io/django-beats/feed.xml"
        feed_data = _make_feed_data(href=url, link=url, feed_id="urn:something:different")

        created = Feed.objects.create_from(feed_data, blog)
        found = Feed.objects.get_by_url(url)

        self.assertEqual(found.pk, created.pk)


class FactoryScaffoldingTestCase(TestCase):
    """The shared setUp shape (two feeds, two authors) yields the rows the suites rely on."""

    def setUp(self):
        self.author1 = AuthorFactory()
        self.author2 = AuthorFactory()

        self.another_feed = FeedWithPostsFactory(posts__authors=[self.author1])
        self.my_feed = FeedWithPostsFactory(posts__size=5, posts__authors=[self.author2])

    def test_posts_of_both_feeds_are_in_the_default_queryset(self):
        self.assertQuerySetEqual(
            Post.objects.all(),
            list(self.another_feed.post_set.all()) + list(self.my_feed.post_set.all()),
            ordered=False,
        )

    def test_each_feed_owns_its_own_blog(self):
        self.assertQuerySetEqual(Blog.objects.all(), [self.another_feed.blog, self.my_feed.blog], ordered=False)

    def test_for_author_returns_only_that_authors_posts(self):
        self.assertQuerySetEqual(
            Post.objects.for_author(self.author1), list(self.another_feed.post_set.all()), ordered=False
        )
        self.assertQuerySetEqual(
            Post.objects.for_author(self.author2), list(self.my_feed.post_set.all()), ordered=False
        )


class FeedparserDataExtractionTestCase(TestCase):
    """
    Test that managers properly extract and fall back data from feedparser objects.
    These tests verify fixes for missing titles, URLs, and author names.
    """

    def test_blog_get_or_create_missing_link_fallback_to_href(self):
        """BlogQuerySet.get_or_create_from_feed() should fall back to feed_data.href when feed.link is missing."""
        feed_data = _make_feed_data(
            href="https://example.com/feed.xml",
            title="My Blog",
            link="",  # Missing link
        )

        blog, created = Blog.objects.get_or_create_from_feed(feed_data)

        self.assertTrue(created)
        self.assertEqual(blog.url, "https://example.com/feed.xml")
        self.assertEqual(blog.title, "My Blog")

    def test_blog_get_or_create_missing_title_fallback_to_domain(self):
        """BlogQuerySet.get_or_create_from_feed() should fall back to URL domain when feed.title is missing."""
        feed_data = _make_feed_data(
            href="https://foo.example.com/path/to/feed.xml",
            title="",  # Missing title
            link="https://foo.example.com",
        )

        blog, created = Blog.objects.get_or_create_from_feed(feed_data)

        self.assertTrue(created)
        self.assertEqual(blog.url, "https://foo.example.com")
        self.assertEqual(blog.title, "foo.example.com")

    def test_blog_get_or_create_both_missing_uses_domain_from_href(self):
        """BlogQuerySet.get_or_create_from_feed() should extract domain from href when both link and title are missing."""
        feed_data = _make_feed_data(
            href="https://blog.test.org/rss",
            title="",
            link="",
        )

        blog, created = Blog.objects.get_or_create_from_feed(feed_data)

        self.assertTrue(created)
        self.assertEqual(blog.url, "https://blog.test.org/rss")
        self.assertEqual(blog.title, "blog.test.org")

    def test_feed_create_from_missing_title_fallback_to_domain(self):
        """FeedQuerySet.create_from() should fall back to URL domain when feed.title is missing."""
        blog = BlogFactory.create()
        feed_data = _make_feed_data(
            href="https://example.org/feed",
            title="",  # Missing title
        )

        feed = Feed.objects.create_from(feed_data, blog)

        self.assertEqual(feed.title, "example.org")
        self.assertEqual(feed.url, "https://example.org/feed")

    def test_feed_create_from_preserves_title_when_present(self):
        """FeedQuerySet.create_from() should preserve title when present."""
        blog = BlogFactory.create()
        feed_data = _make_feed_data(
            href="https://example.org/feed",
            title="My Feed Title",
        )

        feed = Feed.objects.create_from(feed_data, blog)

        self.assertEqual(feed.title, "My Feed Title")

    def test_post_create_from_missing_link_returns_none(self):
        """PostQuerySet.create_from() should return None and not create post when entry.link is missing."""
        feed = FeedFactory.create()
        entry_data = _make_entry_data(
            link="",  # Missing link
            title="Entry Title",
        )

        result = Post.objects.create_from(entry_data, feed)

        self.assertIsNone(result)
        self.assertEqual(Post.objects.count(), 0)

    def test_post_create_from_missing_title_sets_empty_string(self):
        """PostQuerySet.create_from() should set post.title to empty string when entry.title is missing."""
        feed = FeedFactory.create()
        entry_data = _make_entry_data(
            link="https://example.com/post1",
            title="",  # Missing title
        )

        post = Post.objects.create_from(entry_data, feed)

        self.assertIsNotNone(post)
        self.assertEqual(post.title, "")
        self.assertEqual(post.url, "https://example.com/post1")

    def test_post_create_with_authors_fallback_to_entry_author_string(self):
        """PostQuerySet.create_with_authors() should create author from entry.author string when entry.authors is empty."""
        feed = FeedFactory.create()
        entry_data = _make_entry_data(
            link="https://example.com/post1",
            title="Post Title",
            authors=[],  # Empty authors list
            author="John Doe",  # But simple author string is provided
        )

        post = Post.objects.create_with_authors(entry_data, feed)

        self.assertIsNotNone(post)
        # Author should have been created from the simple author string
        authors = Author.objects.filter(name="John Doe")
        self.assertEqual(authors.count(), 1)
        self.assertIn(authors.first(), post.authors.all())

    def test_post_create_with_authors_ignores_empty_author_string(self):
        """PostQuerySet.create_with_authors() should ignore entry.author if it's empty or whitespace."""
        feed = FeedFactory.create()
        entry_data = _make_entry_data(
            link="https://example.com/post1",
            title="Post Title",
            authors=[],
            author="   ",  # Whitespace only
        )

        post = Post.objects.create_with_authors(entry_data, feed)

        self.assertIsNotNone(post)
        self.assertEqual(post.authors.count(), 0)

    def test_post_create_with_authors_returns_none_for_missing_url(self):
        """PostQuerySet.create_with_authors() should return None when entry has no URL."""
        feed = FeedFactory.create()
        entry_data = _make_entry_data(
            link="",  # Missing link
            title="Post Title",
            authors=[],
            author="John Doe",
        )

        result = Post.objects.create_with_authors(entry_data, feed)

        self.assertIsNone(result)
        self.assertEqual(Post.objects.count(), 0)
        # Author should not have been created if the post was not created
        self.assertEqual(Author.objects.count(), 0)

    def test_author_deduplication_multiple_posts_same_author(self):
        """Multiple posts with the same author should create only one Author record."""
        feed = FeedFactory.create()

        # Create 5 posts with the same author name
        for i in range(5):
            entry_data = _make_entry_data(
                link=f"https://example.com/post{i}",
                title=f"Post {i}",
                authors=[],
                author="Jane Smith",
            )
            Post.objects.create_with_authors(entry_data, feed)

        # Should have only 1 Author record, not 5
        self.assertEqual(Author.objects.count(), 1)
        jane = Author.objects.get(name="Jane Smith")

        # All 5 posts should be linked to this one author
        self.assertEqual(jane.post_set.count(), 5)

    def test_author_deduplication_same_feed_different_authors(self):
        """Multiple posts with different authors should create separate Author records."""
        feed = FeedFactory.create()

        authors_to_create = ["Alice", "Bob", "Charlie"]

        for i, author_name in enumerate(authors_to_create):
            entry_data = _make_entry_data(
                link=f"https://example.com/post{i}",
                title=f"Post by {author_name}",
                authors=[],
                author=author_name,
            )
            Post.objects.create_with_authors(entry_data, feed)

        # Should have 3 separate Author records
        self.assertEqual(Author.objects.count(), 3)

        # Each author should be linked to exactly one post
        for author_name in authors_to_create:
            author = Author.objects.get(name=author_name)
            self.assertEqual(author.post_set.count(), 1)


class StubCreationTestCase(TestCase):

    def test_blog_get_or_create_stub_uses_hostname_as_title(self):
        blog, created = Blog.objects.get_or_create_stub("https://example.com/feed.xml")
        self.assertTrue(created)
        self.assertEqual(blog.title, "example.com")
        self.assertEqual(blog.url, "https://example.com/feed.xml")

    def test_blog_get_or_create_stub_is_idempotent(self):
        Blog.objects.get_or_create_stub("https://example.com/feed.xml")
        _, created = Blog.objects.get_or_create_stub("https://example.com/feed.xml")
        self.assertFalse(created)
        self.assertEqual(Blog.objects.count(), 1)

    def test_feed_create_stub_uses_hostname_as_title(self):
        blog, _ = Blog.objects.get_or_create_stub("https://example.com/feed.xml")
        feed = Feed.objects.create_stub("https://example.com/feed.xml", blog)
        self.assertEqual(feed.title, "example.com")
        self.assertEqual(feed.url, "https://example.com/feed.xml")
        self.assertEqual(feed.blog, blog)
        self.assertIsNone(feed.last_checked)

    def test_feed_create_stub_guid_is_md5_of_url(self):
        url = "https://example.com/feed.xml"
        blog, _ = Blog.objects.get_or_create_stub(url)
        feed = Feed.objects.create_stub(url, blog)
        self.assertEqual(feed.guid, md5_hash(url))

    def test_feed_get_by_url_works_after_create_stub(self):
        url = "https://example.com/feed.xml"
        blog, _ = Blog.objects.get_or_create_stub(url)
        Feed.objects.create_stub(url, blog)
        feed = Feed.objects.get_by_url(url)
        self.assertEqual(feed.url, url)


class PostGetByUrlDeprecationTestCase(TestCase):
    """Post.objects.get_by_url() is deprecated (removal planned for 1.4) but must keep working."""

    def test_get_by_url_emits_deprecation_warning(self):
        url = "https://example.com/some-post"
        post = PostFactory(url=url, guid=md5_hash(url))

        with self.assertWarns(DeprecationWarning):
            found = Post.objects.get_by_url(url)

        self.assertEqual(found.pk, post.pk)

    def test_feed_get_by_url_does_not_warn(self):
        """Only the Post manager method is deprecated; Feed's stays supported."""
        url = "https://example.com/feed.xml"
        blog, _ = Blog.objects.get_or_create_stub(url)
        Feed.objects.create_stub(url, blog)

        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            feed = Feed.objects.get_by_url(url)

        self.assertEqual(feed.url, url)


class PostDuplicateSkipTestCase(TestCase):

    def test_create_from_skips_post_when_url_exists_in_another_feed(self):
        """PostQuerySet.create_from() returns None when a post with the same URL already exists in a different feed."""
        url = "https://example.com/some-post"
        feed1 = FeedFactory()
        PostFactory(feed=feed1, url=url, guid=md5_hash(url))

        feed2 = FeedFactory()
        entry_data = _make_entry_data(link=url, title="Some Post")

        result = Post.objects.create_from(entry_data, feed2)

        self.assertIsNone(result)

    def test_create_from_does_not_save_on_duplicate(self):
        """PostQuerySet.create_from() does not create a new Post row when the URL is a duplicate."""
        url = "https://example.com/some-post"
        feed1 = FeedFactory()
        PostFactory(feed=feed1, url=url, guid=md5_hash(url))

        feed2 = FeedFactory()
        entry_data = _make_entry_data(link=url, title="Some Post")

        Post.objects.create_from(entry_data, feed2)

        self.assertEqual(Post.objects.count(), 1)


class AuthorForFeedTestCase(TestCase):
    """Regression tests for Author.objects.for_feed(), used by {% authors_for_feed %}."""

    def setUp(self):
        self.feed = FeedFactory()

    def test_for_feed_returns_only_authors_of_that_feed(self):
        author = AuthorFactory()
        other_author = AuthorFactory()
        PostFactory(feed=self.feed, authors=[author])
        PostFactory(authors=[other_author])  # post in a different feed

        self.assertQuerySetEqual(Author.objects.for_feed(self.feed), [author])

    def test_for_feed_deduplicates_authors_with_multiple_posts(self):
        author = AuthorFactory()
        PostFactory.create_batch(size=3, feed=self.feed, authors=[author])

        self.assertQuerySetEqual(Author.objects.for_feed(self.feed), [author])

    def test_for_feed_without_posts_is_empty(self):
        self.assertQuerySetEqual(Author.objects.for_feed(self.feed), [])


class PostFetchOriginalContentTestCase(TestCase):
    """Row-level fetch lives on the model; the queryset method loops over it."""

    def test_model_method_fetches_and_saves_original_content(self):
        post = PostFactory()

        with patch("planet.models.fetch_post_content", return_value="<p>fetched</p>") as mock_fetch:
            result = post.fetch_original_content()

        mock_fetch.assert_called_once_with(post.url)
        self.assertEqual(result, "<p>fetched</p>")
        post.refresh_from_db()
        self.assertEqual(post.original_content, "<p>fetched</p>")

    def test_model_method_stores_none_when_fetch_fails(self):
        post = PostFactory()

        with patch("planet.models.fetch_post_content", return_value=None) as mock_fetch:
            self.assertIsNone(post.fetch_original_content())

        mock_fetch.assert_called_once_with(post.url)

        post.refresh_from_db()
        self.assertIsNone(post.original_content)

    def test_queryset_method_processes_every_post_and_returns_count(self):
        feed = FeedWithPostsFactory(posts__size=2)

        with patch("planet.models.fetch_post_content", return_value="x") as mock_fetch:
            processed = Post.objects.for_feed(feed).fetch_original_content()

        self.assertEqual(processed, 2)
        posts = list(Post.objects.for_feed(feed))
        self.assertEqual(mock_fetch.call_args_list, [call(post.url) for post in posts])
        self.assertEqual(Post.objects.for_feed(feed).filter(original_content="x").count(), 2)

    def test_queryset_method_sleeps_between_requests_when_delay_set(self):
        FeedWithPostsFactory(posts__size=2)
        config = {"FETCH_CONTENT_DELAY": 3}

        with (
            patch("planet.managers.PLANET_CONFIG", config),
            patch("planet.models.fetch_post_content", return_value="x"),
            patch("planet.managers.time.sleep") as mock_sleep,
        ):
            Post.objects.fetch_original_content()

        mock_sleep.assert_called_with(3)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_queryset_method_on_empty_queryset_is_a_noop(self):
        with patch("planet.models.fetch_post_content") as mock_fetch:
            self.assertEqual(Post.objects.none().fetch_original_content(), 0)

        mock_fetch.assert_not_called()


class FeedQuerySetFiltersTestCase(TestCase):
    """Direct tests for the chainable Feed queryset methods, the app's public API."""

    def test_active_returns_only_active_feeds(self):
        active = FeedFactory(is_active=True)
        FeedFactory(is_active=False)

        self.assertQuerySetEqual(Feed.objects.active(), [active])

    def test_published_returns_only_checked_feeds(self):
        published = FeedFactory(last_checked=timezone.now())
        FeedFactory(last_checked=None)  # stub feed, never fetched

        self.assertQuerySetEqual(Feed.objects.published(), [published])

    def test_search_matches_title_case_insensitively(self):
        django_feed = FeedFactory(title="Django Beats")
        FeedFactory(title="Rust Weekly")

        self.assertQuerySetEqual(Feed.objects.search("django"), [django_feed])
        self.assertQuerySetEqual(Feed.objects.search("nonexistent"), [])

    def test_for_author_deduplicates_feeds_with_multiple_posts(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=3, posts__authors=[author])
        FeedWithPostsFactory(posts__size=1, posts__authors=[AuthorFactory()])  # another author's feed

        # The join yields one row per post; distinct() must collapse them.
        self.assertQuerySetEqual(Feed.objects.for_author(author), [feed])

    def test_for_author_without_posts_is_empty(self):
        self.assertQuerySetEqual(Feed.objects.for_author(AuthorFactory()), [])


class BlogQuerySetFiltersTestCase(TestCase):
    def test_for_author_deduplicates_blogs_with_multiple_posts(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=3, posts__authors=[author])
        FeedWithPostsFactory(posts__size=1, posts__authors=[AuthorFactory()])  # another author's blog

        self.assertQuerySetEqual(Blog.objects.for_author(author), [feed.blog])

    def test_published_deduplicates_blogs_with_multiple_checked_feeds(self):
        blog = BlogFactory()
        FeedFactory(blog=blog, last_checked=timezone.now())
        FeedFactory(blog=blog, last_checked=timezone.now())
        FeedFactory(last_checked=None)  # unpublished blog

        self.assertQuerySetEqual(Blog.objects.published(), [blog])

    def test_search_matches_title_case_insensitively(self):
        blog = BlogFactory(title="Django News")
        BlogFactory(title="Rust Weekly")

        self.assertQuerySetEqual(Blog.objects.search("DJANGO"), [blog])
        self.assertQuerySetEqual(Blog.objects.search("nonexistent"), [])


class AuthorQuerySetFiltersTestCase(TestCase):
    def test_for_blog_deduplicates_authors_with_multiple_posts(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=3, posts__authors=[author])
        PostFactory(authors=[AuthorFactory()])  # author of a different blog

        self.assertQuerySetEqual(Author.objects.for_blog(feed.blog), [author])

    def test_for_blog_without_posts_is_empty(self):
        self.assertQuerySetEqual(Author.objects.for_blog(BlogFactory()), [])

    def test_search_matches_name_case_insensitively(self):
        ada = AuthorFactory(name="Ada Lovelace")
        AuthorFactory(name="Grace Hopper")

        self.assertQuerySetEqual(Author.objects.search("lovelace"), [ada])
        self.assertQuerySetEqual(Author.objects.search("nonexistent"), [])


class PostQuerySetFiltersTestCase(TestCase):
    def test_for_blog_returns_only_posts_of_that_blog(self):
        feed = FeedWithPostsFactory(posts__size=2)
        PostFactory()  # post under a different blog

        self.assertQuerySetEqual(
            Post.objects.for_blog(feed.blog),
            list(feed.post_set.all()),
            ordered=False,
        )

    def test_search_matches_title_case_insensitively(self):
        post = PostFactory(title="Release Notes")
        PostFactory(title="Something Else")

        self.assertQuerySetEqual(Post.objects.search("release"), [post])
        self.assertQuerySetEqual(Post.objects.search("nonexistent"), [])

    def test_with_relations_avoids_per_post_queries(self):
        author = AuthorFactory()
        FeedWithPostsFactory(posts__size=3, posts__authors=[author])

        # One query for posts + feed + blog (select_related), one for authors (prefetch_related).
        with self.assertNumQueries(2):
            for post in Post.objects.with_relations():
                str(post.feed.blog)
                list(post.authors.all())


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
