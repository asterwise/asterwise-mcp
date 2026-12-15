"""/oauth/revoke tells the client the truth and passes on who is asking.

Until 2026-12 it always answered 200 and sent no caller address: a revoke the
API refused (rate limit, outage) left the connection live, unseen.
"""

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

import server as srv

SHARED = "160.79.104.10"


class _Upstream:
    def __init__(self, status=200, headers=None, content=b"", error=None):
        self.status, self.headers, self.content, self.error = status, headers or {}, content, error
        self.calls = []

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, url, json=None, headers=None):
        self.calls.append((url, json, headers))
        if self.error:
            raise self.error
        return type("R", (), {"status_code": self.status, "headers": self.headers, "content": self.content})()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ASTERWISE_API_BASE_URL", "https://api.example.com")
    monkeypatch.setattr(srv, "forwarded_client_ip_headers", lambda ip: {"X-Asterwise-Client-IP": ip})
    srv._oauth_attempts.clear()
    yield
    srv._oauth_attempts.clear()


async def _revoke(monkeypatch, upstream, n=1, token="t"):
    monkeypatch.setattr(srv.httpx, "AsyncClient", upstream)
    transport = ASGITransport(app=srv.app, client=(SHARED, 443))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        return [await c.post("/oauth/revoke", data={"token": token, "client_id": "c"}) for _ in range(n)]


async def test_done_is_200_and_the_caller_address_is_passed_on(monkeypatch):
    up = _Upstream()
    (r,) = await _revoke(monkeypatch, up)
    assert r.status_code == 200
    url, body, headers = up.calls[0]
    assert url == "https://api.example.com/v1/oauth/revoke"
    assert body == {"token": "t", "client_id": "c"}
    assert headers == {"X-Asterwise-Client-IP": SHARED}


@pytest.mark.parametrize(
    "upstream,wait",
    [
        (_Upstream(status=429, headers={"retry-after": "17"}), "17"),
        (_Upstream(status=500), "60"),
        (_Upstream(status=503, headers={"retry-after": "soon"}), "60"),
        (_Upstream(error=httpx.ConnectError("down")), "60"),
    ],
)
async def test_not_done_is_503_with_retry_after(monkeypatch, upstream, wait):
    (r,) = await _revoke(monkeypatch, upstream)
    assert r.status_code == 503
    assert r.headers["retry-after"] == wait
    assert r.json()["error"] == "temporarily_unavailable"


async def test_an_api_verdict_is_passed_on(monkeypatch):
    up = _Upstream(status=400, headers={"content-type": "application/json"},
                   content=b'{"error":"invalid_request"}')
    (r,) = await _revoke(monkeypatch, up)
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_request"}


async def test_no_api_configured_is_503(monkeypatch):
    monkeypatch.delenv("ASTERWISE_API_BASE_URL")
    (r,) = await _revoke(monkeypatch, _Upstream())
    assert r.status_code == 503


async def test_one_token_is_limited_others_are_not(monkeypatch):
    up = _Upstream()
    codes = [r.status_code for r in await _revoke(monkeypatch, up, n=srv._OAUTH_PER_GRANT_MAX + 1)]
    # RFC 7009 2.2.1: 503 means "the token is still valid, try again".
    assert codes == [200] * srv._OAUTH_PER_GRANT_MAX + [503]
    (other,) = await _revoke(monkeypatch, up, token="another")
    assert other.status_code == 200


def test_revoke_key_hides_the_token():
    key = srv._oauth_revoke_key({"token": "secret-token"})
    assert key and "secret-token" not in key
    assert srv._oauth_revoke_key({"token": " "}) is None
    assert srv._oauth_revoke_key(None) is None


def test_instructions_say_how_to_get_access():
    text = srv.mcp.instructions
    assert "All tools require an API key" not in text
    assert "sign in when your app asks" in text
    assert "most comprehensive" not in text
