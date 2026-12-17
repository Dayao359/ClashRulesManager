import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone


class Command(BaseCommand):
    help = "在线备份 SQLite 到数据目录下的 backups，并验证结构和外键。"

    def handle(self, *args, **options):
        directory = Path(settings.DATA_DIR) / "backups"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S-%f")
        target = directory / f"rules-{stamp}.sqlite3"
        connection.ensure_connection()
        if connection.in_atomic_block:
            raise CommandError("请在数据库写入事务结束后运行备份。")
        temporary = target.with_suffix(".partial")
        temporary.touch(mode=0o600, exist_ok=False)
        copy = sqlite3.connect(temporary)
        try:
            connection.connection.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise CommandError("数据库完整性检查未通过。")
            if copy.execute("PRAGMA foreign_key_check").fetchone():
                raise CommandError("备份的外键校验未通过。")
            copy.execute("SELECT COUNT(*) FROM routing_release").fetchone()
        finally:
            copy.close()
        temporary.rename(target)
        self.stdout.write(str(target))
