"""首个管理员的可信本机初始化入口，不在 GUI 中开放。"""
import argparse
from getpass import getpass

from xuntu.auth_service import AuthService
from xuntu.database import Database, DEFAULT_DB


def main():
    parser = argparse.ArgumentParser(description="循图：初始化首个管理员")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="必须与 GUI 使用同一数据库路径")
    parser.add_argument("--username", default="admin")
    args = parser.parse_args()
    password = getpass("管理员密码（8～128 字符）：")
    confirmation = getpass("再次输入：")
    if password != confirmation:
        parser.exit(1, "两次密码不一致。\n")
    try:
        AuthService(Database(args.db)).bootstrap_admin(args.username, password)
    except ValueError as exc:
        parser.exit(1, str(exc) + "\n")
    print("管理员已创建。数据库：" + str(Database(args.db).path))


if __name__ == "__main__":
    main()
