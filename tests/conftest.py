import keyring
import pytest
from keyring.backend import KeyringBackend


class MemoryKeyring(KeyringBackend):
    """In-memory credential store so tests never touch the real Windows Credential Manager."""

    priority = 1

    def __init__(self):
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.store:
            raise keyring.errors.PasswordDeleteError("not found")
        del self.store[(service, username)]


@pytest.fixture
def memory_keyring():
    """Swap in the fake keyring for one test, then restore the real one."""
    previous = keyring.get_keyring()
    fake = MemoryKeyring()
    keyring.set_keyring(fake)
    yield fake
    keyring.set_keyring(previous)


@pytest.fixture
def conn(tmp_path, memory_keyring):
    from todo.storage import open_store

    c = open_store(tmp_path)
    yield c
    c.close()


@pytest.fixture(scope="session")
def warm_sdk():
    """Import the Anthropic SDK once (it takes ~12s on the dev machine). The app does the same
    thing in a background thread; tests that make AI calls depend on this so they measure the
    logic under test, not the import."""
    from todo.ai import features

    features.warm_up()


def pytest_collection_modifyitems(items):
    # Any test using the AI service or the Claude adapter needs the SDK warm.
    for item in items:
        if item.fspath.basename in ("test_ai_service.py", "test_ai_claude.py"):
            item.fixturenames.insert(0, "warm_sdk")
