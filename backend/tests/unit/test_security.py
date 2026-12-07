from app.core.security import hash_password, password_needs_rehash, verify_password


def test_hash_is_not_the_password_and_verifies() -> None:
    hashed = hash_password("correct horse battery staple")
    assert "correct horse" not in hashed
    assert hashed.startswith("$argon2id$")
    assert verify_password("correct horse battery staple", hashed)


def test_wrong_password_is_rejected() -> None:
    hashed = hash_password("right-password")
    assert not verify_password("wrong-password", hashed)


def test_same_password_gets_different_salted_hashes() -> None:
    assert hash_password("same") != hash_password("same")


def test_malformed_hash_returns_false_instead_of_raising() -> None:
    assert not verify_password("anything", "not-a-real-hash")


def test_fresh_hash_does_not_need_rehash() -> None:
    assert not password_needs_rehash(hash_password("pw"))
