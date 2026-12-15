"""Sign-in limits count each sign-in, not the shared address of a hosted client.

Claude.ai and other hosted clients send every user's token requests from a few
shared addresses. A per-address limit of 10 a minute would let 11 users signing
in at once lock each other out.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.responses import JSONResponse

import server as srv

SHARED = "160.79.104.10"


@pytest.fixture(autouse=True)
def _clean_buckets():
    srv._oauth_attempts.clear()
    yield
    srv._oauth_attempts.clear()


def test_grant_key_is_per_sign_in_and_hides_the_secret():
    a = srv._oauth_grant_key({"grant_type": "refresh_token", "refresh_token": "rt-a"})
    b = srv._oauth_grant_key({"grant_type": "refresh_token", "refresh_token": "rt-b"})
    code = srv._oauth_grant_key({"grant_type": "authorization_code", "code": "rt-a"})
    assert a and b and code and len({a, b, code}) == 3
    assert "rt-a" not in a
    assert srv._oauth_grant_key({"grant_type": "client_credentials", "client_id": "k1"})


@pytest.mark.parametrize("body", [None, [], "x", {}, {"grant_type": "refresh_token"},
                                  {"grant_type": "password", "username": "u"}])
def test_no_grant_key_without_a_sign_in(body):
    assert srv._oauth_grant_key(body) is None


def test_many_users_behind_one_address_are_not_refused():
    for n in range(200):
        assert srv._oauth_rate_allow(SHARED, f"user-{n}")


def test_one_sign_in_is_still_limited():
    for _ in range(srv._OAUTH_PER_GRANT_MAX):
        assert srv._oauth_rate_allow(SHARED, "same")
    assert not srv._oauth_rate_allow(SHARED, "same")
    assert srv._oauth_rate_allow(SHARED, "other")


def test_the_address_keeps_an_overall_cap():
    for n in range(srv._OAUTH_PER_ADDRESS_MAX):
        assert srv._oauth_rate_allow(SHARED, f"user-{n}")
    assert not srv._oauth_rate_allow(SHARED, "a-new-user")
    assert srv._oauth_rate_allow("203.0.113.5", "a-new-user")


def test_a_refused_request_uses_no_budget():
    for _ in range(srv._OAUTH_PER_GRANT_MAX):
        srv._oauth_rate_allow(SHARED, "same")
    for _ in range(5):
        assert not srv._oauth_rate_allow(SHARED, "same")
    assert len(srv._oauth_attempts[f"ip:{SHARED}"]) == srv._OAUTH_PER_GRANT_MAX


async def test_token_renewals_for_many_users_from_one_address(monkeypatch):
    async def fake_upstream(path, body, extra_headers=None):
        return JSONResponse({"access_token": "t", "token_type": "Bearer"})

    monkeypatch.setattr(srv, "_forward_upstream_json", fake_upstream)
    transport = ASGITransport(app=srv.app, client=(SHARED, 443))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        for n in range(30):
            r = await c.post("/token", data={"grant_type": "refresh_token",
                                             "refresh_token": f"rt-{n}", "client_id": "cid"})
            assert r.status_code == 200, (n, r.text)
        for _ in range(srv._OAUTH_PER_GRANT_MAX):
            await c.post("/token", data={"grant_type": "refresh_token",
                                         "refresh_token": "rt-loop", "client_id": "cid"})
        r = await c.post("/token", data={"grant_type": "refresh_token",
                                         "refresh_token": "rt-loop", "client_id": "cid"})
    assert r.status_code == 429
    assert r.headers["retry-after"] == "60"
    assert r.json()["error"] == "too_many_requests"
