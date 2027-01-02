"""Product-native initial consumption record, never a vault access token."""
from django.conf import settings
from django.db import models


class D1ProductInitialConsumption(models.Model):
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="d1_product_initial_consumption",
    )
    operation_id = models.CharField(max_length=64, unique=True)
    ceremony_id = models.CharField(max_length=64, unique=True)
    session_digest = models.CharField(max_length=64)
    credential_digest = models.CharField(max_length=64)
    birth_nonce = models.CharField(max_length=64)
    profile_anchor = models.PositiveBigIntegerField()
    origin = models.CharField(max_length=255)
    consumed_at = models.DateTimeField()

    class Meta:
        app_label = "core"
        constraints = [
            models.CheckConstraint(condition=models.Q(profile_anchor__gt=0),
                                   name="d1_product_initial_profile_positive"),
            *[
                models.CheckConstraint(
                    condition=models.Q(**{field + "__regex": r"^[0-9a-f]{64}$"}),
                    name="d1_product_initial_" + field + "_valid",
                )
                for field in ("operation_id", "ceremony_id", "session_digest",
                              "credential_digest", "birth_nonce")
            ],
        ]
