"""One current, non-authorizing D1 session proof challenge per owner."""
from django.conf import settings
from django.db import models


class D1SessionChallenge(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name="d1_session_challenge")
    nonce = models.CharField(max_length=64, unique=True)
    public_key = models.BinaryField(max_length=256)
    auth_version = models.PositiveIntegerField()
    expires_at = models.DateTimeField()
    consumed = models.BooleanField(default=False)

    class Meta:
        app_label = "core"
