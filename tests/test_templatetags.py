from django.template import Context, Template
from django.test import TestCase

from .factories import AuthorFactory, FeedFactory, PostFactory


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
