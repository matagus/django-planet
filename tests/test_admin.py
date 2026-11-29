from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse

from planet.admin import AuthorAdmin, FeedAdmin
from planet.models import Author, Blog, Feed
from tests.factories import FeedFactory, FeedWithPostsFactory, PostAuthorDataFactory, PostFactory, AuthorFactory


class AdminTestCase(TestCase):
    """Logs in a superuser once per test; use for any admin view test."""

    def setUp(self):
        self.superuser = User.objects.create_superuser(username="admin", password="password", email="admin@example.com")
        self.client.force_login(self.superuser)


class FeedAdminAddViewTest(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.add_url = reverse("admin:planet_feed_add")

    def test_add_page_shows_only_url_field(self):
        response = self.client.get(self.add_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="url"')
        self.assertNotContains(response, 'name="title"')

    def test_post_valid_url_creates_feed_and_blog(self):
        response = self.client.post(self.add_url, {"url": "https://example.com/feed.xml"}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Feed.objects.count(), 1)
        self.assertEqual(Blog.objects.count(), 1)
        feed = Feed.objects.get()
        self.assertEqual(feed.url, "https://example.com/feed.xml")
        self.assertEqual(feed.title, "example.com")
        self.assertEqual(feed.blog.title, "example.com")

    def test_post_duplicate_url_shows_validation_error(self):
        FeedFactory(url="https://example.com/feed.xml")
        response = self.client.post(self.add_url, {"url": "https://example.com/feed.xml"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A feed with this URL already exists")
        self.assertEqual(Feed.objects.count(), 1)

    def test_post_invalid_url_shows_validation_error(self):
        response = self.client.post(self.add_url, {"url": "not-a-url"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a valid URL")
        self.assertEqual(Feed.objects.count(), 0)

    def test_change_page_shows_full_fieldsets(self):
        feed = FeedFactory()
        change_url = reverse("admin:planet_feed_change", args=[feed.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="title"')
        self.assertContains(response, 'name="url"')


class FeedAdminChangeViewTest(AdminTestCase):
    def test_post_change_saves_edited_fields(self):
        """Saving an existing feed goes through the normal ModelAdmin save path."""
        feed = FeedFactory(title="Old title", url="https://example.com/feed.xml")
        change_url = reverse("admin:planet_feed_change", args=[feed.pk])
        response = self.client.post(
            change_url,
            {
                "title": "New title",
                "url": feed.url,
                "blog": feed.blog.pk,
                "language": feed.language,
                "etag": feed.etag or "",
                "last_modified_0": "",
                "last_modified_1": "",
                "last_checked_0": "",
                "last_checked_1": "",
                "is_active": "on" if feed.is_active else "",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        feed.refresh_from_db()
        self.assertEqual(feed.title, "New title")
        self.assertEqual(Feed.objects.count(), 1)


class FeedAdminAuthorsListTest(AdminTestCase):
    def test_authors_list_shows_author_links(self):
        author = AuthorFactory(name="Ada Lovelace")
        post = PostFactory(authors=[author])
        change_url = reverse("admin:planet_feed_change", args=[post.feed.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ada Lovelace")

    def test_authors_list_shows_no_authors_message(self):
        feed = FeedFactory()
        change_url = reverse("admin:planet_feed_change", args=[feed.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No authors")


class AuthorAdminFeedsListTest(AdminTestCase):
    def test_feeds_list_shows_feed_links(self):
        author = AuthorFactory()
        post = PostFactory(authors=[author])
        change_url = reverse("admin:planet_author_change", args=[author.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, post.feed.title)

    def test_feeds_list_shows_no_feeds_message(self):
        author = AuthorFactory()
        change_url = reverse("admin:planet_author_change", args=[author.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No feeds")


class AdminUnsavedObjectDisplayTest(TestCase):
    """The readonly list displays render a placeholder for objects without a pk."""

    def setUp(self):
        self.request = RequestFactory().get("/")
        self.request.user = AnonymousUser()

    def test_authors_list_shows_placeholder_for_unsaved_feed(self):
        model_admin = FeedAdmin(Feed, AdminSite())
        self.assertEqual(model_admin.authors_list(Feed()), "-")

    def test_feeds_list_shows_placeholder_for_unsaved_author(self):
        model_admin = AuthorAdmin(Author, AdminSite())
        self.assertEqual(model_admin.feeds_list(Author()), "-")


class HasPostsFilterTest(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.list_url = reverse("admin:planet_feed_changelist")

    def test_filter_yes_returns_feeds_with_posts(self):
        feed_with_post = FeedWithPostsFactory(posts__size=1)
        FeedFactory()  # feed without posts
        response = self.client.get(self.list_url, {"has_posts": "yes"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, feed_with_post.title)
        self.assertEqual(response.context["cl"].queryset.count(), 1)

    def test_filter_no_returns_feeds_without_posts(self):
        feed_without_post = FeedFactory()
        FeedWithPostsFactory(posts__size=1)
        response = self.client.get(self.list_url, {"has_posts": "no"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, feed_without_post.title)
        self.assertEqual(response.context["cl"].queryset.count(), 1)


class FeedInlineReadOnlyTest(AdminTestCase):
    def test_feed_link_renders_in_blog_change_page(self):
        feed = FeedFactory()
        change_url = reverse("admin:planet_blog_change", args=[feed.blog.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        feed_url = reverse("admin:planet_feed_change", args=[feed.pk])
        self.assertContains(response, feed_url)
        self.assertContains(response, feed.title)

    def test_inline_has_no_add_form(self):
        feed = FeedFactory()
        change_url = reverse("admin:planet_blog_change", args=[feed.blog.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        # has_add_permission returns False, so no empty add row should appear
        self.assertNotContains(response, 'id="planet_feed-empty"')


class BlogAdminChangelistTest(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.list_url = reverse("admin:planet_blog_changelist")

    def test_changelist_loads(self):
        FeedFactory(language="en", is_active=True)
        FeedFactory(language="es", is_active=False)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)

    def test_changelist_filter_by_language(self):
        feed_en = FeedFactory(language="en")
        FeedFactory(language="es")
        response = self.client.get(self.list_url, {"feed__language": "en"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, feed_en.blog.title)


class PostAuthorDataAdminTest(AdminTestCase):
    def test_list_displays_author_name(self):
        author = AuthorFactory(name="Grace Hopper")
        PostAuthorDataFactory(author=author)
        list_url = reverse("admin:planet_postauthordata_changelist")
        response = self.client.get(list_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Grace Hopper")
