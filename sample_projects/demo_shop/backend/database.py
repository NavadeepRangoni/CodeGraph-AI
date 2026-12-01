import sqlite3


def find_user(username: str) -> tuple[bytes, bytes] | None:
    with sqlite3.connect("shop.db") as connection:
        return connection.execute(
            "SELECT salt, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
