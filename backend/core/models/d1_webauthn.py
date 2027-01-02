"""Owner-bound WebAuthn credentials and transient ceremonies, not vault grants."""
from django.conf import settings
from django.db import models
from django.db.models.functions import Length
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual, Exact


def _bounded(field, lo, hi):
    return GreaterThanOrEqual(Length(field), lo) & LessThanOrEqual(Length(field), hi)


class D1WebAuthnCredential(models.Model):
    # The profile anchor is deliberately not a cascading FK: deletion/recreation
    # of a profile holds the credential instead of allowing silent enrollment.
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name="d1_webauthn_credential")
    profile_anchor = models.PositiveBigIntegerField()
    origin = models.CharField(max_length=255)
    credential_id = models.BinaryField(max_length=1024, unique=True)
    public_key = models.BinaryField(max_length=256)
    user_handle = models.BinaryField(max_length=32, unique=True)
    sign_count = models.PositiveBigIntegerField()
    held = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "core"
        constraints = [
            models.CheckConstraint(condition=models.Q(profile_anchor__gt=0),
                                   name="d1_wa_credential_profile_positive"),
            models.CheckConstraint(condition=models.Q(sign_count__lte=0xffffffff),
                                   name="d1_wa_credential_count_uint32"),
            models.CheckConstraint(condition=_bounded("credential_id", 1, 1024),
                                   name="d1_wa_credential_id_size"),
            models.CheckConstraint(condition=_bounded("public_key", 1, 256),
                                   name="d1_wa_credential_key_size"),
            models.CheckConstraint(condition=Exact(Length("user_handle"), 32),
                                   name="d1_wa_credential_handle_size"),
        ]


class D1WebAuthnCeremony(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name="d1_webauthn_ceremony")
    profile_anchor = models.PositiveBigIntegerField()
    ceremony_id = models.CharField(max_length=64, unique=True)
    session_digest = models.CharField(max_length=64)
    origin = models.CharField(max_length=255)
    purpose = models.CharField(max_length=8)
    create_challenge = models.BinaryField(max_length=32, null=True)
    proof_challenge = models.BinaryField(max_length=32)
    user_handle = models.BinaryField(max_length=32)
    expires_at = models.DateTimeField()

    class Meta:
        app_label = "core"
        constraints = [
            models.CheckConstraint(condition=models.Q(profile_anchor__gt=0),
                                   name="d1_wa_ceremony_profile_positive"),
            models.CheckConstraint(condition=models.Q(ceremony_id__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_wa_ceremony_id_valid"),
            models.CheckConstraint(condition=models.Q(session_digest__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_wa_ceremony_digest_valid"),
            models.CheckConstraint(
                condition=(models.Q(purpose="enroll", create_challenge__isnull=False)
                           & Exact(Length("create_challenge"), 32))
                | models.Q(purpose__in=("assert", "reserve", "redeem", "initial", "open"), create_challenge__isnull=True),
                name="d1_wa_ceremony_purpose_valid"),
            models.CheckConstraint(condition=Exact(Length("proof_challenge"), 32),
                                   name="d1_wa_ceremony_proof_size"),
            models.CheckConstraint(condition=Exact(Length("user_handle"), 32),
                                   name="d1_wa_ceremony_handle_size"),
        ]
