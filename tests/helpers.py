"""Shared assertion helpers for the test suites."""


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
