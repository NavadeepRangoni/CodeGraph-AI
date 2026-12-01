import hashlib
import hmac

from database import find_user


def authenticate(username: str, password: str) -> bool:
    user = find_user(username)
    if user is None:
        return False
    salt, expected = user
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return hmac.compare_digest(actual, expected)
