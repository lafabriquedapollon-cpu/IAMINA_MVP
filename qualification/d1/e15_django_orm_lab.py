"""Real migrated Django ORM integration on a disposable PG16 fixture."""
from copy import deepcopy

import e15_positive_read_pg16 as previous
from django.apps import apps
from django.db import connections, transaction, DatabaseError
from django.test import Client
from django.conf import settings
from django.contrib.auth.models import User
from core.models import BasePatientProfile
from core.native_auth import issue_native_token, NativeTokenError
from core.e15_lab_read_scope import ALIAS, lab_read_scope, ScopeRefused

lab = previous.lab
check = lab.check
q = lab.query


def main():
    admin = lab.connect(lab.ADMIN, lab.PASSWORD)
    admin.autocommit = True
    ua, ub, A, B = previous.setup(admin)
    # Payload grants remain explicitly limited to three representative reads.
    q(admin, "GRANT SELECT(blood_sugar) ON public.diabetes_logentry TO fixture_runtime")
    q(admin, "GRANT SELECT(glucose_mg_dl) ON public.diabetes_cgmreadingrecord TO fixture_runtime")
    q(admin, "GRANT SELECT(key) ON public.diabetes_aftervisitfactrecord TO fixture_runtime")
    cfg = deepcopy(connections["default"].settings_dict)
    cfg.update(USER=lab.RUNTIME, PASSWORD=lab.RUNTIME_PASSWORD, CONN_MAX_AGE=600)
    connections.databases[ALIAS] = cfg
    conn = connections[ALIAS]
    models = {m._meta.db_table:m for m in apps.get_app_config("diabetes").get_models()
              if m._meta.db_table in A}
    assert set(models) == set(A)
    ta, tb = issue_native_token(ua), issue_native_token(ub)

    def scan(expected, label):
        for table, model in sorted(models.items()):
            got = list(model.objects.using(ALIAS).order_by("pk").values_list("pk",flat=True))
            check(label+" "+table, got == ([] if expected is None else [expected[table]]))

    def scope(bearer):
        return lab_read_scope(bearer, signer_key=lab.KEY)

    def reject(fn, kind=(ScopeRefused,NativeTokenError)):
        try:
            fn()
        except kind:
            return True
        return False

    def enter(bearer):
        with scope(bearer):
            pass

    def pid():
        with conn.cursor() as cur:
            cur.execute("SELECT pg_backend_pid()")
            return cur.fetchone()[0]

    scan(None,"no_context")
    original_pid=pid()
    with scope(ta) as alias:
        check("alias_restricted", alias==ALIAS)
        scan(A,"A")
        check("journal_payload", list(models["diabetes_logentry"].objects.using(alias).order_by().values_list("blood_sugar",flat=True))==[100])
        check("cgm_payload", list(models["diabetes_cgmreadingrecord"].objects.using(alias).order_by().values_list("glucose_mg_dl",flat=True))==[100])
        check("indirect_payload", list(models["diabetes_aftervisitfactrecord"].objects.using(alias).order_by().values_list("key",flat=True))==["fixture"])
        check("nested_refused",reject(lambda:enter(tb)))
    check("same_connection",pid()==original_pid)
    scan(None,"after_commit")
    with scope(tb):
        scan(B,"B")
    try:
        with scope(ta):
            scan(A,"before_rollback")
            raise ScopeRefused("synthetic_rollback")
    except ScopeRefused:
        pass
    scan(None,"after_rollback")
    check("same_connection_after_rollback",pid()==original_pid)
    check("malformed_native_refused",reject(lambda:enter("not-a-token")))
    def wrong_key():
        with lab_read_scope(tb, signer_key=b"x"*32):
            pass
    check("wrong_mac_refused",reject(wrong_key))
    with transaction.atomic(using=ALIAS):
        check("outer_transaction_refused",reject(lambda:enter(ta)))
    with scope(ta):
        BasePatientProfile.objects.filter(patient=ua).update(auth_token_version=5)
        scan(None,"revoked_in_scope")
    check("revoked_bearer_refused",reject(lambda:enter(ta)))
    ua.refresh_from_db()
    fresh=issue_native_token(ua)
    with scope(fresh):
        scan(A,"fresh")
        User.objects.filter(pk=ua.pk).update(is_active=False)
        scan(None,"inactive_in_scope")
    check("inactive_bearer_refused",reject(lambda:enter(fresh)))
    for stmt in ["SELECT encrypted_credential FROM public.diabetes_cgmconnection",
                 "SELECT password FROM public.auth_user",
                 "SELECT * FROM public.core_basepatientprofile",
                 "SELECT key FROM fixture_private.secret",
                 "UPDATE public.diabetes_logentry SET blood_sugar=101",
                 "SET ROLE fixture_owner"]:
        try:
            with scope(tb):
                with conn.cursor() as cur:
                    cur.execute(stmt)
        except DatabaseError as exc:
            check("denied "+stmt,getattr(exc.__cause__,"pgcode",None)=="42501")
        else:
            raise AssertionError("privilege ceiling failed")
    scan(None,"after_sql_exception")
    with scope(tb):
        scan(B,"B_final")
    scan(None,"final")
    check("quarantine_http_unchanged",Client(HTTP_HOST="localhost").get("/api/v1/logs",secure=True,HTTP_AUTHORIZATION="Bearer "+tb).status_code==503)
    connections.close_all()
    admin.close()
    print(f"E15_DJANGO_ORM_LAB_PASS {lab.count}/{lab.count}; TABLES=18; PAYLOAD_PATHS=3; NO_ADMISSION",flush=True)

if __name__=="__main__":
    main()
