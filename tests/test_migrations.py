from importlib import import_module

from django.apps import apps
from django.test import TestCase

from tests.factories import FeedFactory
from planet.utils import md5_hash


class FixFeedGuidMigrationTest(TestCase):
    """Exercise the 0003 data migration against the current schema.

    The function only reads ``url`` and writes ``guid``, both unchanged since
    0003, so calling it with the live app registry is equivalent to running it
    at that point in the migration history.
    """

    def test_recomputes_guid_as_md5_of_url(self):
        feed = FeedFactory(url="https://example.com/feed.xml")
        self.assertNotEqual(feed.guid, md5_hash(feed.url))

        migration = import_module("planet.migrations.0003_fix_feed_guid")
        migration.recompute_feed_guids(apps, None)

        feed.refresh_from_db()
        self.assertEqual(feed.guid, md5_hash(feed.url))

    def test_no_feeds_is_a_noop(self):
        migration = import_module("planet.migrations.0003_fix_feed_guid")
        migration.recompute_feed_guids(apps, None)  # should not raise
