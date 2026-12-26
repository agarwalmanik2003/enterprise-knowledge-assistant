import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.config import load_settings


class ConfigTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / ".env"
        path.write_text("DB_HOST=localhost\nDB_PORT=5432\nDB_NAME=demo\n"
                        "DB_USER=reader\nDB_PASSWORD=\n")
        self.enterContext(patch("app.config.ENV_FILE", path))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_file_settings(self):
        settings = load_settings()
        self.assertEqual(settings.host, "localhost")
        self.assertEqual(settings.port, 5432)
        self.assertEqual(settings.password, "")

    def test_environment_wins_and_password_is_hidden(self):
        os.environ.update(DB_PORT="5433", DB_PASSWORD="test-marker")
        settings = load_settings()
        self.assertEqual(settings.port, 5433)
        self.assertEqual(settings.password, "test-marker")
        self.assertNotIn("test-marker", repr(settings))

    def test_invalid_port(self):
        for port in ("abc", "0", "65536"):
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, "DB_PORT"):
                os.environ["DB_PORT"] = port
                load_settings()

    def test_blank_user(self):
        os.environ["DB_USER"] = ""
        with self.assertRaisesRegex(ValueError, "DB_USER"):
            load_settings()
