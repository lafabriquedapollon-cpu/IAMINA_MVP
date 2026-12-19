"""Exercise the actual candidate migration on the isolated quarantined schema."""
import importlib
import sys
from django.db import connection,transaction
import e15_integrity_pg16 as lab

migration=importlib.import_module("diabetes.migrations.0036_e15_owner_integrity")

def guard():
    assert lab.settings.IAMINA_D1_HTTP_MODE=="quarantine"
    assert connection.vendor=="postgresql" and connection.settings_dict["HOST"]=="127.0.0.1"
    assert connection.settings_dict["NAME"]=="iamina_e15_catalog"
    assert lab.sql("SELECT current_database(),session_user")[0]==("iamina_e15_catalog","fixture_admin")
    assert lab.barrier()

def candidate_patch():
    with connection.schema_editor() as editor:
        migration.forwards(None,editor)

def baseline():
    guard()
    # Exact existing probe exercises the migration's actual forward function
    # (including dirty rows and transaction rollback) instead of duplicated SQL.
    lab.patch=candidate_patch
    lab.main()

def applied(label):
    guard()
    lab.check(label+"_constraints_present",len(lab.constraints())==3)
    lab.check(label+"_no_rows",lab.User.objects.count()==0 and lab.DiabetesProfile.objects.count()==0 and lab.CGMReadingRecord.objects.count()==0)
    now=lab.timezone.now()
    with transaction.atomic():
        lab.sql("SET CONSTRAINTS ALL IMMEDIATE")
        a=lab.User.objects.create(username="migration-a")
        b=lab.User.objects.create(username="migration-b")
        pa=lab.BasePatientProfile.objects.create(patient=a)
        lab.DiabetesProfile.objects.create(base_profile=pa)
        sa=lab.CGMSensorSession.objects.create(patient=a,source="linx",session_key="a",started_at=now,expected_interval_minutes=5)
        sb=lab.CGMSensorSession.objects.create(patient=b,source="linx",session_key="b",started_at=now,expected_interval_minutes=5)
        lab.check(label+"_profile_duplicate_refused",lab.rejects(lambda:lab.DiabetesProfile.objects.create(base_profile=pa),"23505",lab.names[0]))
        lab.check(label+"_cross_owner_refused",lab.rejects(lambda:lab.make_read(a,sb,"bad"),"23503",lab.names[2]))
        reading=lab.make_read(a,sa,"good")
        lab.check(label+"_own_and_null_preserved",reading.pk is not None and lab.make_read(a,None,"null").session_id is None)
        transaction.set_rollback(True)
    lab.check(label+"_quarantine_and_no_rows",lab.barrier() and lab.User.objects.count()==0 and lab.CGMReadingRecord.objects.count()==0)
    print(f"E15_MIGRATION_{label.upper()}_PASS {lab.count}/{lab.count}",flush=True)

if __name__=="__main__":
    if len(sys.argv)!=2: raise SystemExit("baseline | forward | reapply | reverse")
    mode=sys.argv[1]
    if mode=="baseline": baseline()
    elif mode in ("forward","reapply"): applied(mode)
    elif mode=="reverse":
        guard()
        lab.check("reverse_constraints_absent",lab.constraints()==[])
        lab.check("reverse_quarantine_preserved",lab.barrier())
        print("E15_MIGRATION_REVERSE_PASS 2/2",flush=True)
    else: raise SystemExit("invalid mode")
