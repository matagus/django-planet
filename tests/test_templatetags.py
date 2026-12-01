from django.template import Context, Template
from django.test import TestCase
from django.utils import timezone

from planet.models import Author
from tests.factories import AuthorFactory, BlogFactory, FeedFactory, FeedWithPostsFactory, PostFactory


class AuthorsForFeedTagTest(TestCase):
    """{% authors_for_feed %} broke with AttributeError when manager methods moved to QuerySets."""

    def setUp(self):
        self.feed = FeedFactory()
        self.template = Template("{% load planet_tags %}{% authors_for_feed feed %}")

    def test_renders_links_to_authors_of_the_feed(self):
        author = AuthorFactory(name="Ada Lovelace")
        PostFactory(feed=self.feed, authors=[author])

        out = self.template.render(Context({"feed": self.feed}))

        self.assertIn("Authors for this feed", out)
        # The name must be the link text pointing at the author, not just present somewhere.
        self.assertInHTML(
            f'<a class="nav-link text-success text-decoration-none px-0" '
            f'href="{author.get_absolute_url()}" title="{author.name}">{author.name}</a>',
            out,
        )

    def test_excludes_authors_from_other_feeds(self):
        other_author = AuthorFactory(name="Grace Hopper")
        PostFactory(authors=[other_author])  # post in a different feed

        out = self.template.render(Context({"feed": self.feed}))

        self.assertNotIn(other_author.get_absolute_url(), out)


class SidebarNavTagsTest(TestCase):
    """The four sidebar inclusion tags share planet/blocks/nav_list.html."""

    def render_tag(self, source, **context):
        return Template("{% load planet_tags %}" + source).render(Context(context))

    def test_authors_for_feed_empty_list_renders_nothing(self):
        out = self.render_tag("{% authors_for_feed feed %}", feed=FeedFactory())

        self.assertNotIn("<nav", out)

    def test_feeds_for_author_lists_only_that_authors_feeds(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=1, posts__authors=[author])
        other_feed = FeedFactory()

        out = self.render_tag("{% feeds_for_author author %}", author=author)

        self.assertIn("Feeds", out)
        # The title must be the link text pointing at the feed, not just present somewhere.
        self.assertInHTML(
            f'<a class="nav-link text-success text-decoration-none px-0" '
            f'href="{feed.get_absolute_url()}" title="{feed.title}">{feed.title}</a>',
            out,
        )
        self.assertNotIn(other_feed.get_absolute_url(), out)

    def test_recent_posts_links_to_posts(self):
        post = PostFactory(title="A recent post")

        out = self.render_tag("{% recent_posts %}")

        self.assertIn("Recent Posts", out)
        self.assertInHTML(
            f'<a class="nav-link text-success text-decoration-none px-0" '
            f'href="{post.get_absolute_url()}" title="{post.title}">{post.title}</a>',
            out,
        )

    def test_recent_blogs_lists_published_blogs_only(self):
        published_feed = FeedWithPostsFactory(posts__size=1, last_checked=timezone.now())
        unpublished_feed = FeedFactory(last_checked=None)  # its blog is not published

        out = self.render_tag("{% recent_blogs %}")

        blog = published_feed.blog
        self.assertIn("Recently Added Blogs", out)
        self.assertInHTML(
            f'<a class="nav-link text-success text-decoration-none px-0" '
            f'href="{blog.get_absolute_url()}" title="{blog.title}">{blog.title}</a>',
            out,
        )
        self.assertNotIn(unpublished_feed.blog.get_absolute_url(), out)

    def test_labels_are_escaped(self):
        item = type("X", (), {"title": "<script>x</script>", "get_absolute_url": "/x/"})()
        source = '{% include "planet/blocks/nav_list.html" with items=items title="T" label_field="title" %}'

        out = Template(source).render(Context({"items": [item]}))

        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)


class GetFirstParagraphTagTest(TestCase):
    """{% get_first_paragraph %} builds the meta description on the post detail page."""

    def render_tag(self, body):
        source = "{% load planet_tags %}{% get_first_paragraph body as excerpt %}{{ excerpt }}"
        return Template(source).render(Context({"body": body}))

    def test_none_body_renders_empty_string(self):
        self.assertEqual(self.render_tag(None), "")

    def test_short_body_is_returned_as_is(self):
        body = "A short intro."

        self.assertEqual(self.render_tag(body), body)

    def test_long_first_sentence_is_preferred(self):
        first = "word " * 20  # 100 chars, over the 80-char threshold
        body = f"{first.strip()}. Second sentence."

        self.assertEqual(self.render_tag(body), first.strip())

    def test_short_sentences_fall_back_to_truncated_text(self):
        body = "One. Two. Three."

        self.assertEqual(self.render_tag(body), body[:80])

    def test_markup_is_stripped_and_whitespace_collapsed(self):
        body = "<p>Hello&nbsp;world</p>\n\t   <b>again</b>"

        out = self.render_tag(body)

        self.assertNotIn("<", out)
        self.assertNotIn("\n", out)
        self.assertNotIn("  ", out)


class AttrTagTest(TestCase):
    def test_resolves_attribute_by_name(self):
        obj = type("X", (), {"title": "T"})()

        out = Template('{% load planet_tags %}{% attr obj "title" %}').render(Context({"obj": obj}))

        self.assertEqual(out.strip(), "T")

    def test_resolves_methods_without_args(self):
        obj = type("X", (), {"get_absolute_url": lambda self: "/x/"})()

        out = Template('{% load planet_tags %}{% attr obj "get_absolute_url" %}').render(Context({"obj": obj}))

        self.assertEqual(out.strip(), "/x/")

    def test_missing_attribute_is_blank_not_error(self):
        out = Template('{% load planet_tags %}{% attr obj "nope" %}').render(Context({"obj": object()}))

        self.assertEqual(out.strip(), "")


class GetAuthorsForBlogTagTest(TestCase):
    """{% get_authors_for_blog %} feeds the author list on the blog detail page."""

    def render_tag(self, blog):
        source = "{% load planet_tags %}{% get_authors_for_blog blog as authors %}{{ authors|join:',' }}"
        return Template(source).render(Context({"blog": blog}))

    def test_returns_authors_of_the_blogs_feeds(self):
        author = AuthorFactory(name="Ada Lovelace")
        feed = FeedWithPostsFactory(posts__size=1, posts__authors=[author])

        # join renders each author via __str__: "name (email)".
        self.assertEqual(self.render_tag(feed.blog), str(author))

    def test_excludes_authors_of_other_blogs(self):
        feed = FeedWithPostsFactory(posts__size=1, posts__authors=[AuthorFactory(name="Ada Lovelace")])
        PostFactory(authors=[AuthorFactory(name="Grace Hopper")])  # different blog

        out = self.render_tag(feed.blog)

        self.assertIn("Ada Lovelace", out)
        self.assertNotIn("Grace Hopper", out)

    def test_blog_without_posts_yields_empty_list(self):
        self.assertEqual(self.render_tag(BlogFactory()), "")


class BlogsForAuthorTagTest(TestCase):
    """{% blogs_for_author %} feeds the blog list on the author pages."""

    def render_tag(self, author):
        source = "{% load planet_tags %}{% blogs_for_author author as blogs %}{{ blogs|join:',' }}"
        return Template(source).render(Context({"author": author}))

    def test_returns_blogs_the_author_published_in(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=1, posts__authors=[author])

        self.assertEqual(self.render_tag(author), str(feed.blog))

    def test_deduplicates_blogs_with_multiple_posts(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=3, posts__authors=[author])

        self.assertEqual(self.render_tag(author), str(feed.blog))

    def test_excludes_blogs_of_other_authors(self):
        author = AuthorFactory()
        FeedWithPostsFactory(posts__size=1, posts__authors=[author])
        other_feed = FeedWithPostsFactory(posts__size=1, posts__authors=[AuthorFactory()])

        self.assertNotIn(str(other_feed.blog), self.render_tag(author))

    def test_uses_prefetched_blogs_without_extra_queries(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=3, posts__authors=[author])
        author = Author.objects.prefetch_related("post_set__feed__blog").get(pk=author.pk)

        with self.assertNumQueries(0):
            self.assertEqual(self.render_tag(author), str(feed.blog))


class PostTitlesTagTest(TestCase):
    """{% post_titles %} builds the comma-separated meta description of list pages."""

    def render_tag(self, posts, limit=None):
        arg = "" if limit is None else f" {limit}"
        source = "{% load planet_tags %}{% post_titles posts" + arg + " as titles %}{{ titles }}"
        return Template(source).render(Context({"posts": posts}))

    def test_joins_titles_with_commas(self):
        feed = FeedWithPostsFactory(posts__size=2)
        posts = feed.post_set.order_by("title")
        expected = ", ".join(posts.values_list("title", flat=True))

        self.assertEqual(self.render_tag(posts), expected)

    def test_default_limit_is_five(self):
        feed = FeedWithPostsFactory(posts__size=7)
        posts = feed.post_set.order_by("title")
        expected = ", ".join(posts.values_list("title", flat=True)[:5])

        self.assertEqual(self.render_tag(posts), expected)

    def test_explicit_limit_narrows_the_list(self):
        feed = FeedWithPostsFactory(posts__size=4)
        posts = feed.post_set.order_by("title")
        expected = ", ".join(posts.values_list("title", flat=True)[:2])

        self.assertEqual(self.render_tag(posts, limit=2), expected)

    def test_empty_queryset_renders_empty_string(self):
        feed = FeedFactory()

        self.assertEqual(self.render_tag(feed.post_set.all()), "")
