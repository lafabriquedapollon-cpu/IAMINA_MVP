"""Differential qualification of the actual Journal/CGM read query paths.
No HTTP admission, no writes via the restricted role, no providers.
"""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import e15_positive_read_pg16 as previous
from django.db import connections, DatabaseError
from django.http import Http404
from django.test import Client
from django.utils import timezone
from core.native_auth import issue_native_token
from core.e15_lab_read_scope import ALIAS, lab_read_scope
from diabetes.api.v1.logs import (_list_patient_logs, _get_patient_log, list_logs, get_log)
from diabetes.api.v1.cgm import (_list_patient_cgm_readings, list_cgm_readings, CGMReadingResponse)
from diabetes.api.v1.schemas import LogEntrySchema, PaginatedLogsResponse
from diabetes.models import LogEntry
from diabetes.models.cgm import CGMReadingRecord

lab=previous.lab
q=lab.query
check=lab.check


def journal(value):
    return PaginatedLogsResponse.model_validate(value).model_dump(mode="json")


def detail(value):
    return LogEntrySchema.model_validate(value).model_dump(mode="json")


def cgm(value):
    return [CGMReadingResponse.model_validate(row).model_dump(mode="json") for row in value]


def notfound(fn):
    try:
        fn()
    except Http404:
        return True
    return False


def main():
    admin=lab.connect(lab.ADMIN,lab.PASSWORD)
    admin.autocommit=True
    ua,ub,A,B=previous.setup(admin)
    LogEntry.objects.filter(patient=ub).update(blood_sugar=140)
    CGMReadingRecord.objects.filter(patient=ub).update(glucose_mg_dl=140)
    now=timezone.now()
    # Two rows A, one B; a stale CGM reading must remain outside the window.
    newest=LogEntry.objects.create(patient=ua,logged_at=now,blood_sugar=110)
    LogEntry.objects.filter(pk=A["diabetes_logentry"]).update(created_at=now-timedelta(days=1))
    CGMReadingRecord.objects.create(patient=ua,source="linx",recorded_at=now-timedelta(days=8),
                                   glucose_mg_dl=120,dedupe_key="c"*64)
    # Journal response fields plus the ownership column, not a table-wide grant.
    q(admin,"""GRANT SELECT(id,patient_id,created_at,logged_at,glycemic_context,meal_type,
        meal_episode_id,blood_sugar,meal_description,meal_items,meal_portions,insulin_units,
        exercised,sleep_quality,stressed,fatigue_level,is_sick,source,client_uuid)
        ON public.diabetes_logentry TO fixture_runtime""")
    # CGM response projection only; internal dedupe/import/session metadata and credential remain private.
    q(admin,"""GRANT SELECT(recorded_at,glucose_mg_dl,trend,device,source)
        ON public.diabetes_cgmreadingrecord TO fixture_runtime""")
    cfg=deepcopy(connections["default"].settings_dict)
    cfg.update(USER=lab.RUNTIME,PASSWORD=lab.RUNTIME_PASSWORD,CONN_MAX_AGE=600)
    connections.databases[ALIAS]=cfg
    conn=connections[ALIAS]
    ta,tb=issue_native_token(ua),issue_native_token(ub)

    def scope(bearer):
        return lab_read_scope(bearer,signer_key=lab.KEY)

    def list_for(uid,page=1,size=50):
        return journal(_list_patient_logs(uid,page,size,using=ALIAS))

    def detail_for(uid,pk):
        return detail(_get_patient_log(uid,pk,using=ALIAS))

    def cgm_for(uid,hours=24):
        return cgm(_list_patient_cgm_readings(uid,hours,using=ALIAS))

    requests={u.pk:SimpleNamespace(user=u) for u in (ua,ub)}
    # Before oracle: exact original product queries and response projection.
    def before_journal(u):
        qs=LogEntry.objects.filter(patient=u).order_by("-created_at")
        return journal({"total":qs.count(),"page":1,"page_size":50,"items":list(qs[:50])})
    def before_cgm(u):
        rows=CGMReadingRecord.objects.filter(patient=u,recorded_at__gte=timezone.now()-timedelta(hours=24)).order_by("recorded_at")
        return cgm([{"recorded_at":r.recorded_at,"glucose_mg_dl":r.glucose_mg_dl,"trend":r.trend,"device":r.device,"source":r.source} for r in rows])
    expected={u.pk:before_journal(u) for u in (ua,ub)}
    expected_cgm={u.pk:before_cgm(u) for u in (ua,ub)}
    for u in (ua,ub):
        check("legacy_journal_parity "+str(u.pk),journal(list_logs(requests[u.pk]))==expected[u.pk])
        check("legacy_cgm_parity "+str(u.pk),cgm(list_cgm_readings(requests[u.pk]))==expected_cgm[u.pk])
    expected_page2=journal(list_logs(requests[ua.pk],2,1))
    expected_detail=detail(get_log(requests[ua.pk],newest.pk))
    check("fixture_distinct_payloads",expected[ua.pk]["total"]==2 and expected[ub.pk]["total"]==1 and expected_cgm[ua.pk]!=expected_cgm[ub.pk])
    check("no_context_journal_empty",list_for(ua.pk)["total"]==0)
    check("no_context_detail_404",notfound(lambda:detail_for(ua.pk,newest.pk)))
    check("no_context_cgm_empty",cgm_for(ua.pk)==[])
    with scope(ta):
        check("A_journal_exact_route_response",list_for(ua.pk)==expected[ua.pk])
        check("A_order_newest_first",list_for(ua.pk)["items"][0]["id"]==newest.pk)
        check("A_pagination_exact",list_for(ua.pk,2,1)==expected_page2)
        check("A_page_bounds",list_for(ua.pk,-1,999)["page_size"]==200 and list_for(ua.pk,-1,999)["page"]==1)
        check("A_empty_page",list_for(ua.pk,99,1)["items"]==[])
        check("A_detail_exact_route_response",detail_for(ua.pk,newest.pk)==expected_detail)
        check("A_foreign_detail_404",notfound(lambda:detail_for(ua.pk,B["diabetes_logentry"])))
        check("A_substituted_owner_detail_404",notfound(lambda:detail_for(ub.pk,B["diabetes_logentry"])))
        check("A_substituted_owner_list_empty",list_for(ub.pk)["total"]==0)
        check("A_cgm_exact_route_response",cgm_for(ua.pk)==expected_cgm[ua.pk])
        check("A_stale_cgm_excluded",len(cgm_for(ua.pk,9999))==1)
        check("A_substituted_owner_cgm_empty",cgm_for(ub.pk)==[])
    check("commit_no_context",list_for(ua.pk)["total"]==0 and cgm_for(ua.pk)==[])
    with scope(tb):
        check("B_journal_exact_route_response",list_for(ub.pk)==expected[ub.pk])
        check("B_detail_exact_route_response",detail_for(ub.pk,B["diabetes_logentry"])==detail(get_log(requests[ub.pk],B["diabetes_logentry"])))
        check("B_cgm_exact_route_response",cgm_for(ub.pk)==expected_cgm[ub.pk])
        check("B_foreign_journal_empty",list_for(ua.pk)["total"]==0)
        check("B_foreign_cgm_empty",cgm_for(ua.pk)==[])
    for stmt in ("SELECT encrypted_credential FROM public.diabetes_cgmconnection",
                 "SELECT dedupe_key FROM public.diabetes_cgmreadingrecord",
                 "SELECT password FROM public.auth_user",
                 "UPDATE public.diabetes_logentry SET blood_sugar=100",
                 "DELETE FROM public.diabetes_logentry"):
        try:
            with scope(tb):
                with conn.cursor() as cur:
                    cur.execute(stmt)
        except DatabaseError as exc:
            check("denied "+stmt,getattr(exc.__cause__,"pgcode",None)=="42501")
        else:
            raise AssertionError("privilege expanded")
    with scope(tb):
        check("B_after_errors",list_for(ub.pk)==expected[ub.pk] and cgm_for(ub.pk)==expected_cgm[ub.pk])
    check("final_no_context",list_for(ub.pk)["total"]==0 and cgm_for(ub.pk)==[])
    client=Client(HTTP_HOST="localhost",HTTP_AUTHORIZATION="Bearer "+tb)
    for path in ("/api/v1/logs","/api/v1/logs/"+str(newest.pk),"/api/v1/cgm/readings"):
        check("quarantine "+path,client.get(path,secure=True).status_code==503)
    connections.close_all()
    admin.close()
    print(f"E15_PRODUCT_READS_LAB_PASS {lab.count}/{lab.count}; ROUTE_QUERIES=3; NO_ADMISSION",flush=True)

if __name__=="__main__":
    main()
