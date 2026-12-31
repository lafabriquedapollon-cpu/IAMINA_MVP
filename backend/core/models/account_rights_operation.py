"""D1 R3 candidate. Actual protected-development synthetic accounts only; NOT admitted."""
import uuid
from django.db import models
from django.db.models import Q

class AccountRightsOperation(models.Model):
    class Purpose(models.TextChoices):
        WITHDRAW = "WITHDRAW_CONSENT"
        ERASE = "ERASE_ACCOUNT"

    class State(models.TextChoices):
        PENDING = "PENDING"
        INCOMPLETE = "INCOMPLETE"
        REVIEW = "REVIEW_REQUIRED"
        COMPLETED = "COMPLETED"

    class Failure(models.TextChoices):
        MISSING = "MISSING_EVIDENCE"
        AMBIGUOUS = "AMBIGUOUS_EVIDENCE"
        REJECTED = "EVIDENCE_REJECTED"

    operation_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # This UUID originates only from the reviewed actual protected-development fictive owner registry.
    # No real/public owner reference is admitted in this revision.
    owner_reference = models.UUIDField(editable=False)
    scope = models.CharField(max_length=14, default="PROTECTED_DEV", editable=False)
    purpose = models.CharField(max_length=16, choices=Purpose.choices, editable=False)
    request_actor_evidence_ref = models.UUIDField(editable=False, unique=True)
    status = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    revision = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True)
    component_evidence_refs = models.JSONField(default=dict)
    external_outcome = models.CharField(max_length=24, default="")
    failure_category = models.CharField(max_length=20, choices=Failure.choices, default="")
    completion_record_ref = models.PositiveBigIntegerField(null=True, unique=True)
    reconciliation_evidence_ref = models.UUIDField(null=True)
    audit_receipt_id = models.PositiveBigIntegerField(null=True, unique=True)

    class Meta:
        app_label = "core"
        constraints = [
            models.UniqueConstraint(fields=["owner_reference"],
                condition=Q(status__in=["PENDING","INCOMPLETE","REVIEW_REQUIRED"]),
                name="r3_rights_one_active_owner"),
            models.CheckConstraint(condition=Q(scope="PROTECTED_DEV"),
                name="r3_rights_protected_dev_only"),
            models.CheckConstraint(condition=Q(purpose__in=["WITHDRAW_CONSENT","ERASE_ACCOUNT"]),
                name="r3_rights_known_purpose"),
            models.CheckConstraint(condition=Q(status__in=["PENDING","INCOMPLETE","REVIEW_REQUIRED","COMPLETED"]),
                name="r3_rights_known_status"),
            models.CheckConstraint(condition=(
                Q(status="COMPLETED",completed_at__isnull=False,audit_receipt_id__isnull=False,audit_receipt_id__gt=0) |
                (~Q(status="COMPLETED") & Q(completed_at__isnull=True,completion_record_ref__isnull=True))),
                name="r3_rights_final_time"),
            models.CheckConstraint(condition=(
                Q(status="COMPLETED",purpose="ERASE_ACCOUNT",completion_record_ref__isnull=False,completion_record_ref__gt=0) |
                (~Q(status="COMPLETED",purpose="ERASE_ACCOUNT") & Q(completion_record_ref__isnull=True))),
                name="r3_rights_erase_record"),
            models.CheckConstraint(condition=(~Q(status="COMPLETED") | Q(failure_category="")),
                name="r3_rights_final_no_failure"),
            models.CheckConstraint(condition=(~Q(status="COMPLETED",purpose="WITHDRAW_CONSENT") | Q(external_outcome="",component_evidence_refs__has_keys=["owner","profile_cleared","receipts_revoked","media_grants_revoked","local_commit","audit_confirmed"])),
                name="r3_rights_withdraw_receipts"),
            models.CheckConstraint(condition=(~Q(status="COMPLETED",purpose="ERASE_ACCOUNT") | Q(external_outcome__in=["VERIFIED_ERASED","VERIFIED_NOT_APPLICABLE"],component_evidence_refs__has_keys=["owner","durable_request","cleanup_confirmed","external_outcome","local_commit","completion_record","audit_confirmed","session_invalidated","vault_disposition"])),
                name="r3_rights_erase_receipts"),
        ]
