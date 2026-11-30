"""Preparatory D1 HTTP boundary. No patient data or live infrastructure."""
import pytest
from django.conf import settings
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings
from django.urls import resolve

from core.middleware.d1_http_quarantine import D1HttpQuarantineMiddleware


BLOCKED = (
    ("GET", "/api/v1/logs"),
    ("POST", "/api/v1/logs"),
    ("POST", "/api/v1/logs/batch"),
    ("PATCH", "/api/v1/logs/1"),
    ("DELETE", "/api/v1/logs/1"),
    ("GET", "/api/v1/profile"),
    ("PATCH", "/api/v1/profile"),
    ("POST", "/api/v1/import/librelink"),
    ("PUT", "/api/v1/cgm/connection"),
    ("POST", "/api/v1/cgm/sync"),
    ("GET", "/api/v1/cgm/readings"),
    ("POST", "/api/v1/ai/chat"),
    ("GET", "/api/v1/ai/chat/stream"),
    ("POST", "/api/v1/ai/voice"),
    ("POST", "/api/v1/account/consent"),
    ("DELETE", "/api/v1/account"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("GET", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/firebase"),
    ("POST", "/api/v1/auth/password/reset/confirm"),
    ("GET", "/api/v1/app-compatibility"),
    ("GET", "/api/docs"),
    ("GET", "/admin/"),
    ("POST", "/future/unknown"),
    ("OPTIONS", "/api/v1/logs"),
    ("HEAD", "/api/v1/health"),
    ("POST", "/api/v1/health"),
    ("GET", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/logout/"),
    ("GET", "/api/v1/health/"),
    ("GET", "/api/v1/health/extra"),
    ("GET", "/api/v1/HEALTH"),
)


def assert_refusal(response):
    assert response.status_code == 503
    assert response["Cache-Control"] == "no-store"
    assert response["X-Content-Type-Options"] == "nosniff"
    # HEAD is bodyless in Django's HTTP test client.
    if response.content:
        assert response.json() == {
            "error": {"code": "D1_HTTP_QUARANTINE", "retryable": False}
        }


def test_middleware_first_in_product_chain():
    assert settings.MIDDLEWARE[0] == (
        "core.middleware.d1_http_quarantine.D1HttpQuarantineMiddleware"
    )


@pytest.mark.parametrize("method,path", BLOCKED)
@override_settings(IAMINA_D1_HTTP_MODE="quarantine")
def test_full_django_stack_denies_without_database_access(method, path):
    # No django_db mark: even an accidental database access fails this test.
    response = Client().generic(
        method, path, data=b"{}", content_type="application/json",
        HTTP_AUTHORIZATION="Bearer untrusted",
        HTTP_X_IAMINA_D1_HTTP_MODE="legacy",
        HTTP_X_HTTP_METHOD_OVERRIDE="GET",
        HTTP_X_ORIGINAL_URL="/api/v1/health",
        HTTP_ORIGIN="https://example.invalid",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    assert_refusal(response)


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/v1/health"),
    ("POST", "/api/v1/auth/logout"),
])
@override_settings(IAMINA_D1_HTTP_MODE="quarantine")
def test_only_exact_safe_routes_pass_to_existing_handler(method, path):
    assert resolve(path).func is not None
    request = RequestFactory().generic(method, path)
    seen = []
    downstream = HttpResponse(status=204)
    middleware = D1HttpQuarantineMiddleware(
        lambda req: (seen.append(req), downstream)[1]
    )
    assert middleware(request) is downstream
    assert seen == [request]


@pytest.mark.parametrize("mode", [None, "", "LEGACY", "quarantin", True, 1])
def test_invalid_configuration_denies_even_health(mode):
    with override_settings(IAMINA_D1_HTTP_MODE=mode):
        request = RequestFactory().get("/api/v1/health")
        def unexpected(_request):
            pytest.fail("invalid configuration reached downstream")
        response = D1HttpQuarantineMiddleware(unexpected)(request)
        assert response.status_code == 503
        assert response["Cache-Control"] == "no-store"


@override_settings(IAMINA_D1_HTTP_MODE="quarantine")
def test_script_prefix_mismatch_refused():
    request = RequestFactory().get("/api/v1/health")
    request.path = "/other/api/v1/health"
    def unexpected(_request):
        pytest.fail("path mismatch reached downstream")
    assert D1HttpQuarantineMiddleware(unexpected)(request).status_code == 503


@override_settings(IAMINA_D1_HTTP_MODE="legacy")
def test_explicit_legacy_mode_preserves_original_handler():
    request = RequestFactory().post("/api/v1/logs")
    downstream = HttpResponse(status=418)
    assert D1HttpQuarantineMiddleware(lambda req: downstream)(request) is downstream
