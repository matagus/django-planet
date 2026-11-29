"""Shared assertion and patching helpers for the test suites."""

from unittest.mock import patch


def mock_parse_feed(command, feed_data=None, *, side_effect=None):
    """Patch ``parse_feed`` where a management command imported it.

    Usage::

        with mock_parse_feed("planet_add_feed", feed_data):
            call_command("planet_add_feed", url)

    Commands do ``from planet.utils import parse_feed``, so the patch must
    target the command module's namespace, not planet.utils. Pass either a
    ``feed_data`` result or a ``side_effect`` exception, never both.
    """
    if (feed_data is None) == (side_effect is None):
        raise TypeError("pass exactly one of feed_data or side_effect")
    target = f"planet.management.commands.{command}.parse_feed"
    if side_effect is not None:
        return patch(target, side_effect=side_effect)
    return patch(target, return_value=feed_data)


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
