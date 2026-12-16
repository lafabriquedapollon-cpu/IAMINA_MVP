"""Synthetic users for the ephemeral CI database only. No production access."""
import json
import os
from pathlib import Path
from datetime import date
from django.db import connection
from django.utils import timezone
from core.consent_notice import expected_notice_claim
from django.contrib.auth.models import User
from core.models import BasePatientProfile
from diabetes.models import DiabetesProfile, LabReport, LogEntry
from core.native_auth import issue_native_token

assert connection.vendor == "postgresql"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d11_ci"
assert not User.objects.exists(), "Expected fresh ephemeral DB"
tokens = {}
for engine in ("chromium", "webkit"):
    for lang in ("fr", "ar"):
        for w,h in ((390,844),(768,1024),(1280,900)):
            name=f"{engine}-{lang}-{w}x{h}"
            user=User.objects.create_user(username=f"d11-{name}",email=f"{name}@example.invalid")
            base=BasePatientProfile.objects.create(patient=user,date_of_birth=date(1980,1,1))
            claim=expected_notice_claim(lang)
            base.ai_consent_given_at=timezone.now()
            base.ai_consent_notice_version=claim.version
            base.ai_consent_notice_hash=claim.notice_hash
            base.ai_consent_notice_locale=claim.locale
            base.save()
            DiabetesProfile.objects.create(base_profile=base,diabetes_type="type2",treatment_type="oral_meds")
            tokens[name]=issue_native_token(user)
path=Path(os.environ["D11_TOKEN_FILE"])
path.write_text(json.dumps(tokens))
path.chmod(0o600)
print("D11 synthetic identities ready:",len(tokens))
