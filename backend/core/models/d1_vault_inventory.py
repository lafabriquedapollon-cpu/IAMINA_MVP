"""Negative-only D1 inventory; no positive provisioning authority."""
from django.conf import settings
from django.db import models


class D1VaultInventory(models.Model):
    class State(models.TextChoices):
        UNKNOWN = "unknown", "Unknown"
        LEGACY = "legacy", "Legacy"
        HELD = "held", "Held"

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="d1_vault_inventory",
    )
    state = models.CharField(max_length=16, choices=State.choices, default=State.UNKNOWN)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "core"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=("unknown", "legacy", "held")),
                name="core_d1_inventory_negative_only",
            ),
        ]
