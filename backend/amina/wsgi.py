"""
WSGI config for the amina project.
"""
import os

from django.core.wsgi import get_wsgi_application

# A missing or empty opt-in must never select product settings in the
# dedicated lab. Use independent project and deployment-name signals as well.
physical_lab = (
    "IAMINA_PHYSICAL_E2E" in os.environ
    or os.environ.get("VERCEL_PROJECT_ID") == "prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP"
    or os.environ.get("VERCEL_URL", "").lower().startswith(
        "iamina-d1-6-safari-django-preview-20261113-"
    )
    or os.environ.get("IAMINA_D1_SAFARI_LAB_ONLY") == "synthetic-preview-v1"
    or os.environ.get("DJANGO_SETTINGS_MODULE") == "amina.physical_lab_settings"
)
if physical_lab:
    # Refuse invalid identity/opt-in before Django can initialize any app.
    if not (
        os.environ.get("VERCEL") == "1"
        and os.environ.get("VERCEL_ENV") == "preview"
        and os.environ.get("VERCEL_PROJECT_ID") == "prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP"
        and os.environ.get("IAMINA_PHYSICAL_E2E") == "synthetic-v1"
        and os.environ.get("IAMINA_D1_SAFARI_LAB_ONLY") == "synthetic-preview-v1"
    ):
        raise ValueError("Physical lab configuration refused")
    # The settings module enforces the remaining host/DB/secret constraints.
    os.environ["DJANGO_SETTINGS_MODULE"] = "amina.physical_lab_settings"
elif os.environ.get("VERCEL") == "1":
    os.environ["DJANGO_SETTINGS_MODULE"] = "amina.vercel_settings"
else:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "amina.settings")

application = get_wsgi_application()
