from app.core.security import hash_password, issue_session, verify_password, verify_session

SECRET = "x" * 40


def test_password_roundtrip():
    h = hash_password("correct horse battery")
    assert h.startswith("scrypt$")
    assert verify_password("correct horse battery", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", "garbage")


def test_hashes_are_salted():
    assert hash_password("same") != hash_password("same")


def test_session_valid_until_expiry():
    tok = issue_session(SECRET, 60, now=1000)
    assert verify_session(tok, SECRET, now=1059)
    assert not verify_session(tok, SECRET, now=1061)


def test_session_rejects_tampering_and_wrong_key():
    tok = issue_session(SECRET, 60, now=1000)
    payload, sig = tok.split(".")
    assert not verify_session(f"{payload}x.{sig}", SECRET, now=1000)
    assert not verify_session(tok, "y" * 40, now=1000)
    assert not verify_session("not-a-token", SECRET)
