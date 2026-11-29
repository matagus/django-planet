"""Shared assertion and patching helpers for the test suites."""

from contextlib import ExitStack, contextmanager
from unittest.mock import patch


def mock_parse_feed(command, feed_data=None, *, side_effect=None):
    """Patch ``parse_feed`` where a management command imported it.

    Usage::

        with mock_parse_feed("planet_add_feed", feed_data):
            call_command("planet_add_feed", url)

    Commands do ``from planet.utils import parse_feed``, so the patch must
    target the command module's namespace, not planet.utils. Pass either a
    ``feed_data`` result or a ``side_effect`` exception, never both.

    The patch uses ``autospec=True`` so calls with arguments that the real
    ``parse_feed`` signature would reject fail the test, and the yielded mock
    records calls for ``assert_called_once_with(...)`` checks.
    """
    if (feed_data is None) == (side_effect is None):
        raise TypeError("pass exactly one of feed_data or side_effect")
    target = f"planet.management.commands.{command}.parse_feed"
    if side_effect is not None:
        return patch(target, autospec=True, side_effect=side_effect)
    return patch(target, autospec=True, return_value=feed_data)


@contextmanager
def mock_content_archiving(*commands, fetched="<p>content</p>", delay=0):
    """Enable FETCH_ORIGINAL_CONTENT everywhere it is read, with a mocked fetch.

    Usage::

        with mock_content_archiving("planet_add_feed", fetched="<p>x</p>") as mock_fetch:
            call_command("planet_add_feed", url)

    Each module imports PLANET_CONFIG by value, so the command's copy and
    planet.managers' copy must both be patched; pass every command involved.
    The network fetch itself (planet.models.fetch_post_content) is mocked to
    return ``fetched``; the yielded mock records the calls. With no commands,
    only the managers config and the fetch are patched (queryset-level tests).
    """
    config = {"FETCH_ORIGINAL_CONTENT": True, "FETCH_CONTENT_DELAY": delay}
    with ExitStack() as stack:
        for command in commands:
            stack.enter_context(patch(f"planet.management.commands.{command}.PLANET_CONFIG", config))
        stack.enter_context(patch("planet.managers.PLANET_CONFIG", config))
        yield stack.enter_context(patch("planet.models.fetch_post_content", autospec=True, return_value=fetched))


class CanonicalURLAssertionsMixin:
    """Assertions for the pk-only -> canonical detail URL redirect.

    Every detail view accepts ``/<pk>/`` and permanently redirects to the
    slugified canonical URL from ``get_absolute_url()``. The pk-only URL is
    derived from the canonical one so the helper works for all four models.
    """

    def assert_pk_only_url_redirects_to_canonical(self, obj):
        canonical_url = obj.get_absolute_url()
        pk_only_url = canonical_url.rsplit("/", 2)[0] + "/"
        response = self.client.get(pk_only_url)
        self.assertRedirects(response, canonical_url, status_code=301)
        return canonical_url
