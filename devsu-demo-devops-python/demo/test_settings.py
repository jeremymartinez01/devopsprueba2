import os
import runpy
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from environ import Env


class EnvironmentSettingsTests(SimpleTestCase):
    def load_settings(self, **variables):
        environment = {'DJANGO_SECRET_KEY': 'test-only-key', **variables}
        with (
            patch.dict(os.environ, environment, clear=True),
            patch('environ.Env.read_env'),
        ):
            return runpy.run_path(str(Path(__file__).with_name('settings.py')))

    def test_debug_defaults_to_false(self):
        self.assertIs(self.load_settings()['DEBUG'], False)

    def test_debug_is_parsed_as_a_boolean(self):
        for value, expected in [('False', False), ('True', True)]:
            with self.subTest(value=value):
                self.assertIs(self.load_settings(DJANGO_DEBUG=value)['DEBUG'], expected)

    def test_allowed_hosts_are_read_as_a_list(self):
        settings = self.load_settings(
            DJANGO_ALLOWED_HOSTS='api.example.test, 127.0.0.1, ,localhost'
        )
        self.assertEqual(
            settings['ALLOWED_HOSTS'], ['api.example.test', '127.0.0.1', 'localhost']
        )

    def test_missing_secret_key_prevents_startup(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch('environ.Env.read_env'),
            self.assertRaisesMessage(ImproperlyConfigured, 'DJANGO_SECRET_KEY'),
        ):
            runpy.run_path(str(Path(__file__).with_name('settings.py')))

    def test_empty_secret_key_prevents_startup(self):
        for value in ['', '   ']:
            with self.subTest(value=value):
                with self.assertRaisesMessage(ImproperlyConfigured, 'must not be empty'):
                    self.load_settings(DJANGO_SECRET_KEY=value)

    def test_sqlite_defaults_to_project_directory(self):
        settings = self.load_settings()
        database = settings['DATABASES']['default']
        self.assertEqual(database['ENGINE'], 'django.db.backends.sqlite3')
        self.assertEqual(database['NAME'], settings['BASE_DIR'] / 'db.sqlite3')

    def test_legacy_sqlite_name_is_preserved_with_empty_url(self):
        settings = self.load_settings(DATABASE_URL='', DATABASE_NAME='local.sqlite3')
        self.assertEqual(
            settings['DATABASES']['default']['NAME'],
            settings['BASE_DIR'] / 'local.sqlite3',
        )

    def test_sqlite_url_supports_relative_absolute_and_memory_databases(self):
        for url, name in [
            ('sqlite:///custom.sqlite3', Path(__file__).resolve().parent.parent / 'custom.sqlite3'),
            ('sqlite:////tmp/devsu-test.sqlite3', Path('/tmp/devsu-test.sqlite3')),
            ('sqlite:///:memory:', ':memory:'),
        ]:
            with self.subTest(url=url):
                settings = self.load_settings(DATABASE_URL=url)
                self.assertEqual(settings['DATABASES']['default']['NAME'], name)

    def test_postgresql_url_overrides_sqlite_and_preserves_tls_options(self):
        settings = self.load_settings(
            DATABASE_URL=(
                'postgresql://app_user:example%40password@db.example.test:5433/'
                'app_database?sslmode=require'
            ),
            DATABASE_NAME='ignored.sqlite3',
            DATABASE_CONNECT_TIMEOUT='3',
            DATABASE_CONN_MAX_AGE='60',
        )
        database = settings['DATABASES']['default']
        self.assertEqual(database['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(database['NAME'], 'app_database')
        self.assertEqual(database['USER'], 'app_user')
        self.assertEqual(database['PASSWORD'], 'example@password')
        self.assertEqual(database['HOST'], 'db.example.test')
        self.assertEqual(str(database['PORT']), '5433')
        self.assertEqual(database['OPTIONS']['sslmode'], 'require')
        self.assertEqual(database['OPTIONS']['connect_timeout'], 3)
        self.assertEqual(database['CONN_MAX_AGE'], 60)
        self.assertIs(database['CONN_HEALTH_CHECKS'], True)

    def test_invalid_connection_limits_prevent_startup(self):
        for variables in [
            {'DATABASE_CONN_MAX_AGE': '-1'},
            {'DATABASE_URL': 'postgresql://localhost/app', 'DATABASE_CONNECT_TIMEOUT': '0'},
        ]:
            with self.subTest(variables=variables):
                with self.assertRaises(ImproperlyConfigured):
                    self.load_settings(**variables)

    def test_unsupported_database_engine_prevents_startup(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'PostgreSQL or SQLite'):
            self.load_settings(DATABASE_URL='mysql://localhost/app')

    def test_connection_timeout_cannot_be_disabled_via_url(self):
        settings = self.load_settings(
            DATABASE_URL='postgresql://localhost/app?connect_timeout=0'
        )
        self.assertEqual(
            settings['DATABASES']['default']['OPTIONS']['connect_timeout'], 5
        )

    def test_process_environment_takes_precedence_over_dotenv(self):
        read_env = Env.read_env

        def read_local_env(*args, **kwargs):
            return read_env(
                StringIO('DJANGO_SECRET_KEY=file-only-key\nDJANGO_DEBUG=True\n'),
                **kwargs,
            )

        with (
            patch.dict(
                os.environ,
                {'DJANGO_SECRET_KEY': 'process-only-key', 'DJANGO_DEBUG': 'False'},
                clear=True,
            ),
            patch.object(Path, 'is_file', return_value=True),
            patch('environ.Env.read_env', side_effect=read_local_env),
        ):
            settings = runpy.run_path(str(Path(__file__).with_name('settings.py')))

        self.assertEqual(settings['SECRET_KEY'], 'process-only-key')
        self.assertIs(settings['DEBUG'], False)
