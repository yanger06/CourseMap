"""循图本机维护入口，不启动 GUI 或业务引擎。"""
import argparse
from contextlib import closing, contextmanager
from getpass import getpass
from pathlib import Path
import sqlite3

from xuntu.auth_service import AuthService
from xuntu.database import DEFAULT_DB
from xuntu.maintenance import backup_database, export_learning, restore_database


class _ExistingDatabase:
    def __init__(self, path):
        # 普通 Database 构造时会建库、补表；维护命令不能在登录前修改用户指定的文件。
        path = path.expanduser()
        if path.is_symlink() or not path.is_file():
            raise ValueError('请用 --db 指定已存在的循图数据库文件，不能使用链接。')
        self.path = path.resolve(strict=True)

    @contextmanager
    def transaction(self):
        # 登录、导出和备份都只读；只有恢复函数在独立的事务中打开写连接。
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA trusted_schema=OFF')
            conn.execute('BEGIN')
            yield conn


def main(argv=None):
    parser = argparse.ArgumentParser(description='循图：本机备份、恢复与个人学习记录导出')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB, help='必须与 GUI 使用同一数据库路径')
    parser.add_argument('--username', default='admin', help='登录账号，默认为 admin')
    parser.add_argument('action', choices=('backup', 'restore', 'export'), help='备份、恢复或导出 Markdown')
    parser.add_argument('path', type=Path, help='新文件的路径；恢复时为可信的本地 SQLite 备份')
    parser.add_argument('--confirm', action='store_true', help='确认已退出所有界面并将整库恢复到备份状态')
    args = parser.parse_args(argv)
    if args.action == 'restore' and not args.confirm:
        parser.error('恢复将替换所有账号和数据。请先退出所有循图界面，确认后加 --confirm，恢复后须重新登录。')
    try:
        service = AuthService(_ExistingDatabase(args.db))
        service.login(args.username, getpass('登录密码：'))
        if args.action == 'restore':
            fallback = restore_database(service, args.path)
            print(f'恢复成功，请使用备份中的账号重新登录。恢复前的回退副本：{fallback}')
        elif args.action == 'backup':
            print('整库备份（含所有账号数据，请妥善保管）：', backup_database(service, args.path))
        else:
            print('个人学习记录：', export_learning(service, args.path))
    except ValueError as exc:
        parser.exit(1, f'{exc}\n')
    except (OSError, sqlite3.Error):
        parser.exit(1, '数据库无法打开或读取，请检查 --db 路径、权限和文件完整性。\n')


if __name__ == '__main__':
    main()
