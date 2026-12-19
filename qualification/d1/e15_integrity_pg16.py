"""Exact migrated PG16-only integrity candidate; rollback-only, no admission."""
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE","amina.settings")
import django
django.setup()
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection, transaction, IntegrityError
from django.utils import timezone
from core.models import BasePatientProfile
from diabetes.models import DiabetesProfile, CGMSensorSession, CGMReadingRecord

count=0
names=("e15_profile_base_uniq","e15_cgm_session_owner_uniq","e15_cgm_reading_session_owner_fk")

def sql(q,p=None):
    with connection.cursor() as c:
        c.execute(q,p)
        return c.fetchall() if c.description else None

def check(label,ok):
    global count
    if not ok: raise AssertionError(label)
    count+=1
    print("PASS",label,flush=True)

def barrier():
    return sql("""SELECT count(*) FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relname LIKE 'diabetes\\_%' ESCAPE '\\'
      AND c.relrowsecurity AND c.relforcerowsecurity AND p.polname='e15_quarantine_deny'
      AND NOT p.polpermissive AND p.polcmd='*' AND p.polroles=ARRAY[0::oid]
      AND pg_get_expr(p.polqual,p.polrelid)='false' AND pg_get_expr(p.polwithcheck,p.polrelid)='false'""")==[(18,)]

def constraints():
    return sql("SELECT conname FROM pg_constraint WHERE conname=ANY(%s) ORDER BY conname",(list(names),))

def patch():
    # No destructive cleanup or inferred ownership. Existing inconsistent
    # rows must cause a transactional constraint failure, not be rewritten.
    sql("ALTER TABLE public.diabetes_patientprofile ADD CONSTRAINT e15_profile_base_uniq UNIQUE (base_profile_id)")
    sql("ALTER TABLE public.diabetes_cgmsensorsession ADD CONSTRAINT e15_cgm_session_owner_uniq UNIQUE (id,patient_id)")
    sql("""ALTER TABLE public.diabetes_cgmreadingrecord
      ADD CONSTRAINT e15_cgm_reading_session_owner_fk
      FOREIGN KEY (session_id,patient_id)
      REFERENCES public.diabetes_cgmsensorsession(id,patient_id)
      MATCH SIMPLE DEFERRABLE INITIALLY IMMEDIATE""")

def rejects(fn, code, constraint):
    try:
        with transaction.atomic():
            fn()
            sql("SET CONSTRAINTS ALL IMMEDIATE")
    except IntegrityError as ex:
        cause=ex.__cause__
        return getattr(cause,"pgcode",None)==code and cause.diag.constraint_name==constraint
    return False

def make_read(user,session,key):
    return CGMReadingRecord.objects.create(patient=user,source="linx",session=session,
        recorded_at=timezone.now(),glucose_mg_dl=100,dedupe_key=key)

def main():
    assert settings.IAMINA_D1_HTTP_MODE=="quarantine" and connection.vendor=="postgresql"
    assert connection.settings_dict["HOST"]=="127.0.0.1" and connection.settings_dict["NAME"]=="iamina_e15_catalog"
    db,role,version=sql("SELECT current_database(),session_user,current_setting('server_version_num')::int")[0]
    assert db=="iamina_e15_catalog" and role=="fixture_admin" and 160000<=version<170000
    check("quarantine_before",barrier())
    check("candidate_constraints_absent_before",constraints()==[])
    check("empty_fixture_before",User.objects.count()==0 and DiabetesProfile.objects.count()==0 and CGMReadingRecord.objects.count()==0)
    # The fixture owner is the synthetic setup identity only, NOT a patient
    # runtime role. No deny policy is disabled/altered. All rows roll back.
    with transaction.atomic():
        sql("SET CONSTRAINTS ALL IMMEDIATE")
        a=User.objects.create(username="synthetic-a")
        b=User.objects.create(username="synthetic-b")
        pa=BasePatientProfile.objects.create(patient=a)
        pb=BasePatientProfile.objects.create(patient=b)
        profile=DiabetesProfile.objects.create(base_profile=pa)
        sa=CGMSensorSession.objects.create(patient=a,source="linx",session_key="fixture-a",
             started_at=timezone.now(),expected_interval_minutes=5)
        sb=CGMSensorSession.objects.create(patient=b,source="linx",session_key="fixture-b",
             started_at=timezone.now(),expected_interval_minutes=5)
        # Reproduce each defect and demonstrate safe failure on dirty data.
        with transaction.atomic():
            DiabetesProfile.objects.create(base_profile=pa)
            check("baseline_duplicate_reproduced",DiabetesProfile.objects.filter(base_profile=pa).count()==2)
            check("dirty_duplicate_blocks_patch",rejects(patch,"23505",names[0]))
            check("failed_DDL_does_not_remove_duplicate",DiabetesProfile.objects.filter(base_profile=pa).count()==2 and constraints()==[])
            transaction.set_rollback(True)
        with transaction.atomic():
            bad=make_read(a,sb,"baseline-cross")
            check("baseline_cross_owner_reproduced",bad.session_id==sb.pk and bad.patient_id==a.pk)
            check("dirty_CGM_blocks_patch",rejects(patch,"23503",names[2]))
            check("failed_DDL_does_not_rewrite_association",CGMReadingRecord.objects.get(pk=bad.pk).session_id==sb.pk and constraints()==[])
            transaction.set_rollback(True)
        # Clean fixture: apply candidate transactionally and prove invariants.
        patch()
        check("candidate_constraints_present",len(constraints())==3 and barrier())
        check("duplicate_profile_refused",rejects(lambda:DiabetesProfile.objects.create(base_profile=pa),"23505",names[0]))
        other=DiabetesProfile.objects.create(base_profile=pb)
        check("two_distinct_profiles_allowed",DiabetesProfile.objects.count()==2 and other.pk!=profile.pk)
        reading=make_read(a,sa,"same-owner")
        no_session=make_read(a,None,"no-session")
        check("own_and_null_session_allowed",reading.session_id==sa.pk and no_session.session_id is None)
        check("cross_owner_insert_refused",rejects(lambda:make_read(a,sb,"cross-insert"),"23503",names[2]))
        check("cross_owner_session_update_refused",rejects(lambda:CGMReadingRecord.objects.filter(pk=reading.pk).update(session=sb),"23503",names[2]))
        check("cross_owner_patient_update_refused",rejects(lambda:CGMReadingRecord.objects.filter(pk=reading.pk).update(patient=b),"23503",names[2]))
        check("session_owner_reassignment_refused",rejects(lambda:CGMSensorSession.objects.filter(pk=sa.pk).update(patient=b),"23503",names[2]))
        # Existing ORM SET_NULL behavior must remain unchanged.
        sa.delete()
        reading.refresh_from_db()
        check("existing_session_delete_sets_null",reading.session_id is None and reading.patient_id==a.pk)
        check("quarantine_during_candidate",barrier())
        transaction.set_rollback(True)
    check("rollback_removes_only_candidate_constraints",constraints()==[] and barrier())
    check("rollback_leaves_no_synthetic_rows",User.objects.count()==0 and DiabetesProfile.objects.count()==0 and CGMReadingRecord.objects.count()==0)
    print(f"E15_INTEGRITY_CANDIDATE_PASS {count}/{count}; DDL_ROLLED_BACK; QUARANTINE_UNCHANGED; NO_ADMISSION",flush=True)

if __name__=="__main__":
    main()
