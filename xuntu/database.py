"""连接工厂：每次操作独立连接，事务结束后关闭；可供后续工作线程使用。"""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import sys


if getattr(sys, 'frozen', False):
    from .config import APP_DATA
    DEFAULT_DB = APP_DATA / 'xuntu.sqlite3'
else:
    DEFAULT_DB = Path(__file__).resolve().parent.parent / 'data' / 'xuntu.sqlite3'


class Database:
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction(write=True) as conn:
            # executescript 会先提交已有事务，所以在脚本内显式包裹建表事务。
            schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
            conn.executescript("BEGIN IMMEDIATE;\n" + schema + "\nCOMMIT;")
        from .coach_learning import install
        with self.transaction(write=True) as conn:
            install(conn)

    @contextmanager
    def transaction(self, write=False):
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        # 必须为每个连接显式开启外键。
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
