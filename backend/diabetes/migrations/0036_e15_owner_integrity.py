"""Restore physical ownership invariants; never rewrite conflicting rows.

PostgreSQL is the authoritative runtime. SQLite is a manual-dev fallback:
repair profile uniqueness there, but it is not a CGM integrity qualification.
The ORM already declares the profile OneToOneField; the composite CGM
relationship has no equivalent single Django ForeignKey state operation.
"""
from django.db import migrations

PROFILE = "e15_profile_base_uniq"
SESSION = "e15_cgm_session_owner_uniq"
READING = "e15_cgm_reading_session_owner_fk"

def forwards(apps, schema_editor):
    conn = schema_editor.connection
    if conn.vendor == "postgresql":
        schema_editor.execute("ALTER TABLE public.diabetes_patientprofile ADD CONSTRAINT e15_profile_base_uniq UNIQUE (base_profile_id)")
        schema_editor.execute("ALTER TABLE public.diabetes_cgmsensorsession ADD CONSTRAINT e15_cgm_session_owner_uniq UNIQUE (id,patient_id)")
        schema_editor.execute("""ALTER TABLE public.diabetes_cgmreadingrecord
          ADD CONSTRAINT e15_cgm_reading_session_owner_fk FOREIGN KEY (session_id,patient_id)
          REFERENCES public.diabetes_cgmsensorsession(id,patient_id)
          MATCH SIMPLE DEFERRABLE INITIALLY IMMEDIATE""")
    elif conn.vendor == "sqlite":
        # Preserve local-dev migration support. Existing SQLite rebuilds may
        # already yield a unique index; avoid duplicating that index.
        with conn.cursor() as cursor:
            cs=conn.introspection.get_constraints(cursor,"diabetes_patientprofile")
        if not any(c.get("unique") and c.get("columns")==["base_profile_id"] for c in cs.values()):
            schema_editor.execute("CREATE UNIQUE INDEX e15_profile_base_uniq ON diabetes_patientprofile(base_profile_id)")
    else:
        raise RuntimeError("E1.5 integrity requires PostgreSQL or nonclinical SQLite dev")

def backwards(apps, schema_editor):
    vendor=schema_editor.connection.vendor
    if vendor == "postgresql":
        schema_editor.execute("ALTER TABLE public.diabetes_cgmreadingrecord DROP CONSTRAINT e15_cgm_reading_session_owner_fk")
        schema_editor.execute("ALTER TABLE public.diabetes_cgmsensorsession DROP CONSTRAINT e15_cgm_session_owner_uniq")
        schema_editor.execute("ALTER TABLE public.diabetes_patientprofile DROP CONSTRAINT e15_profile_base_uniq")
    elif vendor == "sqlite":
        schema_editor.execute("DROP INDEX IF EXISTS e15_profile_base_uniq")
    else:
        raise RuntimeError("unsupported integrity migration vendor")

class Migration(migrations.Migration):
    atomic = True
    dependencies = [("diabetes","0035_diabetesprofile_optional_type_codes")]
    operations = [migrations.RunPython(forwards,backwards)]
