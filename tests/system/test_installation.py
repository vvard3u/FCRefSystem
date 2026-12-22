"""Extra check of the packaged application on a new database and after restart."""

import unittest
from urllib.request import urlopen

from harness import Server, database


class InstallationTests(unittest.TestCase):
    def test_empty_database_and_repeat_start(self):
        db = self.enterContext(database())
        tables = "select table_name from information_schema.tables where table_schema='public' order by table_name"
        self.assertEqual(db.execute(tables).fetchall(), [])
        app = self.enterContext(Server(db))
        installed = app.rows(tables)
        self.assertEqual(len(installed), 18)
        for path, marker in [("/actuator/health", b'"UP"'), ("/", b"app.js"), ("/activate.html", b"activate.js")]:
            with self.subTest(path=path), urlopen(app.url + path, timeout=10) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(marker, response.read())
        app.get("/snapshot", None, expected=401)
        person = app.register()
        before = app.get()
        app.stop()
        app.start()
        self.assertEqual(app.rows(tables), installed)
        self.assertEqual(app.get(), before)
        self.assertEqual(app.card(person, person.auth)["id"], person.id)
