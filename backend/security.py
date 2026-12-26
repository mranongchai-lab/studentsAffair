"""
Password hashing (PBKDF2-SHA256) and JWT authentication helpers.
Pure standard-library + PyJWT-free HS256 JWT implementation? No, we use PyJWT
in FastAPI, while PBKDF2 uses Python stdlib hashlib (zero native compile issues).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

PBKDF2_ITERATIONS = 310_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_str, salt, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        ).hex()
        return hmac.compare_digest(dk, expected_hex)
    except Exception:
        return False


def generate_verify_code(avoid_student_code: str = "") -> str:
    avoid = avoid_student_code[-4:].zfill(4) if avoid_student_code else ""
    while True:
        code = f"{secrets.randbelow(10000):04d}"
        if code != avoid:
            return code


if __name__ == "__main__":
    print("ADMIN=" + hash_password("Admin@2569"))
    print("TEACHER=" + hash_password("Teacher@2569"))
