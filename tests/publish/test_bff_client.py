import pytest
import requests

from publish.bff_client import BffClient, BffError
from publish.hosted import fetch_hosted
from publish.models import PublishError


class FakeResponse:
    def __init__(self, status_code=200, payload=None, content=b""):
        self.status_code = status_code
        self._payload = payload
        self.content = content

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, response=None, exc=None):
        self.response = response or FakeResponse(200, {})
        self.exc = exc
        self.calls = []

    def _call(self, method, url, **kw):
        self.calls.append((method, url, kw))
        if self.exc:
            raise self.exc
        return self.response

    def post(self, url, **kw):
        return self._call("POST", url, **kw)

    def get(self, url, **kw):
        return self._call("GET", url, **kw)


def client(response=None, exc=None):
    session = FakeSession(response, exc)
    return BffClient("http://127.0.0.1:5050", "secret-cookie", session=session), session


def test_cookie_sent_as_session_cookie():
    bff, session = client(FakeResponse(200, {"results": [{"token_id": "t1"}], "count": 1}))
    assert bff.lookup_token("addr") == [{"token_id": "t1"}]
    method, url, kw = session.calls[0]
    assert url == "http://127.0.0.1:5050/api/lookup-token"
    assert kw["json"] == {"address": "addr", "session_cookie": "secret-cookie"}


def test_lookup_404_empty():
    bff, _ = client(FakeResponse(404, {"error": "No token found"}))
    assert bff.lookup_token("addr") == []


def test_upload_partial_failure_names_theme():
    bff, session = client(FakeResponse(200, {
        "base_name": "x",
        "light": {"ok": True, "url": "https://l/x.png", "error": None, "status": 200},
        "dark": {"ok": False, "url": None, "error": "boom", "status": 500},
    }))
    with pytest.raises(BffError, match="dark") as exc:
        bff.upload_pair("x", b"L", b"D")
    assert exc.value.status == 500
    _, url, kw = session.calls[0]
    assert url.endswith("/api/upload-token-image")
    assert kw["data"] == {"session_cookie": "secret-cookie", "base_name": "x"}
    assert set(kw["files"]) == {"light", "dark"}


def test_upload_success_returns_urls():
    bff, _ = client(FakeResponse(200, {
        "light": {"ok": True, "url": "https://l/x.png"},
        "dark": {"ok": True, "url": "https://d/x.png"},
    }))
    assert bff.upload_pair("x", b"L", b"D") == {"light": "https://l/x.png", "dark": "https://d/x.png"}


def test_401_expired():
    bff, _ = client(FakeResponse(401, {"error": "Session expired. Please update your cookie."}))
    with pytest.raises(BffError) as exc:
        bff.widget_detail("w1")
    assert exc.value.expired is True
    assert "Session expired" in str(exc.value)


def test_repr_hides_cookie():
    bff, _ = client()
    assert "secret-cookie" not in repr(bff)


def test_connection_error_mentions_app_py():
    bff, _ = client(exc=requests.ConnectionError("refused"))
    with pytest.raises(PublishError, match="app.py"):
        bff.update_widget("w1", [{"path": ["a"], "value": "b"}])


def test_fetch_hosted_404_none():
    session = FakeSession(FakeResponse(404))
    assert fetch_hosted("https://images.okto.tech/x.png", session=session) is None


def test_fetch_hosted_returns_bytes():
    session = FakeSession(FakeResponse(200, content=b"PNG"))
    assert fetch_hosted("https://images.okto.tech/x.png", session=session) == b"PNG"


def test_fetch_hosted_403_none():
    # S3/CloudFront answers 403 (not 404) for a missing key when listing is denied.
    session = FakeSession(FakeResponse(403))
    assert fetch_hosted("https://images.okto.tech/x.png", session=session) is None
