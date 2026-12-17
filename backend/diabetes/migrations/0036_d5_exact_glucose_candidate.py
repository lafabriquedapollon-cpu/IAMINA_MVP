"""D5-10 candidate: preserve original numeric values and guard versioned evidence.

No data migration. Do not apply outside the isolated qualification before
the explicit runtime/clinical release gates. Reverse refuses loss of evidence.
"""
from django.db import migrations, models
from diabetes.fields.glucose import CanonicalGlucoseField
from diabetes.services.d5_dev_isolation import require_isolated_dev

SQL = r"""
CREATE FUNCTION d5_10_guard_glucose() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    e jsonb;
    token text;
    unit text;
    original numeric;
    canonical numeric;
    exponent_token text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.glucose_quantity_evidence IS NOT NULL THEN
            IF NEW.glucose_quantity_evidence IS DISTINCT FROM OLD.glucose_quantity_evidence
                OR NEW.blood_sugar IS DISTINCT FROM OLD.blood_sugar
                OR NEW.client_uuid IS DISTINCT FROM OLD.client_uuid
                OR NEW.patient_id IS DISTINCT FROM OLD.patient_id
                OR NEW.source IS DISTINCT FROM OLD.source
                OR NEW.logged_at IS DISTINCT FROM OLD.logged_at
                OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'bound glucose is immutable' USING ERRCODE = '23514';
            END IF;
        ELSIF NEW.glucose_quantity_evidence IS NOT NULL THEN
            RAISE EXCEPTION 'legacy glucose cannot acquire evidence' USING ERRCODE = '23514';
        END IF;
    END IF;
    e := NEW.glucose_quantity_evidence;
    IF e IS NULL THEN
        -- Preserve the old numeric(5,2) storage contract for every legacy writer.
        NEW.blood_sugar := round(NEW.blood_sugar, 2);
        RETURN NEW;
    END IF;
    IF jsonb_typeof(e) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'invalid glucose evidence' USING ERRCODE = '23514';
    END IF;
    IF (SELECT count(*) FROM jsonb_object_keys(e)) <> 6
        OR jsonb_typeof(e->'version') IS DISTINCT FROM 'string'
        OR jsonb_typeof(e->'client_uuid') IS DISTINCT FROM 'string'
        OR jsonb_typeof(e->'original_value') IS DISTINCT FROM 'string'
        OR jsonb_typeof(e->'original_unit') IS DISTINCT FROM 'string'
        OR jsonb_typeof(e->'provenance') IS DISTINCT FROM 'string'
        OR jsonb_typeof(e->'conversion_policy') IS DISTINCT FROM 'string'
        OR e->>'version' IS DISTINCT FROM 'v1'
        OR e->>'provenance' IS DISTINCT FROM 'user_entered'
        OR e->>'conversion_policy' IS DISTINCT FROM 'glucose-molar-mass-v1'
        OR NEW.source IS DISTINCT FROM 'manual'
        OR NEW.client_uuid IS NULL
        OR e->>'client_uuid' IS DISTINCT FROM NEW.client_uuid::text
        OR substring(NEW.client_uuid::text from 15 for 1) <> '4'
        OR substring(NEW.client_uuid::text from 20 for 1) NOT IN ('8','9','a','b') THEN
        RAISE EXCEPTION 'invalid glucose evidence' USING ERRCODE = '23514';
    END IF;
    token := e->>'original_value';
    unit := e->>'original_unit';
    IF length(token) NOT BETWEEN 1 AND 32
        OR token !~ '^[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$'
        OR unit NOT IN ('mg/dL','mmol/L') THEN
        RAISE EXCEPTION 'invalid glucose evidence' USING ERRCODE = '23514';
    END IF;
    exponent_token := substring(token from '[eE]([+-]?[0-9]+)$');
    IF exponent_token IS NOT NULL AND abs(exponent_token::numeric) > 400 THEN
        RAISE EXCEPTION 'invalid glucose evidence' USING ERRCODE = '23514';
    END IF;
    original := token::numeric;
    canonical := CASE WHEN unit = 'mmol/L' THEN original * 18.01559 ELSE original END;
    IF original <= 0 OR canonical NOT BETWEEN 30 AND 600
        OR NEW.blood_sugar IS DISTINCT FROM canonical THEN
        RAISE EXCEPTION 'inconsistent glucose evidence' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER d5_10_guard_glucose
BEFORE INSERT OR UPDATE ON diabetes_logentry
FOR EACH ROW EXECUTE FUNCTION d5_10_guard_glucose();
"""

def guard_schema(apps, schema_editor):
    require_isolated_dev(schema_editor.connection)


def install(apps, schema_editor):
    guard_schema(apps, schema_editor)
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(SQL)
    elif schema_editor.connection.vendor == "sqlite":
        # Do not silently admit exact quantities on the lightweight fallback.
        for action in ("INSERT", "UPDATE"):
            schema_editor.execute(
                f"CREATE TRIGGER d5_10_no_exact_{action.lower()} BEFORE {action} ON diabetes_logentry "
                "WHEN NEW.glucose_quantity_evidence IS NOT NULL "
                "BEGIN SELECT RAISE(ABORT, 'exact glucose requires PostgreSQL'); END;"
            )
    else:
        raise RuntimeError("Unsupported glucose storage backend")

def uninstall(apps, schema_editor):
    guard_schema(apps, schema_editor)
    table = apps.get_model("diabetes", "LogEntry")
    if table.objects.using(schema_editor.connection.alias).filter(
        glucose_quantity_evidence__isnull=False
    ).exists():
        raise RuntimeError("Rollback refused: exact glucose evidence exists")
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cur:
            cur.execute("SELECT EXISTS (SELECT 1 FROM diabetes_logentry WHERE blood_sugar <> round(blood_sugar, 2))")
            if cur.fetchone()[0]:
                raise RuntimeError("Rollback refused: exact glucose values exist")
        schema_editor.execute("DROP TRIGGER d5_10_guard_glucose ON diabetes_logentry")
        schema_editor.execute("DROP FUNCTION d5_10_guard_glucose()")
    elif schema_editor.connection.vendor == "sqlite":
        for action in ("insert", "update"):
            schema_editor.execute(f"DROP TRIGGER d5_10_no_exact_{action}")
    else:
        raise RuntimeError("Unsupported glucose storage backend")

class Migration(migrations.Migration):
    dependencies = [("diabetes", "0035_diabetesprofile_optional_type_codes")]
    operations = [
        # Must run before any DDL; do not admit this migration outside CI.
        migrations.RunPython(guard_schema, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="logentry",
            name="blood_sugar",
            field=CanonicalGlucoseField(max_digits=5, decimal_places=2,
                                        help_text="Blood sugar level (mg/dL)"),
        ),
        migrations.AddField(
            model_name="logentry", name="glucose_quantity_evidence",
            field=models.JSONField(null=True, blank=True, editable=False),
        ),
        migrations.RunPython(install, uninstall),
    ]
