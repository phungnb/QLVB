import pytest

from .kit import User, check_invariants


@pytest.fixture
def user(store):
    u = User(store)
    yield u
    check_invariants(store)
