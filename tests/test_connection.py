import unittest
from io import StringIO
from unittest.mock import patch

import psycopg

from app.config import DatabaseSettings
from app.database import connection


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        settings = DatabaseSettings("localhost", 5432, "demo", "reader", "")
        self.enterContext(patch.object(connection, "load_settings", return_value=settings))
        self.connect = self.enterContext(patch.object(psycopg, "connect"))
        self.database = self.connect.return_value.__enter__.return_value
        self.cursor = self.database.cursor.return_value.__enter__.return_value
        self.output = self.enterContext(patch("sys.stdout", StringIO()))
        self.errors = self.enterContext(patch("sys.stderr", StringIO()))
        self.identity = ("demo", "reader", "18", "1.0.0")

    def test_success(self):
        self.cursor.fetchone.side_effect = [self.identity, (1.0,)]
        self.assertEqual(connection.main(), 0)
        self.connect.assert_called_once_with(
            host="localhost", port=5432, dbname="demo", user="reader",
            password="", connect_timeout=5,
        )
        self.assertIn("pgvector 1.0.0", self.output.getvalue())
        self.assertEqual(self.cursor.execute.call_args_list[0].args[1], ("vector",))
        self.assertEqual(self.cursor.execute.call_args.args[1], ("[1,2,3]", "[1,2,3]"))
        self.database.cursor.return_value.__exit__.assert_called_once()
        self.connect.return_value.__exit__.assert_called_once()

    def test_wrong_identity_or_missing_extension(self):
        for row in [("other", "reader", "18", "1.0.0"),
                    ("demo", "other", "18", "1.0.0"),
                    ("demo", "reader", "18", None)]:
            with self.subTest(row=row):
                self.cursor.fetchone.return_value = row
                self.assertEqual(connection.main(), 1)

    def test_wrong_similarity(self):
        self.cursor.fetchone.side_effect = [self.identity, (0.5,)]
        self.assertEqual(connection.main(), 1)
        self.assertIn("similarity", self.errors.getvalue())
        self.connect.return_value.__exit__.assert_called_once()

    def test_driver_error_is_hidden(self):
        self.connect.side_effect = psycopg.OperationalError("private-marker")
        self.assertEqual(connection.main(), 1)
        self.assertIn("Connection failed", self.errors.getvalue())
        self.assertNotIn("private-marker", self.errors.getvalue() + self.output.getvalue())
