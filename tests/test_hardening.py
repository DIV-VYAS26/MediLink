"""Rate limiting, body-size cap and production configuration guard."""
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.config import Settings, production_problems
from api.security_middleware import FixedWindowLimiter, RateLimitMiddleware, RequestSizeLimitMiddleware


# ── limiter ──────────────────────────────────────────────────────────────────

def test_fixed_window_limiter_blocks_after_limit_and_resets():
    lim = FixedWindowLimiter(limit=3, window_seconds=60)
    t = 1_000_020.0
    assert [lim.hit("k", t)[0] for _ in range(3)] == [True, True, True]
    allowed, retry = lim.hit("k", t)
    assert allowed is False and 1 <= retry <= 60
    assert lim.hit("other", t)[0] is True  # keys are independent
    assert lim.hit("k", t + 61)[0] is True  # next window


def test_peek_does_not_consume():
    lim = FixedWindowLimiter(limit=1, window_seconds=60)
    assert lim.peek_blocked("k", 100.0)[0] is False
    lim.hit("k", 100.0)
    assert lim.peek_blocked("k", 100.0)[0] is True


# ── middleware in a small app ────────────────────────────────────────────────

def _app(per_minute=3, auth_fail=2, max_bytes=1000):
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, per_minute=per_minute, auth_fail_per_minute=auth_fail)
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=max_bytes)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/secret")
    def secret(request: Request):
        from fastapi import HTTPException
        raise HTTPException(status_code=401, detail="no")

    @app.post("/echo")
    async def echo(request: Request):
        return {"n": len(await request.body())}

    return TestClient(app)


def test_requests_are_rate_limited_per_credential():
    c = _app(per_minute=3)
    h1, h2 = {"Authorization": "Bearer one"}, {"Authorization": "Bearer two"}
    assert [c.get("/ping", headers=h1).status_code for _ in range(3)] == [200, 200, 200]
    blocked = c.get("/ping", headers=h1)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
    assert blocked.json()["detail"]["error"] == "rate_limited"
    assert c.get("/ping", headers=h2).status_code == 200  # another credential is unaffected


def test_health_is_exempt_from_rate_limit():
    c = _app(per_minute=1)
    assert all(c.get("/health").status_code == 200 for _ in range(10))


def test_repeated_auth_failures_lock_the_client_out():
    c = _app(per_minute=1000, auth_fail=2)
    assert c.get("/secret").status_code == 401
    assert c.get("/secret").status_code == 401
    locked = c.get("/ping")  # even a harmless route is refused for this address for the window
    assert locked.status_code == 429
    assert "failed authentication" in locked.json()["detail"]["message"]


def test_oversized_declared_body_is_rejected():
    c = _app(max_bytes=100)
    assert c.post("/echo", content=b"x" * 50).json() == {"n": 50}
    r = c.post("/echo", content=b"x" * 500)
    assert r.status_code == 413 and r.json()["detail"]["error"] == "payload_too_large"


def test_oversized_streamed_body_is_rejected():
    c = _app(max_bytes=100)

    def chunks():
        for _ in range(10):
            yield b"y" * 50  # no Content-Length: counted as it streams

    assert c.post("/echo", content=chunks()).status_code == 413


# ── production configuration guard ───────────────────────────────────────────

GOOD = dict(
    APP_ENV="production",
    SECRET_KEY="x" * 40,
    DATABASE_URL="postgresql://svc:Str0ngDbPassw0rd@db.internal:5432/ayush",
    POSTGRES_PASSWORD="Str0ngDbPassw0rd",
    ALLOWED_ORIGINS="https://app.example.in",
)


def test_good_production_config_has_no_problems():
    assert production_problems(Settings(**GOOD)) == []


@pytest.mark.parametrize(
    "override,fragment",
    [
        ({"SECRET_KEY": "default_secret_key_change_in_production"}, "SECRET_KEY"),
        ({"SECRET_KEY": "short"}, "SECRET_KEY"),
        ({"DATABASE_URL": "postgresql://ayush_user:ayush_password@db:5432/x"}, "default development password"),
        ({"ALLOWED_ORIGINS": "*"}, "'*'"),
        ({"ALLOWED_ORIGINS": "http://localhost:3000"}, "localhost"),
        ({"ALLOW_DEMO_DATA": True}, "ALLOW_DEMO_DATA"),
        ({"ALLOW_DEV_TOKEN": True}, "ALLOW_DEV_TOKEN"),
    ],
)
def test_unsafe_production_settings_are_reported(override, fragment):
    problems = production_problems(Settings(**{**GOOD, **override}))
    assert any(fragment in p for p in problems), problems


def test_get_settings_refuses_to_boot_unsafe_production(monkeypatch):
    from api import config

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    config.get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="Unsafe production configuration"):
            config.get_settings()
    finally:
        monkeypatch.setenv("APP_ENV", "test")
        config.get_settings.cache_clear()


def test_docs_are_off_in_production_by_default():
    assert Settings(APP_ENV="production").docs_enabled is False
    assert Settings(APP_ENV="development").docs_enabled is True
    assert Settings(APP_ENV="production", DOCS_ENABLED=True).docs_enabled is True


def test_account_endpoints_are_limited_even_for_successful_requests():
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, per_minute=1000, auth_fail_per_minute=2)

    @app.post("/api/auth/login")
    def login():
        return {"ok": True}

    c = TestClient(app)
    assert c.post("/api/auth/login").status_code == 200
    assert c.post("/api/auth/login").status_code == 200
    assert c.post("/api/auth/login").status_code == 429
