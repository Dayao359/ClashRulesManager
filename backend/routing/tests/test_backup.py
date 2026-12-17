import sqlite3
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TransactionTestCase

from routing.models import Policy, Rule


class BackupTests(TransactionTestCase):
    def test_backup_reopens_with_original_data_after_live_edit(self):
        policy, _ = Policy.objects.get_or_create(key="direct", defaults={"target": "DIRECT"})
        item = Rule.objects.create(value="before.test", policy=policy)
        output = StringIO()
        with tempfile.TemporaryDirectory() as tmp, self.settings(DATA_DIR=Path(tmp)):
            call_command("backup", stdout=output)
            path = Path(output.getvalue().strip())
            self.assertEqual(path.parent, Path(tmp) / "backups")
            item.value = "after.test"
            item.save()
            copy = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            try:
                self.assertEqual(copy.execute("SELECT value FROM routing_rule").fetchall(), [("before.test",)])
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            finally:
                copy.close()
            self.assertEqual(Rule.objects.get().value, "after.test")
