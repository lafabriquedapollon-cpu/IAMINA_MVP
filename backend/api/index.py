import os

# Only the exact protected registration Preview opts into this early guard.
if os.environ.get("IAMINA_D1_REGISTRATION_HTTP_ENABLED") == "1":
    from core.d1_protected_tls_policy import assert_protected_tls_policy
    assert_protected_tls_policy()

from amina.wsgi import application

app = application
