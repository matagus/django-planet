from django.test import SimpleTestCase

from planet.management.commands import planet_add_feed
from tests.helpers import mock_parse_feed
from tests.mocks import _make_feed_data


class MockParseFeedTest(SimpleTestCase):
    """The helper must be given exactly one of feed_data or side_effect."""

    def test_neither_argument_raises_type_error(self):
        with self.assertRaises(TypeError):
            mock_parse_feed("planet_add_feed")

    def test_both_arguments_raise_type_error(self):
        with self.assertRaises(TypeError):
            mock_parse_feed("planet_add_feed", _make_feed_data(), side_effect=OSError("boom"))

    def test_feed_data_patches_the_command_namespace(self):
        feed_data = _make_feed_data()
        with mock_parse_feed("planet_add_feed", feed_data) as mock_parse:
            self.assertIs(planet_add_feed.parse_feed, mock_parse)
            self.assertIs(planet_add_feed.parse_feed.return_value, feed_data)

    def test_side_effect_patches_the_command_namespace(self):
        error = OSError("boom")
        with mock_parse_feed("planet_add_feed", side_effect=error) as mock_parse:
            self.assertEqual(mock_parse.side_effect, error)
