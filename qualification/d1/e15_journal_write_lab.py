"""Journal UUID write and deterministic derivation transaction on disposable PG16.
No HTTP admission, no external services, no real patients.
"""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import e15_positive_read_pg16 as previous
from django.db import connections, transaction, DatabaseError, IntegrityError
from django.test import Client
from django.utils import timezone
from core.native_auth import issue_native_token
from core.e15_lab_read_scope import ALIAS, lab_read_scope, ScopeRefused
from diabetes.api.v1.logs import _persist_journal_snapshot
from diabetes.api.v1.schemas import LogEntryCreateSchema
from diabetes.models import LogEntry
from diabetes.models.clinical_observation import ClinicalObservationState
from diabetes.models.companion_review import CompanionReviewAnchor, CompanionReviewObservationSnapshot
from diabetes.models.proactive_insight import ProactiveInsightState
from diabetes.services.clinical.observation_erasure import reconcile_personal_response_memory_after_source_erasure
from diabetes.services.clinical.observation_memory import refresh_personal_response_memory

lab=previous.lab
q=lab.query
check=lab.check


def configure_writer(admin):
    # No production SQL and no changes to the closed quarantine fixture.
    direct=("diabetes_logentry","diabetes_clinicalobservationstate")
    for t in direct:
        q(admin,f"""CREATE POLICY lab_insert ON public.{t} FOR INSERT TO fixture_runtime
            WITH CHECK (patient_id=fixture_private.uid());
            CREATE POLICY lab_update ON public.{t} FOR UPDATE TO fixture_runtime
            USING (patient_id=fixture_private.uid()) WITH CHECK (patient_id=fixture_private.uid());
            GRANT SELECT,INSERT,UPDATE ON public.{t} TO fixture_runtime""")
        seq=q(admin,"SELECT pg_get_serial_sequence(%s,'id')",("public."+t,))[0][0]
        assert seq in ("public.diabetes_logentry_id_seq","public.diabetes_clinicalobservationstate_id_seq")
        q(admin,f"GRANT USAGE ON SEQUENCE {seq} TO fixture_runtime")
    for t in ("diabetes_logentry","diabetes_clinicalobservationstate","diabetes_companionreviewanchor"):
        q(admin,f"""CREATE POLICY lab_delete ON public.{t} FOR DELETE TO fixture_runtime
            USING (patient_id=fixture_private.uid()); GRANT SELECT,DELETE ON public.{t} TO fixture_runtime""")
    for t,parent,fk in (("diabetes_companionreviewobservationsnapshot","diabetes_companionreviewanchor","anchor_id"),
                        ("diabetes_proactiveinsightstate","diabetes_clinicalobservationstate","observation_id")):
        q(admin,f"""CREATE POLICY lab_delete ON public.{t} FOR DELETE TO fixture_runtime
            USING (EXISTS(SELECT 1 FROM public.{parent} p WHERE p.id={t}.{fk}
                         AND p.patient_id=fixture_private.uid()));
            GRANT SELECT,DELETE ON public.{t} TO fixture_runtime""")
    # Match the existing canonical User row lock, not an unrelated advisory lock.
    # Only the private NOLOGIN owner may lock the single verified patient ID.
    q(admin,"""GRANT UPDATE(id) ON public.auth_user TO fixture_owner;
        CREATE FUNCTION fixture_private.lock_patient(requested bigint) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fixture_private AS $$
        DECLARE locked bigint;
        BEGIN
          IF requested IS NULL OR requested IS DISTINCT FROM fixture_private.uid() THEN RETURN false; END IF;
          SELECT id INTO locked FROM public.auth_user WHERE id=requested FOR UPDATE;
          RETURN locked IS NOT NULL AND requested IS NOT DISTINCT FROM fixture_private.uid();
        END $$;
        ALTER FUNCTION fixture_private.lock_patient(bigint) OWNER TO fixture_owner;
        REVOKE ALL ON FUNCTION fixture_private.lock_patient(bigint) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION fixture_private.lock_patient(bigint) TO fixture_runtime""")


def main():
    admin=lab.connect(lab.ADMIN,lab.PASSWORD);admin.autocommit=True
    ua,ub,A,B=previous.setup(admin)
    configure_writer(admin)
    cfg=deepcopy(connections["default"].settings_dict)
    cfg.update(USER=lab.RUNTIME,PASSWORD=lab.RUNTIME_PASSWORD,CONN_MAX_AGE=600)
    connections.databases[ALIAS]=cfg
    conn=connections[ALIAS]
    ta,tb=issue_native_token(ua),issue_native_token(ub)
    now=timezone.now()
    uuids=[uuid4() for _ in range(3)]
    inputs=[LogEntryCreateSchema(client_uuid=u,blood_sugar=130+i,stressed="yes",
            logged_at=now-timedelta(days=i+1),meal_type="") for i,u in enumerate(uuids)]
    def scope(token):
        return lab_read_scope(token,signer_key=lab.KEY)
    def persist(uid,data):
        return _persist_journal_snapshot(uid,data,using=ALIAS)
    def reconcile(uid):
        return reconcile_personal_response_memory_after_source_erasure(patient_id=uid,using=ALIAS)
    def refresh(uid):
        return refresh_personal_response_memory(patient_id=uid,using=ALIAS)
    def rows(uid):
        return list(LogEntry.objects.using(ALIAS).filter(patient_id=uid).order_by("pk").values_list("pk","client_uuid","blood_sugar"))
    def refused(fn, codes=("42501",)):
        try:
            with transaction.atomic(using=ALIAS):
                fn()
        except DatabaseError as exc:
            return getattr(exc.__cause__,"pgcode",None) in codes
        return False
    check("no_context_empty",rows(ua.pk)==[])
    check("no_context_insert_refused",refused(lambda:persist(ua.pk,inputs[0])))
    with scope(ta):
        for x in inputs:
            check("own_insert",persist(ua.pk,x)==(True,False))
        ids=rows(ua.pk)
        check("own_new_rows_visible",len(ids)==4)
        check("replay_same_uuid_no_duplicate",persist(ua.pk,inputs[0])==(False,False) and rows(ua.pk)==ids)
        check("B_hidden",rows(ub.pk)==[])
        check("foreign_insert_refused",refused(lambda:persist(ub.pk,inputs[0])))
        check("foreign_update_hidden",LogEntry.objects.using(ALIAS).filter(patient_id=ub.pk).update(blood_sugar=200)==0)
        check("owner_reassignment_refused",refused(lambda:LogEntry.objects.using(ALIAS).filter(client_uuid=uuids[0]).update(patient_id=ub.pk)))
        check("no_auth_user_read",refused(lambda:q_cursor(conn,"SELECT password FROM public.auth_user")))
        check("no_secret_read",refused(lambda:q_cursor(conn,"SELECT encrypted_credential FROM public.diabetes_cgmconnection")))
        check("foreign_lock_denied",q_cursor(conn,"SELECT fixture_private.lock_patient(%s)",(ub.pk,))==[(False,)])
        result=refresh(ua.pk)
        check("canonical_positive_derivation",any(p.key=="context:stress" for p in result.patterns))
        check("derived_materialized",ClinicalObservationState.objects.using(ALIAS).filter(patient_id=ua.pk,observation_key="context:stress").exists())
    check("commit_source_count",LogEntry.objects.filter(patient=ua).count()==4)
    check("commit_derived",ClinicalObservationState.objects.filter(patient=ua,observation_key="context:stress").exists())
    with scope(tb):
        check("B_foreign_uuid_conflict",refused(lambda:persist(ub.pk,inputs[0]),("23505",)))
        check("B_own_row_only",len(rows(ub.pk))==1)
        check("B_cannot_delete_A",LogEntry.objects.using(ALIAS).filter(patient_id=ua.pk).delete()[0]==0)
    edited=inputs[0].model_copy(update={"stressed":"","blood_sugar":155})
    try:
        with scope(ta):
            check("edit_visible_in_tx",persist(ua.pk,edited)==(False,True))
            reconcile(ub.pk)
    except ScopeRefused:
        check("foreign_reconcile_refused",True)
    else:
        raise AssertionError("foreign reconcile permitted")
    check("rollback_source_unchanged",LogEntry.objects.get(client_uuid=uuids[0]).blood_sugar==130)
    check("rollback_derivation_unchanged",ClinicalObservationState.objects.filter(patient=ua,observation_key="context:stress").exists())
    with scope(ta):
        check("same_uuid_edit",persist(ua.pk,edited)==(False,True))
        result=reconcile(ua.pk)
        check("recomputed_no_stale_pattern",not any(p.key=="context:stress" for p in result.patterns))
        check("derived_erasure",not ClinicalObservationState.objects.using(ALIAS).filter(patient_id=ua.pk).exists())
        check("anchor_erasure",not CompanionReviewAnchor.objects.using(ALIAS).filter(patient_id=ua.pk).exists())
    check("edit_committed",LogEntry.objects.get(client_uuid=uuids[0]).blood_sugar==155)
    check("A_snapshot_removed",not CompanionReviewObservationSnapshot.objects.filter(pk=A["diabetes_companionreviewobservationsnapshot"]).exists())
    check("A_proactive_removed",not ProactiveInsightState.objects.filter(pk=A["diabetes_proactiveinsightstate"]).exists())
    check("B_derived_preserved",ClinicalObservationState.objects.filter(pk=B["diabetes_clinicalobservationstate"]).exists() and CompanionReviewAnchor.objects.filter(pk=B["diabetes_companionreviewanchor"]).exists() and CompanionReviewObservationSnapshot.objects.filter(pk=B["diabetes_companionreviewobservationsnapshot"]).exists() and ProactiveInsightState.objects.filter(pk=B["diabetes_proactiveinsightstate"]).exists())
    check("B_source_preserved",LogEntry.objects.get(pk=B["diabetes_logentry"]).blood_sugar==100)
    check("final_no_context",rows(ua.pk)==[] and rows(ub.pk)==[])
    client=Client(HTTP_HOST="localhost",HTTP_AUTHORIZATION="Bearer "+ta)
    check("http_batch_quarantine",client.post("/api/v1/logs/batch",data="[]",content_type="application/json",secure=True).status_code==503)
    qualify_races(admin,ua,ub,ta,tb,uuids[0])
    connections.close_all();admin.close()
    print(f"E15_JOURNAL_LAB_PASS {lab.count}/{lab.count}; UUID_AND_DERIVATION_AND_CONCURRENCY; NO_ADMISSION",flush=True)


def qualify_races(admin, ua, ub, ta, tb, edited_uuid):
    """Two physical runtime connections; observe actual PostgreSQL blocking."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from time import monotonic, sleep
    from django.http import Http404
    from diabetes.api.v1.logs import (
        _serialized_journal_snapshot, _create_patient_log,
        _patch_patient_log, _delete_patient_log,
    )
    from diabetes.api.v1.schemas import LogEntryUpdateSchema

    def scope(token):
        return lab_read_scope(token, signer_key=lab.KEY)

    def worker(token, fn, pid_queue):
        try:
            with scope(token):
                c=connections[ALIAS]
                q_cursor(c,"SELECT set_config('lock_timeout','5s',true)")
                pid_queue.put(q_cursor(c,"SELECT pg_backend_pid()")[0][0])
                result=fn()
            return result
        finally:
            connections.close_all()

    def race(first, second, *, independent=None):
        with ThreadPoolExecutor(max_workers=2) as pool:
            with scope(ta):
                conn=connections[ALIAS]
                first_pid=q_cursor(conn,"SELECT pg_backend_pid()")[0][0]
                q_cursor(conn,"SELECT set_config('lock_timeout','5s',true)")
                expected=first()
                queue=Queue()
                f=pool.submit(worker,ta,second,queue)
                second_pid=queue.get(timeout=4)
                check("distinct_backend_pid",first_pid!=second_pid)
                end=monotonic()+3
                while monotonic()<end:
                    if first_pid in q(admin,"SELECT pg_blocking_pids(%s)",(second_pid,))[0][0]:
                        break
                    if f.done():
                        raise AssertionError("second mutation did not wait for the first")
                    sleep(0.025)
                else:
                    raise AssertionError("no actual PostgreSQL blocking observed")
                check("same_patient_lock_observed",not f.done())
                if independent is not None:
                    other=Queue()
                    g=pool.submit(worker,tb,independent,other)
                    check("other_patient_not_blocked",g.result(timeout=2) is True)
            return expected,f.result(timeout=6)

    def snapshot(uid,data):
        return _serialized_journal_snapshot(uid,data,using=ALIAS)
    def refresh():
        return refresh_personal_response_memory(patient_id=ua.pk,using=ALIAS)
    def patch(pk,**fields):
        return _patch_patient_log(ua.pk,pk,LogEntryUpdateSchema(**fields),using=ALIAS)
    def remove(pk):
        return _delete_patient_log(ua.pk,pk,using=ALIAS)
    def entry(**fields):
        return LogEntryCreateSchema(client_uuid=uuid4(),blood_sugar=120,
            logged_at=timezone.now()-timedelta(days=6),meal_type="",**fields)

    data=entry()
    b_data=entry()
    a,b=race(lambda:snapshot(ua.pk,data),lambda:snapshot(ua.pk,data),
        independent=lambda:snapshot(ub.pk,b_data)==(True,False))
    check("concurrent_uuid_idempotent",a==(True,False) and b==(False,False))
    check("exactly_one_uuid",LogEntry.objects.filter(client_uuid=data.client_uuid,patient=ua).count()==1)

    # The same shared CREATE/PATCH/DELETE operations the HTTP handlers call.
    with scope(ta):
        new=_create_patient_log(ua.pk,entry(),using=ALIAS)
        check("create_real_row",LogEntry.objects.using(ALIAS).filter(pk=new.pk,patient_id=ua.pk).exists())
        old=LogEntry.objects.using(ALIAS).get(client_uuid=edited_uuid)
        patch(old.pk,stressed="yes")
        check("restored_stress_pattern",any(p.key=="context:stress" for p in refresh().patterns))
    pk=old.pk
    _,after=race(lambda:patch(pk,stressed=""),refresh)
    check("patch_then_refresh_no_stale_pattern",not any(p.key=="context:stress" for p in after.patterns))
    check("patch_durable_no_stale",not ClinicalObservationState.objects.filter(patient=ua,observation_key="context:stress").exists())
    with scope(ta):
        patch(pk,stressed="yes")
        check("stress_rematerialized",any(p.key=="context:stress" for p in refresh().patterns))
    before,_=race(refresh,lambda:remove(pk))
    check("refresh_before_delete_had_pattern",any(p.key=="context:stress" for p in before.patterns))
    check("delete_durable_no_stale",not LogEntry.objects.filter(pk=pk).exists() and not ClinicalObservationState.objects.filter(patient=ua,observation_key="context:stress").exists())
    # PATCH races with PATCH: independent fields must not be lost.
    _,latest=race(lambda:patch(new.pk,blood_sugar=140),lambda:patch(new.pk,stressed="yes"))
    check("concurrent_partial_fields_preserved",latest.blood_sugar==140 and latest.stressed=="yes")
    check("partial_fields_durable",LogEntry.objects.get(pk=new.pk).blood_sugar==140)
    with scope(tb):
        for fn in (
            lambda:_patch_patient_log(ub.pk,new.pk,LogEntryUpdateSchema(blood_sugar=200),using=ALIAS),
            lambda:_delete_patient_log(ub.pk,new.pk,using=ALIAS),
        ):
            try:
                fn()
            except Http404:
                check("foreign_mutation_404",True)
            else:
                raise AssertionError("foreign mutation admitted")
    check("foreign_target_preserved",LogEntry.objects.get(pk=new.pk).blood_sugar==140)
    check("B_independent_source_preserved",LogEntry.objects.filter(patient=ub,client_uuid=b_data.client_uuid).count()==1)
    client=Client(HTTP_HOST="localhost",HTTP_AUTHORIZATION="Bearer "+ta)
    for name,method,path,body in (
        ("create",client.post,"/api/v1/logs","{}"),
        ("patch",client.patch,f"/api/v1/logs/{new.pk}","{}"),
        ("delete",client.delete,f"/api/v1/logs/{new.pk}",""),
    ):
        check("http_"+name+"_quarantine",method(path,data=body,content_type="application/json",secure=True).status_code==503)


def q_cursor(conn,stmt,params=None):
    with conn.cursor() as cur:
        cur.execute(stmt,params)
        return cur.fetchall()


if __name__=="__main__":
    main()
