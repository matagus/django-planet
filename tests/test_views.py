from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tests.factories import AuthorFactory, BlogFactory, FeedFactory, FeedWithPostsFactory, PostFactory
from tests.helpers import CanonicalURLAssertionsMixin


class BlogViewsTest(CanonicalURLAssertionsMixin, TestCase):
    def setUp(self):
        self.blog = BlogFactory(title="Blog-1")
        self.feed = FeedFactory(title="Feed-1", blog=self.blog, last_checked=timezone.now())

    def test_list(self):
        response = self.client.get(reverse("planet:blog-list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/blogs/list.html")
        self.assertQuerySetEqual(response.context["blogs_list"], [self.blog])

    def test_detail(self):
        url = self.assert_pk_only_url_redirects_to_canonical(self.blog)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/blogs/detail.html")
        self.assertEqual(response.context["blog"], self.blog)
        self.assertQuerySetEqual(response.context["posts"], [])
        response = self.client.get(
            reverse("planet:blog-detail", kwargs={"blog_id": 99999, "slug": "wrong-slug"})
        )  # nonexistent pk
        self.assertContains(response, "Not Found", status_code=404)

    def test_detail_ignores_the_slug_for_an_existing_pk(self):
        """Views look objects up by pk only; a mismatched slug still renders (no redirect)."""
        url = reverse("planet:blog-detail", kwargs={"blog_id": self.blog.pk, "slug": "wrong-slug"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["blog"], self.blog)


class FeedViewsTest(CanonicalURLAssertionsMixin, TestCase):
    def setUp(self):
        self.feed = FeedWithPostsFactory(title="Feed-1", posts__size=1, last_checked=timezone.now())

    def test_list(self):
        response = self.client.get(reverse("planet:feed-list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/feeds/list.html")
        self.assertQuerySetEqual(response.context["feeds_list"], [self.feed])

    def test_detail(self):
        url = self.assert_pk_only_url_redirects_to_canonical(self.feed)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/feeds/detail.html")
        self.assertEqual(response.context["feed"], self.feed)
        self.assertQuerySetEqual(response.context["posts"], list(self.feed.post_set.all()))
        response = self.client.get(
            reverse("planet:feed-detail", kwargs={"feed_id": 99999, "slug": "wrong-slug"})
        )  # nonexistent pk
        self.assertContains(response, "Not Found", status_code=404)

    def test_detail_ignores_the_slug_for_an_existing_pk(self):
        """Views look objects up by pk only; a mismatched slug still renders (no redirect)."""
        url = reverse("planet:feed-detail", kwargs={"feed_id": self.feed.pk, "slug": "wrong-slug"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["feed"], self.feed)


class PostViewsTest(CanonicalURLAssertionsMixin, TestCase):
    def setUp(self):
        self.post = PostFactory(title="Post-1")

    def test_list(self):
        response = self.client.get(reverse("planet:post-list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/posts/list.html")
        self.assertQuerySetEqual(response.context["posts"], [self.post])

    def test_detail(self):
        url = self.assert_pk_only_url_redirects_to_canonical(self.post)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/posts/detail.html")
        self.assertEqual(response.context["post"], self.post)
        response = self.client.get(
            reverse("planet:post-detail", kwargs={"post_id": 99999, "slug": "wrong-slug"})
        )  # nonexistent pk
        self.assertContains(response, "Not Found", status_code=404)

    def test_detail_ignores_the_slug_for_an_existing_pk(self):
        """Views look objects up by pk only; a mismatched slug still renders (no redirect)."""
        url = reverse("planet:post-detail", kwargs={"post_id": self.post.pk, "slug": "wrong-slug"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["post"], self.post)


class AuthorViewsTest(CanonicalURLAssertionsMixin, TestCase):
    def setUp(self):
        self.author = AuthorFactory(name="Author-1")
        self.feed = FeedWithPostsFactory(posts__authors=[self.author])

    def test_list(self):
        response = self.client.get(reverse("planet:author-list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/authors/list.html")
        self.assertQuerySetEqual(response.context["authors_list"], [self.author])

    def test_detail(self):
        url = self.assert_pk_only_url_redirects_to_canonical(self.author)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/authors/detail.html")
        self.assertEqual(response.context["author"], self.author)
        self.assertQuerySetEqual(response.context["posts"], list(self.feed.post_set.all()))
        response = self.client.get(
            reverse("planet:author-detail", kwargs={"author_id": 99999, "slug": "wrong-slug"})
        )  # nonexistent pk
        self.assertContains(response, "Not Found", status_code=404)

    def test_detail_ignores_the_slug_for_an_existing_pk(self):
        """Views look objects up by pk only; a mismatched slug still renders (no redirect)."""
        url = reverse("planet:author-detail", kwargs={"author_id": self.author.pk, "slug": "wrong-slug"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["author"], self.author)


class ListViewsQueryCountTest(TestCase):
    """The blog and author list pages must not issue one query per listed object."""

    def setUp(self):
        self.authors = AuthorFactory.create_batch(5)
        for i, author in enumerate(self.authors):
            FeedWithPostsFactory(
                blog=BlogFactory(title=f"Blog-{i}"),
                posts__size=2,
                posts__authors=[author],
                last_checked=timezone.now(),
            )

    def count_queries(self, url_name, params=None):
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(reverse(url_name), params or {})
        self.assertEqual(response.status_code, 200)
        return len(ctx.captured_queries)

    def test_blog_list_query_count_does_not_grow_with_blogs(self):
        baseline = self.count_queries("planet:blog-list")
        FeedWithPostsFactory(blog=BlogFactory(title="Extra blog"), posts__size=1, last_checked=timezone.now())
        self.assertEqual(self.count_queries("planet:blog-list"), baseline)

    def test_author_list_query_count_does_not_grow_with_authors(self):
        baseline = self.count_queries("planet:author-list")
        FeedWithPostsFactory(posts__size=1, posts__authors=[AuthorFactory(name="Extra author")])
        self.assertEqual(self.count_queries("planet:author-list"), baseline)

    def test_blog_search_query_count_does_not_grow_with_blogs(self):
        params = {"q": "Blog", "w": "blogs"}
        baseline = self.count_queries("planet:search", params)
        FeedWithPostsFactory(blog=BlogFactory(title="Blog-extra"), posts__size=1, last_checked=timezone.now())
        self.assertEqual(self.count_queries("planet:search", params), baseline)

    def test_author_search_query_count_does_not_grow_with_authors(self):
        params = {"q": "Author", "w": "authors"}
        baseline = self.count_queries("planet:search", params)
        FeedWithPostsFactory(posts__size=1, posts__authors=[AuthorFactory(name="Author-extra")])
        self.assertEqual(self.count_queries("planet:search", params), baseline)


class IndexViewTest(TestCase):
    def setUp(self):
        self.feed = FeedWithPostsFactory(posts__size=1)

    def test_index(self):
        response = self.client.get(reverse("planet:index"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "planet/posts/list.html")
        self.assertQuerySetEqual(response.context["posts"], list(self.feed.post_set.all()))


class SearchViewTest(TestCase):
    def setUp(self):
        self.feed = FeedWithPostsFactory(posts__size=5)

    def test_invalid_search(self):
        response = self.client.get(reverse("planet:search"))
        self.assertRedirects(response, reverse("planet:post-list"), fetch_redirect_response=False)

    def test_invalid_choice_redirects_to_post_list(self):
        response = self.client.get(reverse("planet:search"), {"q": "go", "w": "bogus"})
        self.assertRedirects(response, reverse("planet:post-list"), fetch_redirect_response=False)

    def test_post_search(self):
        matching = PostFactory(feed=self.feed, title="Django rocks")
        response = self.client.get(reverse("planet:search"), {"q": "Django", "w": "posts"})
        self.assertEqual(response.status_code, 200)
        self.assertQuerySetEqual(response.context["posts"], [matching])

    def test_author_search(self):
        author = AuthorFactory(name="Ada Lovelace")
        PostFactory(feed=self.feed, authors=[author])
        AuthorFactory(name="Grace Hopper")
        response = self.client.get(reverse("planet:search"), {"q": "Ada", "w": "authors"})
        self.assertEqual(response.status_code, 200)
        self.assertQuerySetEqual(response.context["authors_list"], [author])

    def test_feed_search(self):
        response = self.client.get(reverse("planet:search"), {"q": self.feed.title, "w": "feeds"})
        self.assertEqual(response.status_code, 200)
        self.assertQuerySetEqual(response.context["feeds_list"], [self.feed])

    def test_blog_search(self):
        response = self.client.get(reverse("planet:search"), {"q": self.feed.blog.title, "w": "blogs"})
        self.assertEqual(response.status_code, 200)
        self.assertQuerySetEqual(response.context["blogs_list"], [self.feed.blog])

    def test_navbar_form_preserves_query_and_selection_after_search(self):
        response = self.client.get(reverse("planet:search"), {"q": "Adam", "w": "authors"})
        self.assertContains(response, 'value="Adam"')
        self.assertContains(response, '<option value="authors" selected>')

    def test_navbar_form_is_empty_on_non_search_page(self):
        response = self.client.get(reverse("planet:post-list"))
        self.assertContains(response, 'name="q" value=""')
        self.assertNotContains(response, "selected>")
