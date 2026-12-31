"""Source-only product admission draft 0034. Do not execute until bounded owner decision/review."""
import uuid
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q

# This exact source cannot execute. A later independently reviewed revision must
# bind only the owner-approved protected Review synthetic DB/role/catalogue.
# No grants or role creation in this schema migration.
BOUND_REVISION_APPROVED=False
def require_product_admission(apps, schema_editor):
    raise RuntimeError("D1_RIGHTS_0034_PRODUCT_ADMISSION_NOT_APPROVED")

class Migration(migrations.Migration):
    atomic=True
    dependencies=[("core","0033_d1_registrar_rate_acl")]
    operations=[
        migrations.RunPython(require_product_admission,require_product_admission),
        migrations.CreateModel(
            name="AccountRightsOperation",
            fields=[
                ("operation_id",models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,serialize=False)),
                ("owner_reference",models.UUIDField(editable=False)),
                ("scope",models.CharField(max_length=14,default="PROTECTED_DEV",editable=False)),
                ("purpose",models.CharField(max_length=16,choices=[("WITHDRAW_CONSENT","Withdraw"),("ERASE_ACCOUNT","Erase")],editable=False)),
                ("request_actor_evidence_ref",models.UUIDField(editable=False,unique=True)),
                ("status",models.CharField(max_length=16,choices=[("PENDING","Pending"),("INCOMPLETE","Incomplete"),("REVIEW_REQUIRED","Review"),("COMPLETED","Completed")],default="PENDING")),
                ("revision",models.PositiveIntegerField(default=0)),
                ("created_at",models.DateTimeField(auto_now_add=True)),
                ("updated_at",models.DateTimeField(auto_now=True)),
                ("completed_at",models.DateTimeField(null=True)),
                ("component_evidence_refs",models.JSONField(default=dict)),
                ("external_outcome",models.CharField(max_length=24,default="")),
                ("failure_category",models.CharField(max_length=20,choices=[("MISSING_EVIDENCE","Missing"),("AMBIGUOUS_EVIDENCE","Ambiguous"),("EVIDENCE_REJECTED","Rejected")],default="")),
                ("completion_record_ref",models.PositiveBigIntegerField(null=True,unique=True)),
                ("reconciliation_evidence_ref",models.UUIDField(null=True)),
                ("audit_receipt_id",models.PositiveBigIntegerField(null=True,unique=True)),
            ],
            options={"constraints":[
                models.UniqueConstraint(fields=["owner_reference"],condition=Q(status__in=["PENDING","INCOMPLETE","REVIEW_REQUIRED"]),name="r3_rights_one_active_owner"),
                models.CheckConstraint(condition=Q(scope="PROTECTED_DEV"),name="r3_rights_protected_dev_only"),
                models.CheckConstraint(condition=Q(purpose__in=["WITHDRAW_CONSENT","ERASE_ACCOUNT"]),name="r3_rights_known_purpose"),
                models.CheckConstraint(condition=Q(status__in=["PENDING","INCOMPLETE","REVIEW_REQUIRED","COMPLETED"]),name="r3_rights_known_status"),
                models.CheckConstraint(condition=(Q(status="COMPLETED",completed_at__isnull=False,audit_receipt_id__isnull=False,audit_receipt_id__gt=0)|(~Q(status="COMPLETED")&Q(completed_at__isnull=True,completion_record_ref__isnull=True))),name="r3_rights_final_time"),
                models.CheckConstraint(condition=(Q(status="COMPLETED",purpose="ERASE_ACCOUNT",completion_record_ref__isnull=False,completion_record_ref__gt=0)|(~Q(status="COMPLETED",purpose="ERASE_ACCOUNT")&Q(completion_record_ref__isnull=True))),name="r3_rights_erase_record"),
                models.CheckConstraint(condition=(~Q(status="COMPLETED")|Q(failure_category="")),name="r3_rights_final_no_failure"),
                models.CheckConstraint(condition=(~Q(status="COMPLETED",purpose="WITHDRAW_CONSENT")|Q(external_outcome="",component_evidence_refs__has_keys=["owner","profile_cleared","receipts_revoked","media_grants_revoked","local_commit","audit_confirmed"])),name="r3_rights_withdraw_receipts"),
                models.CheckConstraint(condition=(~Q(status="COMPLETED",purpose="ERASE_ACCOUNT")|Q(external_outcome__in=["VERIFIED_ERASED","VERIFIED_NOT_APPLICABLE"],component_evidence_refs__has_keys=["owner","durable_request","cleanup_confirmed","external_outcome","local_commit","completion_record","audit_confirmed","session_invalidated","vault_disposition"])),name="r3_rights_erase_receipts"),
            ]}
        ),
        # Reverse starts with same closed admission gate.
        migrations.RunPython(require_product_admission,require_product_admission),
    ]
