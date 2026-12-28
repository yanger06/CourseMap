"""标准库 PBKDF2 密码存储，格式包含算法版本、成本、盐和摘要。"""
import hashlib
import hmac
import re
import secrets

ITERATIONS = 600_000


def normalize_username(username):
    username = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{3,24}", username, flags=re.ASCII):
        raise ValueError("账号须为 3～24 位英文字母、数字或下划线；不区分大小写。")
    return username


def validate_password(password):
    # 不去除密码中的首尾空格，不做隐式截断。
    if not 8 <= len(password) <= 128:
        raise ValueError("密码长度须为 8～128 个字符。")


def hash_password(password):
    validate_password(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password, encoded):
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        return False
    try:
        algorithm, count, salt_hex, digest_hex = encoded.split("$")
        count = int(count)
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
        if algorithm != "pbkdf2_sha256" or not 600_000 <= count <= 2_000_000:
            return False
        if len(salt) != 16 or len(expected) != 32:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, count)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, AttributeError):
        return False
