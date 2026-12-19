"""Synthetic Django + PG16 composition probe; no product routes or clinical data."""
import hashlib
import hmac
import os
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path

import e15_identity_pg16 as lab

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
os.environ.pop("DJANGO_SETTINGS_MODULE", None)
from django.conf import settings

def db(user, password):
    return {"ENGINE":"django.db.backends.postgresql","NAME":lab.DB,
            "HOST":lab.HOST,"PORT":"5432","USER":user,"PASSWORD":password,
            "CONN_MAX_AGE":600,"OPTIONS":{"connect_timeout":5}}

settings.configure(
    SECRET_KEY=secrets.token_hex(32), DEBUG=False, USE_TZ=True,
    INSTALLED_APPS=["django.contrib.auth","django.contrib.contenttypes","core"],
    DATABASES={"default":db(lab.RUNTIME,lab.RUNTIME_PASSWORD),
               "fixture_admin":db(lab.ADMIN,lab.PASSWORD)},
)
import django
django.setup()
from django.contrib.auth.models import User, Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connections, connection, models, transaction, DatabaseError
from core.models import BasePatientProfile
from core.native_auth import (issue_native_token, verify_native_token,
                              decode_native_identity, NativeTokenError)

class Record(models.Model):
    id=models.IntegerField(primary_key=True)
    patient_id=models.BigIntegerField()
    class Meta:
        app_label="core"
        managed=False
        db_table='"fixture_data"."records"'

class Fact(models.Model):
    id=models.IntegerField(primary_key=True)
    anchor_id=models.IntegerField()
    class Meta:
        app_label="core"
        managed=False
        db_table='"fixture_data"."facts"'

class Refused(Exception):
    pass

def sql(text, params=None):
    with connection.cursor() as cur:
        cur.execute(text, params)
        return cur.fetchall() if cur.description else None

def rows(model=Record):
    return list(model.objects.order_by("pk").values_list("pk",flat=True))

def bind(raw):
    sql("SELECT set_config('iamina.fixture_assertion',%s,true)",(raw,))

def issue_assertion(identity):
    if not connection.in_atomic_block or sql("SHOW transaction_isolation")!=[("read committed",)]:
        raise Refused("transaction_not_eligible")
    xid,pid,now=sql("SELECT pg_current_xact_id()::text,pg_backend_pid(),floor(extract(epoch from clock_timestamp()))::bigint")[0]
    sid=hashlib.sha256(identity.session_id.encode("ascii")).hexdigest()
    payload="|".join(map(str,["IAMINA-E15-V1",identity.user_id,identity.version,sid,lab.DB,xid,pid,now+20]))
    return payload+"|"+hmac.new(lab.KEY,payload.encode("ascii"),"sha256").hexdigest()

@contextmanager
def scope(native_bearer):
    if connection.in_atomic_block or not connection.get_autocommit():
        raise Refused("outer_transaction_required")
    with transaction.atomic(durable=True):
        if sql("SHOW transaction_isolation")!=[("read committed",)]:
            raise Refused("wrong_isolation")
        identity=decode_native_identity(native_bearer,require_session=True)
        owner=verify_native_token(native_bearer)
        if owner.pk != identity.user_id:
            raise Refused("identity_mismatch")
        token=issue_assertion(identity)
        bind(token)
        # Confirm the SQL verifier sees precisely the trusted identity.
        if sql("SELECT fixture_private.uid()")!=[(owner.pk,)]:
            raise Refused("sql_authority_refused")
        yield token

def refused(fn, errors=(Refused,NativeTokenError)):
    try:
        fn()
    except errors:
        return True
    return False

def in_scope(token):
    with scope(token):
        return rows()

def setup():
    # Reuse exact previous 25/25 fixture; same process retains ephemeral MAC key.
    lab.main()
    admin=connections["fixture_admin"]
    # Model-derived synthetic schema, not a product migration rehearsal.
    with admin.schema_editor() as editor:
        for model in (ContentType, Permission, Group, User, BasePatientProfile):
            editor.create_model(model)
    for uid in (101,202):
        user=User.objects.using("fixture_admin").create(pk=uid,username=f"fixture-{uid}",is_active=True)
        BasePatientProfile.objects.using("fixture_admin").create(patient=user,auth_token_version=4)
    # Runtime reads real auth models only in this fixture; no product grants proposed.
    with admin.cursor() as cur:
        cur.execute("GRANT SELECT ON public.auth_user,public.core_basepatientprofile TO fixture_runtime")
        cur.execute("GRANT SELECT (id,is_active) ON public.auth_user TO fixture_owner")
        cur.execute("GRANT SELECT (patient_id,auth_token_version) ON public.core_basepatientprofile TO fixture_owner")
        cur.execute("SELECT pg_get_functiondef('fixture_private.uid()'::regprocedure)")
        definition=cur.fetchone()[0]
        old="fixture_private.accounts WHERE uid=u AND version=v AND active"
        new="public.core_basepatientprofile p JOIN public.auth_user a ON a.id=p.patient_id WHERE p.patient_id=u AND p.auth_token_version=v AND a.is_active"
        assert definition.count(old)==1 and definition.count("BEGIN\n        fields:=")==1
        definition=definition.replace(old,new).replace("BEGIN\n        fields:=", "BEGIN\n        IF current_setting('transaction_isolation') <> 'read committed' THEN RETURN NULL; END IF;\n        fields:=")
        cur.execute(definition)
    assert sql("SELECT session_user,current_user")==[(lab.RUNTIME,lab.RUNTIME)]
    print("ACTUAL_NATIVE_AUTH_AND_DJANGO_ORM_FIXTURE_READY",flush=True)

def main():
    setup()
    baseline=lab.count
    check=lab.check
    a=issue_native_token(User.objects.get(pk=101))
    b=issue_native_token(User.objects.get(pk=202))
    check("django_no_scope_no_data",rows()==[] and rows(Fact)==[])
    pid=sql("SELECT pg_backend_pid()")[0][0]
    with scope(a) as old:
        check("native_A_direct_indirect",rows()==[1] and rows(Fact)==[11])
        Record.objects.create(id=7,patient_id=101)
        Fact.objects.create(id=77,anchor_id=7)
        check("django_orm_own_write",rows()==[1,7] and rows(Fact)==[11,77])
        check("nested_binding_refused",refused(lambda:in_scope(b)))
    check("same_connection_after_commit_no_data",sql("SELECT pg_backend_pid()")[0][0]==pid and rows()==[])
    with scope(b):
        check("native_B_direct_indirect",rows()==[2] and rows(Fact)==[22])
    with transaction.atomic():
        bind(old)
        check("django_old_context_replay_refused",rows()==[])
    try:
        with scope(a):
            Record.objects.create(id=8,patient_id=101)
            raise Refused("synthetic rollback")
    except Refused:
        pass
    check("rollback_same_connection_no_context",sql("SELECT pg_backend_pid()")[0][0]==pid and rows()==[])
    with scope(a):
        check("rollback_write_absent",8 not in rows())
        check("A_cannot_modify_B",Record.objects.filter(pk=2).update(patient_id=101)==0)
    try:
        with scope(a):
            Fact.objects.create(id=99,anchor_id=2)
    except DatabaseError as exc:
        check("foreign_ORM_insert_refused",getattr(exc.__cause__,"pgcode",None)=="42501")
    else:
        raise AssertionError("foreign insert allowed")
    tampered=a[:-1]+("a" if a[-1]!="a" else "b")
    check("tampered_native_bearer_refused",refused(lambda:in_scope(tampered)))
    with transaction.atomic():
        sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        identity=decode_native_identity(a,require_session=True)
        check("signer_repeatable_read_refused",refused(lambda:issue_assertion(identity)))
        # Even a valid MAC from the synthetic fixture oracle is refused by SQL.
        xid,pid2,now=sql("SELECT pg_current_xact_id()::text,pg_backend_pid(),floor(extract(epoch from clock_timestamp()))::bigint")[0]
        payload="|".join(map(str,["IAMINA-E15-V1",101,4,lab.SID,lab.DB,xid,pid2,now+20]))
        bind(payload+"|"+hmac.new(lab.KEY,payload.encode("ascii"),"sha256").hexdigest())
        check("sql_repeatable_read_refused_even_signed",rows()==[])
    with scope(a):
        check("A_before_profile_revocation",rows()==[1,7])
        BasePatientProfile.objects.using("fixture_admin").filter(patient_id=101).update(auth_token_version=5)
        check("actual_profile_revocation_next_statement",rows()==[])
    check("old_native_bearer_after_revocation_refused",refused(lambda:in_scope(a)))
    fresh=issue_native_token(User.objects.get(pk=101))
    with scope(fresh):
        check("fresh_native_version_works",rows()==[1,7])
        User.objects.using("fixture_admin").filter(pk=101).update(is_active=False)
        check("actual_user_inactive_next_statement",rows()==[])
    check("inactive_native_token_refused",refused(lambda:in_scope(fresh)))
    check("final_B_only",in_scope(b)==[2])
    check("final_no_context",rows()==[])
    connections.close_all()
    print(f"E15_DJANGO_PG16_PASS {lab.count-baseline}/{lab.count-baseline}; REUSED_PG16={baseline}/{baseline}; NO_HTTP; NO_CLINICAL_ADMISSION; NO_HOSTED_ACCESS",flush=True)

if __name__=="__main__":
    main()
