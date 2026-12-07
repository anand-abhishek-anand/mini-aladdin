"""Password hashing with Argon2id.

A password is never stored; we store a *hash*: a one-way, salted, deliberately slow fingerprint.
Login hashes the attempt with the same salt and parameters and compares. Argon2id is
memory-hard, so guessing billions of passwords on GPUs is expensive. The hash string embeds the
algorithm, parameters and salt, e.g. `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>`.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()  # library defaults follow the RFC 9106 recommendations


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """True when hashing parameters were strengthened since this hash was created."""
    return _hasher.check_needs_rehash(password_hash)
