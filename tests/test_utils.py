import hashlib
import time
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from planet.settings import PLANET_CONFIG
from planet.utils import fetch_post_content, md5_hash, normalize_language, parse_feed, to_datetime
from tests.mocks import _make_feed_data, mock_http_response


class ParseFeedTest(TestCase):
    @patch("planet.utils.feedparser.parse", autospec=True)
    def test_no_etag_no_modified(self, mock_parse):
        mock_parse.return_value = _make_feed_data()
        parse_feed("https://example.com/feed.xml")
        args, kwargs = mock_parse.call_args
        self.assertEqual(args, ("https://example.com/feed.xml",))
        self.assertEqual(kwargs["agent"], PLANET_CONFIG["USER_AGENT"])
        self.assertNotIn("etag", kwargs)
        self.assertNotIn("modified", kwargs)

    @patch("planet.utils.feedparser.parse", autospec=True)
    def test_with_etag(self, mock_parse):
        mock_parse.return_value = _make_feed_data()
        parse_feed("https://example.com/feed.xml", etag="abc123")
        _, kwargs = mock_parse.call_args
        self.assertEqual(kwargs["etag"], "abc123")
        self.assertNotIn("modified", kwargs)

    @patch("planet.utils.feedparser.parse", autospec=True)
    def test_with_modified_only(self, mock_parse):
        mock_parse.return_value = _make_feed_data()
        parse_feed("https://example.com/feed.xml", modified="Mon, 01 Jan 2024 00:00:00 GMT")
        _, kwargs = mock_parse.call_args
        self.assertEqual(kwargs["modified"], "Mon, 01 Jan 2024 00:00:00 GMT")
        self.assertNotIn("etag", kwargs)

    @patch("planet.utils.feedparser.parse", autospec=True)
    def test_etag_takes_precedence_over_modified(self, mock_parse):
        """When both validators are known, only the etag is sent as a conditional header."""
        mock_parse.return_value = _make_feed_data()
        parse_feed("https://example.com/feed.xml", etag="abc123", modified="Mon, 01 Jan 2024 00:00:00 GMT")
        _, kwargs = mock_parse.call_args
        self.assertEqual(kwargs["etag"], "abc123")
        self.assertNotIn("modified", kwargs)

    @patch("planet.utils.feedparser.parse", autospec=True)
    def test_returns_parsed_result(self, mock_parse):
        result = _make_feed_data()
        mock_parse.return_value = result
        self.assertIs(parse_feed("https://example.com/feed.xml"), result)


class FetchPostContentTest(TestCase):
    @patch("planet.utils.urllib.request.urlopen", autospec=True)
    @patch("planet.utils.urllib.request.Request", autospec=True)
    def test_success_returns_summary(self, mock_request, mock_urlopen):
        mock_urlopen.return_value = mock_http_response("<html><body><p>Hello world</p></body></html>")

        result = fetch_post_content("https://example.com/post")
        self.assertIsNotNone(result)
        self.assertIn("Hello world", result)
        mock_request.assert_called_once_with(
            "https://example.com/post", headers={"User-Agent": PLANET_CONFIG["USER_AGENT"]}
        )
        mock_urlopen.assert_called_once_with(mock_request.return_value, timeout=10)

    @patch("planet.utils.urllib.request.urlopen", autospec=True)
    @patch("planet.utils.urllib.request.Request", autospec=True)
    def test_missing_charset_falls_back_to_utf8(self, mock_request, mock_urlopen):
        mock_urlopen.return_value = mock_http_response("<html><body><p>Café crème</p></body></html>", charset=None)

        result = fetch_post_content("https://example.com/post")
        self.assertIsNotNone(result)
        self.assertIn("Café crème", result)

    @patch("planet.utils.urllib.request.urlopen", autospec=True, side_effect=OSError("timeout"))
    @patch("planet.utils.urllib.request.Request", autospec=True)
    def test_exception_returns_none(self, mock_request, mock_urlopen):
        result = fetch_post_content("https://example.com/post")
        self.assertIsNone(result)
        mock_urlopen.assert_called_once_with(mock_request.return_value, timeout=10)


class NormalizeLanguageTest(SimpleTestCase):
    def test_none_returns_none(self):
        self.assertIsNone(normalize_language(None))

    def test_locale_stripped_to_language(self):
        self.assertEqual(normalize_language("en-US"), "en")

    def test_plain_language_unchanged(self):
        self.assertEqual(normalize_language("es"), "es")

    def test_case_is_preserved_not_lowercased(self):
        self.assertEqual(normalize_language("EN_us"), "EN_us")  # only "-" separates, not "_"
        self.assertEqual(normalize_language("pt-BR"), "pt")

    def test_empty_string_stays_empty(self):
        self.assertEqual(normalize_language(""), "")

    def test_only_the_first_segment_is_kept(self):
        self.assertEqual(normalize_language("zh-Hant-TW"), "zh")


class ToDatetimeTest(SimpleTestCase):
    """feedparser hands us time.struct_time values; invalid ones must not raise."""

    def test_valid_struct_becomes_an_aware_datetime(self):
        now = timezone.now().replace(microsecond=0)
        # mktime() reads the struct as local time, so build it with localtime().
        struct = time.localtime(now.timestamp())

        result = to_datetime(struct)

        self.assertEqual(result, now)
        self.assertTrue(timezone.is_aware(result))

    def test_none_returns_none(self):
        self.assertIsNone(to_datetime(None))

    def test_invalid_struct_returns_none(self):
        self.assertIsNone(to_datetime("not a time struct"))


class Md5HashTest(SimpleTestCase):
    def test_matches_md5_of_the_utf8_bytes(self):
        url = "https://example.com/café/feed.xml"

        self.assertEqual(md5_hash(url), hashlib.md5(url.encode("utf-8")).hexdigest())

    def test_is_stable_for_the_same_input(self):
        url = "https://example.com/feed.xml"

        self.assertEqual(md5_hash(url), md5_hash(url))
