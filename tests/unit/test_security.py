"""The real password hasher and token service (the other tests use fakes for these)."""

import pytest

from app.errors import NotAuthenticated
from app.security import Argon2PasswordHasher, JwtTokenService

SECRET = "a-test-secret-that-is-at-least-32-characters-long"


def test_a_password_is_stored_as_a_hash_and_only_the_right_password_verifies():
    hasher = Argon2PasswordHasher()
    stored = hasher.hash("correct horse")
    assert "correct horse" not in stored
    assert hasher.verify(stored, "correct horse") is True
    assert hasher.verify(stored, "wrong horse") is False


def test_a_token_carries_the_user_id():
    tokens = JwtTokenService(SECRET, "HS256", expire_minutes=60)
    assert tokens.read(tokens.create(42)) == 42


def test_an_expired_token_is_refused():
    tokens = JwtTokenService(SECRET, "HS256", expire_minutes=-1)  # already expired when made
    with pytest.raises(NotAuthenticated):
        tokens.read(tokens.create(42))


def test_a_token_signed_with_another_secret_is_refused():
    forged = JwtTokenService("another-secret-another-secret-another-1", "HS256", 60).create(42)
    with pytest.raises(NotAuthenticated):
        JwtTokenService(SECRET, "HS256", 60).read(forged)
