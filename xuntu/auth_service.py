"""认证、会话与角色权限；不依赖 PySide6，可以单独测试和复用。"""
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import sqlite3

from .security import hash_password, normalize_username, validate_password, verify_password


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class AuthenticationError(ValueError):
    pass


class PermissionDenied(ValueError):
    pass


class Permission(str, Enum):
    ANALYZE = "job.analyze"
    LEARN = "learning.use"
    INTERVIEW = "interview.use"
    OWN_HISTORY = "history.own"
    SETTINGS = "settings.own"
    MANAGE_USERS = "users.manage"
    MANAGE_COURSES = "courses.manage"


USER_PERMISSIONS = frozenset({Permission.ANALYZE, Permission.LEARN, Permission.INTERVIEW,
                              Permission.OWN_HISTORY, Permission.SETTINGS})
ROLE_PERMISSIONS = {
    "user": USER_PERMISSIONS,
    "admin": USER_PERMISSIONS | {Permission.MANAGE_USERS, Permission.MANAGE_COURSES},
}


@dataclass(frozen=True)
class Session:
    user_id: int
    username: str
    auth_version: int


def public_user(row):
    # 登录结果和列表都不把密码哈希交给 UI。
    return {"id": row["id"], "username": row["username"], "nickname": row["nickname"],
            "role": row["role"], "enabled": bool(row["is_active"]), "font_size": row["font_size"]}


class AuthService:
    def __init__(self, database):
        self.db = database
        self.session = None
        self._dummy_hash = hash_password("UnusedTimingPassword")

    @property
    def current_user(self):
        return self.session.username if self.session else None

    @property
    def user(self):
        with self.db.transaction() as conn:
            return public_user(self.require_user(conn))

    def require_user(self, conn):
        if self.session is None:
            raise AuthenticationError("请先登录。")
        row = conn.execute("SELECT * FROM users WHERE id = ?", (self.session.user_id,)).fetchone()
        if row is None or not row["is_active"] or row["auth_version"] != self.session.auth_version:
            self.logout()
            raise AuthenticationError("登录已失效，请重新登录。")
        return row

    def require_permission(self, conn, permission):
        user = self.require_user(conn)
        if permission not in ROLE_PERMISSIONS.get(user["role"], frozenset()):
            raise PermissionDenied("当前账号没有执行此操作的权限。")
        return user

    def can(self, permission):
        with self.db.transaction() as conn:
            try:
                self.require_permission(conn, permission)
                return True
            except (AuthenticationError, PermissionDenied):
                return False

    def register(self, username, password, confirmation):
        username = normalize_username(username)
        validate_password(password)
        if password != confirmation:
            raise ValueError("两次密码不一致。")
        encoded = hash_password(password)
        with self.db.transaction(write=True) as conn:
            # 友好提示 + UNIQUE 约束，两者共同防止重复和并发重复注册。
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
                raise ValueError("账号已存在。")
            try:
                conn.execute(
                    "INSERT INTO users(username, password_hash, nickname, role, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'user', ?, ?)",
                    (username, encoded, username, utc_now(), utc_now()),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("账号已存在或注册信息不符合约束。") from exc

    def bootstrap_admin(self, username, password):
        """仅供本机初始化脚本；常规注册页不调用此方法。"""
        username = normalize_username(username)
        encoded = hash_password(password)
        with self.db.transaction(write=True) as conn:
            if conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
                raise ValueError("管理员已经初始化，请通过管理员页面管理其他账号。")
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
                raise ValueError("该账号已存在，请使用另一个管理员账号名称。")
            conn.execute(
                "INSERT INTO users(username, password_hash, nickname, role, created_at, updated_at) "
                "VALUES (?, ?, ?, 'admin', ?, ?)", (username, encoded, "管理员", utc_now(), utc_now()),
            )

    def login(self, username, password):
        self.logout()
        try:
            username = normalize_username(username)
        except ValueError as exc:
            raise AuthenticationError("账号或密码不正确。") from exc
        # 校验与会话版本读取在同一事务中，避免读取不一致的密码和角色。
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            valid = verify_password(password, row["password_hash"] if row else self._dummy_hash)
            if not row or not valid:
                raise AuthenticationError("账号或密码不正确。")
            if not row["is_active"]:
                raise AuthenticationError("账号已停用，请联系管理员。")
            self.session = Session(row["id"], row["username"], row["auth_version"])
            return public_user(row)

    def logout(self):
        self.session = None

    def update_profile(self, nickname, font_size):
        nickname = nickname.strip()
        if not 1 <= len(nickname) <= 40 or not 13 <= font_size <= 22:
            raise ValueError("昵称应为 1～40 个字符，字号应为 13～22。")
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.SETTINGS)
            conn.execute("UPDATE users SET nickname = ?, font_size = ?, updated_at = ? WHERE id = ?",
                         (nickname, font_size, utc_now(), user["id"]))

    def change_password(self, old, new, confirmation):
        validate_password(new)
        if new != confirmation:
            raise ValueError("两次新密码不一致。")
        encoded = hash_password(new)
        with self.db.transaction(write=True) as conn:
            user = self.require_permission(conn, Permission.SETTINGS)
            if not verify_password(old, user["password_hash"]):
                raise ValueError("当前密码不正确。")
            conn.execute("UPDATE users SET password_hash = ?, auth_version = auth_version + 1, updated_at = ? WHERE id = ?",
                         (encoded, utc_now(), user["id"]))
            # 当前窗口继续使用，其他窗口的旧会话立即失效。
            session = Session(user["id"], user["username"], user["auth_version"] + 1)
        self.session = session

    def list_users(self):
        with self.db.transaction() as conn:
            self.require_permission(conn, Permission.MANAGE_USERS)
            return [public_user(row) for row in conn.execute("SELECT * FROM users ORDER BY id")]

    def update_user(self, username, role, enabled):
        username = normalize_username(username)
        if role not in ROLE_PERMISSIONS or not isinstance(enabled, bool):
            raise ValueError("无效角色或账号状态。")
        with self.db.transaction(write=True) as conn:
            actor = self.require_permission(conn, Permission.MANAGE_USERS)
            target = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if target is None:
                raise ValueError("用户不存在。")
            count = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1").fetchone()[0]
            if target["role"] == "admin" and target["is_active"] and count <= 1 and (role != "admin" or not enabled):
                raise ValueError("至少需要保留一个有效管理员。")
            if target["id"] == actor["id"] and (role != "admin" or not enabled):
                raise ValueError("请由其他管理员调整当前账号，避免失去访问权限。")
            conn.execute("UPDATE users SET role = ?, is_active = ?, "
                         "auth_version = auth_version + CASE WHEN is_active = 1 AND ? = 0 THEN 1 ELSE 0 END, "
                         "updated_at = ? WHERE id = ?",
                         (role, int(enabled), int(enabled), utc_now(), target["id"]))
