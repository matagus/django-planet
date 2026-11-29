from django.template import RequestContext, Template
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from tests.factories import AuthorFactory, FeedFactory, FeedWithPostsFactory, PostAuthorDataFactory, PostFactory


class PostListPartialTest(TestCase):
    """planet/posts/blocks/post_list.html is shared by the blog/feed/author/post views."""

    def render_partial(self, source='{% include "planet/posts/blocks/post_list.html" %}', **context):
        # {% autopaginate %} reads the request, so render with a RequestContext.
        return Template(source).render(RequestContext(RequestFactory().get("/"), context))

    def test_renders_one_summary_per_post(self):
        feed = FeedWithPostsFactory(posts__size=2)
        posts = list(feed.post_set.all())

        out = self.render_partial(posts=posts)

        for post in posts:
            self.assertIn(post.get_absolute_url(), out)
        self.assertEqual(out.count("[Archived Version]"), 2)

    def test_default_wrapper_classes(self):
        out = self.render_partial(posts=[PostFactory()])

        self.assertIn('<div class="container px-0">', out)
        self.assertIn('<div class="post row">', out)

    def test_wrapper_classes_can_be_overridden_via_include_with(self):
        out = self.render_partial(
            '{% include "planet/posts/blocks/post_list.html" '
            'with container_class="content pd-0" post_wrapper_class="row post" %}',
            posts=[PostFactory()],
        )

        self.assertIn('<div class="content pd-0">', out)
        self.assertIn('<div class="row post">', out)

    def test_empty_posts_render_no_summaries(self):
        out = self.render_partial(posts=[])

        self.assertNotIn("[Archived Version]", out)

    def test_views_paginate_through_the_shared_partial(self):
        FeedWithPostsFactory(posts__size=12)

        response = self.client.get(reverse("planet:post-list"))

        self.assertTemplateUsed(response, "planet/posts/blocks/post_list.html", count=1)
        self.assertContains(response, "[Archived Version]", count=10)  # 10 per page
        self.assertContains(response, "?page=2")  # {% paginate %} links to the next page

    def test_list_and_detail_views_render_the_shared_partial_once(self):
        feed = FeedWithPostsFactory(posts__size=1)
        author = AuthorFactory()
        PostAuthorDataFactory(post=feed.post_set.get(), author=author)

        for url in (
            reverse("planet:post-list"),
            feed.blog.get_absolute_url(),
            feed.get_absolute_url(),
            author.get_absolute_url(),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertTemplateUsed(response, "planet/posts/blocks/post_list.html", count=1)


class PaginationTemplateTest(TestCase):
    """planet ships a Bootstrap-styled override of pagination/pagination.html."""

    def setUp(self):
        # 12 posts overflow the 10-per-page limit, so the list is paginated.
        self.feed = FeedWithPostsFactory(posts__size=12)

    def test_post_list_renders_bootstrap_pagination(self):
        response = self.client.get(reverse("planet:post-list"))

        self.assertTemplateUsed(response, "pagination/pagination.html", count=1)
        # html=True compares structure: attribute order and whitespace don't matter.
        self.assertContains(response, '<ul class="pagination pagination-sm justify-content-center flex-wrap">')
        self.assertInHTML(
            '<li class="page-item active" aria-current="page">'
            '<span class="page-link bg-success border-success">1</span></li>',
            response.content.decode(),
            count=1,
        )
        self.assertContains(response, '<a class="page-link text-success" href="?page=2">2</a>', html=True)

    def test_current_page_is_active_and_links_to_previous_page(self):
        response = self.client.get(reverse("planet:post-list"), {"page": 2})

        self.assertInHTML(
            '<li class="page-item active" aria-current="page">'
            '<span class="page-link bg-success border-success">2</span></li>',
            response.content.decode(),
            count=1,
        )
        self.assertContains(response, '<a class="page-link text-success" href="?page=1">1</a>', html=True)


class NoPaginationTestCase(TestCase):
    """A single page of results renders no pagination nav at all."""

    def test_single_page_renders_no_pagination_nav(self):
        FeedWithPostsFactory(posts__size=2)

        response = self.client.get(reverse("planet:post-list"))

        self.assertNotContains(response, '<ul class="pagination')


class BlogBreadcrumbPartialTest(TestCase):
    """planet/blocks/breadcrumb_blog.html is shared by the feed and post detail views."""

    def assert_breadcrumb(self, response, blog):
        self.assertTemplateUsed(response, "planet/blocks/breadcrumb_blog.html", count=1)
        # Titles must be the link text of anchors pointing at the right URLs.
        content = response.content.decode()
        self.assertInHTML(f'<a class="text-success" href="{reverse("planet:blog-list")}">Blogs</a>', content)
        self.assertInHTML(f'<a class="text-success" href="{blog.get_absolute_url()}">{blog.title}</a>', content)

    def test_feed_detail_links_to_blogs_list_and_owning_blog(self):
        feed = FeedFactory()

        response = self.client.get(feed.get_absolute_url())

        self.assert_breadcrumb(response, feed.blog)

    def test_post_detail_links_to_blogs_list_and_owning_blog(self):
        post = PostFactory()

        response = self.client.get(post.get_absolute_url())

        self.assert_breadcrumb(response, post.feed.blog)

    def test_list_views_do_not_render_the_breadcrumb(self):
        FeedFactory()

        for url in (reverse("planet:blog-list"), reverse("planet:feed-list"), reverse("planet:post-list")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertTemplateNotUsed(response, "planet/blocks/breadcrumb_blog.html")


class PostTitleEscapingTest(TestCase):
    """Feed titles are third-party input: they must never reach the page as live markup.

    A title can break out of an HTML attribute (``title="…"``) or inject a tag, so
    every rendering of ``post.title`` has to be escaped. Bodies are already scrubbed
    by readability; titles are not.
    """

    # Closes the surrounding title="…" attribute and adds an event handler.
    ATTRIBUTE_PAYLOAD = 'QA" onmouseover="alert(1)'
    # Injects an element that runs script when its image fails to load.
    TAG_PAYLOAD = 'QA <img src=x onerror="alert(1)"> post'

    def test_list_view_escapes_title_in_link_attributes(self):
        PostFactory(title=self.ATTRIBUTE_PAYLOAD)
        response = self.client.get(reverse("planet:post-list"))
        content = response.content.decode()
        self.assertNotIn('onmouseover="alert(1)"', content)
        self.assertIn("QA&quot; onmouseover=&quot;alert(1)", content)

    def test_list_view_escapes_title_in_heading(self):
        PostFactory(title=self.TAG_PAYLOAD)
        response = self.client.get(reverse("planet:post-list"))
        content = response.content.decode()
        self.assertNotIn('title="Read  QA <img', content)  # "Read More" button
        self.assertIn("QA &lt;img src=x", content)

    def test_detail_view_escapes_title_everywhere(self):
        post = PostFactory(title=self.TAG_PAYLOAD)
        response = self.client.get(post.get_absolute_url())
        content = response.content.decode()
        self.assertNotIn("<img src=x", content)
        # Sinks that strip tags render the title without the injected element...
        for sink in ("<title>", '<meta name="title"', "breadcrumb-item active", "<h1>", "original entry"):
            with self.subTest(sink=sink):
                self.assertIn(sink, content)
        self.assertEqual(content.count("QA  post"), 5)
        # ...and the sidebar keeps it as escaped text.
        self.assertIn("QA &lt;img src=x", content)

    def test_blog_and_feed_detail_views_escape_post_titles(self):
        feed = FeedWithPostsFactory(posts__size=1, posts__title=self.ATTRIBUTE_PAYLOAD)
        for url in (feed.blog.get_absolute_url(), feed.get_absolute_url()):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertNotIn('onmouseover="alert(1)"', response.content.decode())

    def test_plain_titles_are_unchanged(self):
        post = PostFactory(title="Release notes & what's new")
        response = self.client.get(post.get_absolute_url())
        self.assertInHTML("<h1>Release notes &amp; what&#x27;s new</h1>", response.content.decode())


class InvalidPageTest(TestCase):
    """An out-of-range ?page= used to render an empty list with HTTP 200 (a soft 404)."""

    def setUp(self):
        self.feed = FeedWithPostsFactory(posts__size=12)  # two pages of 10

    @override_settings(PAGINATION_INVALID_PAGE_RAISES_404=True)
    def test_out_of_range_page_returns_404_when_configured(self):
        response = self.client.get(reverse("planet:post-list"), {"page": 999})
        self.assertEqual(response.status_code, 404)

    def test_non_integer_page_falls_back_to_the_first_page(self):
        """The middleware coerces a non-numeric ?page= to 1, so it is never invalid."""
        response = self.client.get(reverse("planet:post-list"), {"page": "abc"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "?page=2")

    @override_settings(PAGINATION_INVALID_PAGE_RAISES_404=True)
    def test_valid_pages_are_unaffected(self):
        for page in (1, 2):
            with self.subTest(page=page):
                response = self.client.get(reverse("planet:post-list"), {"page": page})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "[Archived Version]", count=10 if page == 1 else 2)

    @override_settings(PAGINATION_INVALID_PAGE_RAISES_404=True)
    def test_detail_views_also_reject_invalid_pages(self):
        for url in (self.feed.blog.get_absolute_url(), self.feed.get_absolute_url()):
            with self.subTest(url=url):
                response = self.client.get(url, {"page": 999})
                self.assertEqual(response.status_code, 404)

    def test_default_behaviour_is_left_to_the_project(self):
        """planet does not flip the dependency's default behind the project's back."""
        response = self.client.get(reverse("planet:post-list"), {"page": 999})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "[Archived Version]")
