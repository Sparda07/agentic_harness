import keyring
import keyring.backend
import pytest

from harness import settings


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own data folder and an in-memory keyring."""
    data = tmp_path / "data"
    data.mkdir()
    settings.configure(data=data)
    keyring.set_keyring(MemoryKeyring())
    from harness import secrets
    secrets.forget_cache()
    yield data
    settings.configure(data=settings.DEFAULT_DATA)


@pytest.fixture
def conn(isolated):
    from harness import db
    c = db.connect()
    db.migrate(c)
    yield c
    c.close()
