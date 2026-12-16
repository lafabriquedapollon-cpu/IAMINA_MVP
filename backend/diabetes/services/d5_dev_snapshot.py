"""Unwired versioned DEV writer. The product router never imports this module."""
from decimal import Decimal
from uuid import UUID
from django.db import connection, transaction
from diabetes.models import LogEntry
from diabetes.contracts.glucose_boundary_candidate import classify_token
from diabetes.contracts.glucose_quantity_candidate import POLICY
from diabetes.api.v1.schemas import LogEntryCreateSchema

KEYS = {"version","client_uuid","original_value","original_unit","provenance","conversion_policy"}
CONTEXT_REQUIRED = {"logged_at","glycemic_context","meal_type","meal_description","meal_items","meal_portions"}
CONTEXT_OPTIONAL = {"is_sick","stressed","exercised","sleep_quality","fatigue_level"}

def decode_snapshot(payload):
    if not isinstance(payload,dict) or set(payload) != {"envelope","context"}:
        raise ValueError("payload")
    e, ctx = payload["envelope"], payload["context"]
    if (not isinstance(e,dict) or set(e) != KEYS or e["version"] != "v1"
        or e["provenance"] != "user_entered" or e["conversion_policy"] != POLICY):
        raise ValueError("envelope")
    if not isinstance(e["client_uuid"],str):
        raise ValueError("uuid")
    uid = UUID(e["client_uuid"])
    if uid.version != 4 or str(uid) != e["client_uuid"]:
        raise ValueError("uuid")
    raw = e["original_value"]
    result = classify_token(raw,e["original_unit"])
    if result is None:
        raise ValueError("quantity")
    # Admitted quantities are bounded away from scientific notation.
    # Require shortest round-trip decimal, rejecting ambiguity rather than
    # promoting non-v1 source precision. Cross-platform codec test required.
    if repr(float(raw)).removesuffix(".0") != raw:
        raise ValueError("noncanonical v1")
    exact, band = result
    if (not isinstance(ctx,dict) or not CONTEXT_REQUIRED <= set(ctx)
        or set(ctx) - CONTEXT_REQUIRED - CONTEXT_OPTIONAL or ctx["logged_at"] is None):
        raise ValueError("context")
    data = LogEntryCreateSchema.model_validate(dict(ctx,blood_sugar=float(exact),client_uuid=uid,source="manual"))
    values = data.model_dump()
    values["blood_sugar"] = exact
    values.pop("client_uuid")
    return uid,e,values,band

def save_dev_snapshot(user,payload):
    # No product or Neon access even if this currently unwired module is
    # accidentally invoked. Admission, cache invalidation, clinical refresh,
    # tombstones and deployed API remain separate required gates.
    import os
    if (os.environ.get("GITHUB_ACTIONS") != "true" or
        os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine" or
        os.environ.get("VERCEL") or connection.vendor != "postgresql" or
        connection.settings_dict["HOST"] != "127.0.0.1" or
        connection.settings_dict["NAME"] != "iamina_d5_12_ci"):
        raise RuntimeError("isolated DEV required")
    uid,e,values,band = decode_snapshot(payload)
    with transaction.atomic():
        row,created = LogEntry.objects.get_or_create(client_uuid=uid,
            defaults=dict(values,patient=user,glucose_quantity_evidence=e))
        row = LogEntry.objects.select_for_update().get(pk=row.pk)
        if (row.patient_id != user.pk or row.glucose_quantity_evidence != e or
            any(getattr(row,key) != value for key,value in values.items())):
            raise ValueError("snapshot conflict")
        return {"client_uuid":str(uid),"canonical_exact":str(row.blood_sugar),"band":band,
                "envelope":e},created
