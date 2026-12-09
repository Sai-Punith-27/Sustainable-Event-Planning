"""
Workstream 1 unit and HTTP cookie/CSRF tests for Production Security Configuration.
"""

from types import SimpleNamespace
import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from backend.app.api.dependencies.auth import validate_origin_and_csrf
from backend.app.core.config import settings
from backend.app.core.security_config import (
    ProductionConfigurationError,
    is_dev_login_enabled,
    validate_production_security_configuration,
)
from backend.app.main import app
from backend.app.services.auth_service import AuthService


def _valid_prod_cfg(**overrides):
    base = {
        "ENVIRONMENT": "production",
        "SECRET_KEY": "ProdJwtKey_Alpha_9182736455_UniqueVal!",
        "TOKEN_ENCRYPTION_KEY": "ProdAesKey_Beta_5647382910_Distinct!",
        "BOOTSTRAP_SECRET_KEY": "ProdBootKey_Gamma_1029384756_Separate!",
        "REFRESH_COOKIE_SECURE": True,
        "REFRESH_COOKIE_SAMESITE": "strict",
        "ALLOWED_ORIGINS": ["https://events.college.edu"],
        "DEBUG": False,
        "DATABASE_URL": "postgresql://sustainable_events_runtime:StrongRuntimePass99!@db.internal:5432/sustainable_events_prod",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_production_accepts_strong_distinct_config():
    for env_name in ("production", "staging"):
        cfg = _valid_prod_cfg(ENVIRONMENT=env_name)
        validate_production_security_configuration(cfg, environment=env_name)


def test_development_and_test_allow_local_defaults():
    for env_name in ("development", "test", "local"):
        validate_production_security_configuration(settings, environment=env_name)


def test_wildcard_cors_rejected_even_in_development_when_credentials_enabled():
    cfg = _valid_prod_cfg(ENVIRONMENT="development", ALLOWED_ORIGINS=["*"])
    with pytest.raises(ProductionConfigurationError) as exc_info:
        validate_production_security_configuration(cfg, environment="development")
    assert "must not contain wildcard '*'" in str(exc_info.value)


@pytest.mark.parametrize(
    "field_name,bad_val,expected_fragment",
    [
        ("SECRET_KEY", "change_this_to_a_secure_random_key_in_production", "SECRET_KEY is invalid"),
        ("SECRET_KEY", "short_secret", "shorter than minimum 32"),
        ("SECRET_KEY", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "insufficient character entropy"),
        ("TOKEN_ENCRYPTION_KEY", "0123456789abcdef0123456789abcdef", "TOKEN_ENCRYPTION_KEY is invalid"),
        ("TOKEN_ENCRYPTION_KEY", "tiny_enc_key", "TOKEN_ENCRYPTION_KEY is invalid"),
        ("BOOTSTRAP_SECRET_KEY", "change_this_to_a_secure_bootstrap_key_in_production", "BOOTSTRAP_SECRET_KEY is invalid"),
        ("BOOTSTRAP_SECRET_KEY", "placeholder_bootstrap_key_over_32_chars", "BOOTSTRAP_SECRET_KEY is invalid"),
        ("REFRESH_COOKIE_SECURE", False, "REFRESH_COOKIE_SECURE must be True"),
        ("REFRESH_COOKIE_SAMESITE", "none", "REFRESH_COOKIE_SAMESITE must be 'strict' or 'lax'"),
        ("ALLOWED_ORIGINS", ["*"], "must not contain wildcard '*'"),
        ("ALLOWED_ORIGINS", [], "ALLOWED_ORIGINS must explicitly list"),
        ("DEBUG", True, "DEBUG must be False"),
        ("DATABASE_URL", "postgresql://sustainable_events_runtime:change_this_runtime_password@localhost:5432/prod", "DATABASE_URL uses an empty or placeholder password"),
    ],
)
def test_production_and_staging_reject_insecure_config_without_leaking_secrets(
    field_name, bad_val, expected_fragment
):
    for env_name in ("production", "staging"):
        cfg = _valid_prod_cfg(ENVIRONMENT=env_name, **{field_name: bad_val})
        with pytest.raises(ProductionConfigurationError) as exc_info:
            validate_production_security_configuration(cfg, environment=env_name)
        msg = str(exc_info.value)
        assert expected_fragment in msg
        if isinstance(bad_val, str) and len(bad_val) >= 8:
            assert bad_val not in msg


def test_production_rejects_reused_secrets():
    shared = "SharedHighEntropySecret_9876543210_Value!"
    cfg_reused_enc = _valid_prod_cfg(SECRET_KEY=shared, TOKEN_ENCRYPTION_KEY=shared)
    with pytest.raises(ProductionConfigurationError) as exc1:
        validate_production_security_configuration(cfg_reused_enc)
    assert "must not reuse the same secret value" in str(exc1.value)
    assert shared not in str(exc1.value)

    cfg_reused_boot = _valid_prod_cfg(SECRET_KEY=shared, BOOTSTRAP_SECRET_KEY=shared)
    with pytest.raises(ProductionConfigurationError) as exc2:
        validate_production_security_configuration(cfg_reused_boot)
    assert "must not reuse the same secret value" in str(exc2.value)

    cfg_reused_db = _valid_prod_cfg(
        SECRET_KEY=shared,
        DATABASE_URL=f"postgresql://sustainable_events_runtime:{shared}@localhost:5432/prod",
    )
    with pytest.raises(ProductionConfigurationError) as exc3:
        validate_production_security_configuration(cfg_reused_db)
    assert "DATABASE_URL password must not reuse" in str(exc3.value)
    assert shared not in str(exc3.value)


def test_refresh_cookie_attributes_consistent_between_set_and_delete(monkeypatch):
    monkeypatch.setattr(settings, "REFRESH_COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "REFRESH_COOKIE_SAMESITE", "strict")
    monkeypatch.setattr(settings, "REFRESH_COOKIE_NAME", "ecoplan_refresh")
    monkeypatch.setattr(settings, "REFRESH_COOKIE_PATH", "/api/v1/auth")

    resp_set = Response()
    AuthService.set_refresh_cookie(resp_set, "dummy-refresh-secret")
    set_header = resp_set.headers.get("set-cookie", "").lower()
    assert "httponly" in set_header
    assert "samesite=strict" in set_header
    assert "secure" in set_header
    assert "path=/api/v1/auth" in set_header

    resp_del = Response()
    AuthService.delete_refresh_cookie(resp_del)
    del_header = resp_del.headers.get("set-cookie", "").lower()
    assert "httponly" in del_header
    assert "samesite=strict" in del_header
    assert "secure" in del_header
    assert "path=/api/v1/auth" in del_header
    assert "max-age=0" in del_header


def test_production_csrf_requires_valid_origin_for_cookie_requests_without_blocking_bearer(monkeypatch):
    from fastapi import HTTPException
    from starlette.requests import Request

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", ["https://events.college.edu"])
    monkeypatch.setattr(settings, "REFRESH_COOKIE_NAME", "ecoplan_refresh")

    def _make_req(path: str, headers=None, cookies=None) -> Request:
        hdr_list = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        if cookies:
            cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
            hdr_list.append((b"cookie", cookie_str.encode()))
        scope = {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": hdr_list,
        }
        return Request(scope)

    # 1. Cookie-authenticated request missing Origin/Referer is blocked in production (403)
    req_missing = _make_req("/api/v1/auth/refresh", cookies={"ecoplan_refresh": "tok"})
    with pytest.raises(HTTPException) as exc_miss:
        validate_origin_and_csrf(req_missing)
    assert exc_miss.value.status_code == 403

    # 2. Cookie-authenticated request with disallowed Origin is blocked (403)
    req_evil = _make_req(
        "/api/v1/auth/logout",
        headers={"Origin": "https://evil.example.com"},
        cookies={"ecoplan_refresh": "tok"},
    )
    with pytest.raises(HTTPException) as exc_evil:
        validate_origin_and_csrf(req_evil)
    assert exc_evil.value.status_code == 403

    # 3. Cookie-authenticated request with allowed Origin or Referer succeeds
    req_ok_origin = _make_req(
        "/api/v1/auth/refresh",
        headers={"Origin": "https://events.college.edu"},
        cookies={"ecoplan_refresh": "tok"},
    )
    validate_origin_and_csrf(req_ok_origin)

    req_ok_referer = _make_req(
        "/api/v1/auth/logout",
        headers={"Referer": "https://events.college.edu/dashboard"},
        cookies={"ecoplan_refresh": "tok"},
    )
    validate_origin_and_csrf(req_ok_referer)

    # 4. Programmatic Bearer / x-refresh-token API client without cookies is NOT blocked
    req_bearer = _make_req(
        "/api/v1/auth/logout",
        headers={"Authorization": "Bearer some.jwt.token", "x-refresh-token": "rtok"},
    )
    validate_origin_and_csrf(req_bearer)


def test_app_startup_fails_fast_in_production_with_default_secrets(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(ProductionConfigurationError):
        with TestClient(app):
            pass


def test_production_and_staging_reject_enable_dev_login_on_startup():
    for env_name in ("staging", "production"):
        cfg = _valid_prod_cfg(ENVIRONMENT=env_name, ENABLE_DEV_LOGIN=True)
        with pytest.raises(ProductionConfigurationError) as exc_info:
            validate_production_security_configuration(cfg, environment=env_name)
        assert "ENABLE_DEV_LOGIN must be False" in str(exc_info.value)


def test_is_dev_login_enabled_strictly_limited_to_development():
    assert is_dev_login_enabled(_valid_prod_cfg(ENVIRONMENT="development", ENABLE_DEV_LOGIN=None)) is True
    assert is_dev_login_enabled(_valid_prod_cfg(ENVIRONMENT="development", ENABLE_DEV_LOGIN=True)) is True
    assert is_dev_login_enabled(_valid_prod_cfg(ENVIRONMENT="development", ENABLE_DEV_LOGIN=False)) is False
    for non_dev in ("staging", "production", "test", "local", ""):
        assert is_dev_login_enabled(_valid_prod_cfg(ENVIRONMENT=non_dev, ENABLE_DEV_LOGIN=None)) is False
        assert is_dev_login_enabled(_valid_prod_cfg(ENVIRONMENT=non_dev, ENABLE_DEV_LOGIN=True)) is False
