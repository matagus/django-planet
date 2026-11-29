from django.conf import settings
from django.test import SimpleTestCase


class TestSettingsTest(SimpleTestCase):
    """The test settings must behave like a deployment, not the example project."""

    def test_debug_is_disabled(self):
        """DEBUG=True masks error handling (bare 500s become tracebacks) and slows every test down."""
        self.assertFalse(settings.DEBUG)

    def test_password_hasher_is_fast(self):
        """Production hashers are deliberately slow; tests create users constantly."""
        self.assertEqual(
            settings.PASSWORD_HASHERS,
            ["django.contrib.auth.hashers.MD5PasswordHasher"],
        )

    def test_no_dead_example_project_wsgi_setting(self):
        """WSGI_APPLICATION used to point at example_project, which does not exist in this repo.

        Django always defines the setting (default None), so check the value, not its presence.
        """
        self.assertIsNone(settings.WSGI_APPLICATION)
