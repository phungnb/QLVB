import pytest


@pytest.fixture
def store(tmp_path):
    from qlvb.services.store import Store
    s = Store(str(tmp_path / "app"))
    yield s
    s.close()


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    return d
