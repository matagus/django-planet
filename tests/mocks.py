from unittest.mock import MagicMock


def _make_feed_data(
    href="https://example.com/feed.xml",
    title="",
    link="",
    feed_id="feed-id",
    subtitle="",
):
    """Create a mock feedparser feed_data object."""
    feed_data = MagicMock()
    feed_data.href = href
    feed_data.status = 200
    feed_data.bozo = False
    feed_data.entries = []
    feed_data.feed = {
        "title": title,
        "link": link,
        "subtitle": subtitle,
        "id": feed_id,
        "language": "en",
    }
    feed_data.get = lambda key, default=None: {
        "etag": None,
        "updated_parsed": None,
    }.get(key, default)
    return feed_data


def _make_entry_data(link="", title="", authors=None, author=""):
    """Create a mock feedparser entry_data object."""
    if authors is None:
        authors = []

    class MockEntryData(dict):
        def get(self, key, default=""):
            data = {
                "link": link,
                "title": title,
                "authors": authors,
                "author": author,
            }
            return data.get(key, default)

        @property
        def published_parsed(self):
            raise AttributeError("published_parsed")

        @property
        def summary_detail(self):
            raise AttributeError("summary_detail")

        @property
        def summary(self):
            return "Test summary"

    return MockEntryData()


def mock_http_response(body=b"", charset="utf-8"):
    """Mock the urlopen() context-manager response for fetch_post_content().

    ``charset=None`` models a response without a Content-Type charset, which
    makes the fetcher fall back to utf-8.
    """
    response = MagicMock()
    response.read.return_value = body if isinstance(body, bytes) else body.encode("utf-8")
    response.headers.get_content_charset.return_value = charset
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    return response


def make_entry(link="https://example.com/post", title="", authors=None, **extra):
    """A plain-dict feedparser entry, as the management commands consume them.

    Defaults to a valid entry URL; pass ``link=""`` for the skip paths and an
    explicit URL whenever a test asserts on it. The commands read entries with
    ``.get()`` only, so a dict is enough; ``_make_entry_data()`` models the
    attribute-access paths of the managers instead. Extra keys (e.g.
    ``summary``, ``published_parsed``) pass through.
    """
    return {"link": link, "title": title, "authors": authors if authors is not None else [], **extra}


def _make_unreachable_feed_data(exception=None):
    """Mock the feedparser result of a fetch that never reached the server.

    feedparser does not raise on network errors: it returns a bozo result with
    no ``href``, no ``status`` and no entries.
    """
    feed_data = MagicMock(spec=["bozo", "bozo_exception", "entries", "feed", "get"])
    feed_data.bozo = True
    feed_data.bozo_exception = exception or OSError("nodename nor servname provided")
    feed_data.entries = []
    feed_data.feed = {}
    feed_data.get = lambda key, default=None: default
    return feed_data


def _make_bozo_feed_data(href="https://example.com/not-a-feed", exception=None):
    """Mock a URL that answered 200 with something that is not a feed.

    feedparser sets ``href`` (so the URL is known) but flags ``bozo`` and finds
    no entries.
    """
    feed_data = _make_feed_data(href=href)
    feed_data.bozo = True
    feed_data.bozo_exception = exception or ValueError("document declared as us-ascii, but parsed as utf-8")
    feed_data.entries = []
    feed_data.feed = {}
    return feed_data
