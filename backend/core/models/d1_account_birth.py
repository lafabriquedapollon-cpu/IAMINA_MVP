"""Positive native account birth evidence; not vault freshness or authority."""
from django.conf import settings
from django.db import models


class D1AccountBirth(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name="d1_account_birth")
    # Intentionally not a foreign key: profile deletion permanently holds the receipt.
    profile_anchor = models.PositiveBigIntegerField(null=True)
    origin = models.CharField(max_length=255)
    birth_nonce = models.CharField(max_length=64, unique=True)
    birth_xid = models.CharField(max_length=20)
    born_at = models.DateTimeField()
    held = models.BooleanField(default=False)
    provision_started = models.BooleanField(default=False, db_default=False)

    class Meta:
        app_label = "core"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(profile_anchor__isnull=True) | models.Q(profile_anchor__gt=0),
                name="d1_birth_profile_anchor_positive"),
            models.CheckConstraint(condition=models.Q(birth_nonce__regex=r"^[0-9a-f]{64}$"),
                                   name="d1_birth_nonce_valid"),
            models.CheckConstraint(condition=models.Q(birth_xid__regex=r"^[0-9]{1,20}$"),
                                   name="d1_birth_xid_valid"),
        ]
