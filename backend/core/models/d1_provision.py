"""Terminal one-shot provisioning reservation; not a clinical lease."""
from django.conf import settings
from django.db import models
from django.db.models.functions import Length
from django.db.models.lookups import Exact


class D1ProvisionOperation(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name="d1_provision_operation")
    operation_id = models.CharField(max_length=64, unique=True)
    session_digest = models.CharField(max_length=64)
    credential_digest = models.CharField(max_length=64)
    birth_nonce = models.CharField(max_length=64)
    profile_anchor = models.PositiveBigIntegerField()
    origin = models.CharField(max_length=255)
    ticket = models.TextField()
    signature = models.BinaryField(max_length=64)
    expires_at = models.DateTimeField()
    redeemed = models.BooleanField(default=False)

    class Meta:
        app_label = "core"
        constraints = [
            models.CheckConstraint(condition=models.Q(profile_anchor__gt=0),
                                   name="d1_provision_profile_positive"),
            models.CheckConstraint(condition=models.Q(operation_id__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_provision_op_id_valid"),
            models.CheckConstraint(condition=models.Q(session_digest__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_provision_session_valid"),
            models.CheckConstraint(condition=models.Q(credential_digest__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_provision_credential_valid"),
            models.CheckConstraint(condition=models.Q(birth_nonce__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_provision_birth_valid"),
            models.CheckConstraint(condition=Exact(Length("signature"), 64),
                                   name="d1_provision_signature_size"),
        ]
