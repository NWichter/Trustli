import pytest
from starlette.testclient import TestClient

from app import visitor

TEST_VISITOR = "test-visitor-0001"


@pytest.fixture(autouse=True)
def _one_visitor(monkeypatch):
    """Tests act as one visitor: direct module calls and TestClient requests share the same state key."""
    token = visitor.set_current(TEST_VISITOR)
    original = TestClient.__init__

    def init(self, *args, headers=None, **kwargs):
        original(self, *args, headers={"X-Visitor-Id": TEST_VISITOR, **(headers or {})}, **kwargs)

    monkeypatch.setattr(TestClient, "__init__", init)
    yield
    visitor.reset(token)
