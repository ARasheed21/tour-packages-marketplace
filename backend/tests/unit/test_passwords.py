from app.core.security import hash_password, verify_password


def test_hash_is_argon2id_and_verifies() -> None:
    h = hash_password("Passw0rd!")
    assert h.startswith("$argon2id$")
    assert verify_password("Passw0rd!", h)
    assert not verify_password("wrong", h)


def test_verify_against_garbage_hash_is_false() -> None:
    assert not verify_password("Passw0rd!", "not-a-hash")
