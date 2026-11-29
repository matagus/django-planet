from urllib.parse import urlparse

from django.core.exceptions import ValidationError
from django.test import TestCase

from planet.models import Post

from tests.factories import DEFAULT_POSTS_PER_FEED, AuthorFactory, FeedWithPostsFactory, PostFactory


class AuthorFactoryTest(TestCase):
    def test_email_is_valid(self):
        """The old default interpolated the name ('Author #0@gmail.com'), which contains a space."""
        author = AuthorFactory()

        self.assertNotIn(" ", author.email)
        author.full_clean()  # EmailField validation must accept it

    def test_emails_are_unique_across_authors(self):
        authors = AuthorFactory.create_batch(size=3)

        self.assertEqual(len({a.email for a in authors}), 3)


class FeedWithPostsFactoryTest(TestCase):
    def test_creates_default_number_of_posts_for_the_feed(self):
        feed = FeedWithPostsFactory()

        self.assertEqual(Post.objects.for_feed(feed).count(), DEFAULT_POSTS_PER_FEED)

    def test_posts_size_kwarg_controls_how_many_posts_are_created(self):
        feed = FeedWithPostsFactory(posts__size=5)

        self.assertEqual(Post.objects.for_feed(feed).count(), 5)

    def test_posts_kwargs_are_forwarded_to_post_factory(self):
        author = AuthorFactory()
        feed = FeedWithPostsFactory(posts__size=2, posts__authors=[author])

        self.assertEqual(Post.objects.for_feed(feed).for_author(author).count(), 2)

    def test_build_strategy_creates_no_rows(self):
        feed = FeedWithPostsFactory.build()

        self.assertIsNone(feed.pk)
        self.assertEqual(Post.objects.count(), 0)


class PostFactoryTest(TestCase):
    def test_url_is_a_valid_http_url(self):
        """The old default embedded the blog URL inside the path ('post-http://…'), which is not a usable URL."""
        post = PostFactory()

        parsed = urlparse(post.url)
        self.assertIn(parsed.scheme, ("http", "https"))
        self.assertTrue(parsed.netloc)
        self.assertNotIn("://", parsed.path)
        post.full_clean(exclude=["guid", "date_published"])  # URLField validation must accept it

    def test_urls_are_unique_across_posts(self):
        posts = PostFactory.create_batch(size=3)

        self.assertEqual(len({p.url for p in posts}), 3)

    def test_malformed_url_fails_model_validation(self):
        """Sanity check that full_clean() above can actually catch a bad URL."""
        post = PostFactory.build(url="post-http://example.com/.html")

        with self.assertRaises(ValidationError) as ctx:
            post.full_clean(exclude=["guid", "date_published"])
        self.assertIn("url", ctx.exception.message_dict)
