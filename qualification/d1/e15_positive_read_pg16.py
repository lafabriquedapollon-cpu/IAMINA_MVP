"""Isolated migrated PG16 read qualification. No deployment or quarantine mutation."""
import hashlib,hmac,secrets,sys,uuid
from pathlib import Path
import psycopg2
import e15_identity_pg16 as lab
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
import django
django.setup()
from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.utils import timezone
from core.models import BasePatientProfile
from core.native_auth import issue_native_token,verify_native_token,decode_native_identity

DB="iamina_e15_positive_fixture"
lab.DB=DB
lab.PASSWORD="catalog-ci-fixture-only"
q=lab.query
check=lab.check
def model(name):
    return apps.get_model("diabetes",name)
def seed(user,label):
    out={}
    def make(name,**fields):
        m=model(name); obj=m.objects.create(**fields); out[m._meta.db_table]=obj.pk; return obj
    now=timezone.now()
    p=BasePatientProfile.objects.create(patient=user,auth_token_version=4)
    make("DiabetesProfile",base_profile=p)
    v=make("AfterVisitAnchor",patient=user,occurred_at=now,source="after-visit.patient-recorded.v1")
    make("AfterVisitFactRecord",anchor=v,key="fixture",value={},fact_kind="patient_recorded",source="fixture",recorded_at=now)
    make("AIChatMessage",patient=user,role="user",message="synthetic")
    make("AISummary",patient=user,summary_text="synthetic")
    make("AuditLog",patient=user,action="login")
    make("CGMConnection",patient=user,source="linx",base_url="https://example.invalid",auth_type="bearer",encrypted_credential="not-a-credential")
    s=make("CGMSensorSession",patient=user,source="linx",session_key=label,started_at=now,expected_interval_minutes=5)
    make("CGMReadingRecord",patient=user,source="linx",session=s,recorded_at=now,glucose_mg_dl=100,dedupe_key=hashlib.sha256(label.encode()).hexdigest())
    evidence=dict(observation_key="fixture",status="active",first_seen_at=now,last_seen_at=now,status_changed_at=now,recurrence_count=2,evidence_strength="limited",baseline_delta_mg_dl=0,observation_median_glucose_mg_dl=100,window_median_glucose_mg_dl=100,evidence_window_days=90,evidence_id="rule.personal-response.repetition.v1",producer="diabetes.personal_response.v1")
    o=make("ClinicalObservationState",patient=user,kind="context",observations=2,distinct_days=2,last_evidence_fingerprint="a"*64,**evidence)
    a=make("CompanionReviewAnchor",patient=user)
    make("CompanionReviewObservationSnapshot",anchor=a,last_refreshed_at=now,evidence_fingerprint="a"*64,**evidence)
    make("ProactiveInsightState",observation=o,state="new",clinical_relevance="observational",action_class="MONITOR",last_observation_fingerprint="a"*64,current_signature="b"*64)
    make("DemoFeedback",patient=user,was_surprised=False)
    make("IAminaDeepMemorySnapshot",patient=user)
    make("IAminaMemorySnapshot",patient=user)
    make("LabReport",patient=user)
    make("LogEntry",patient=user,logged_at=now,blood_sugar=100,client_uuid=uuid.uuid4())
    assert len(out)==18
    return out

def setup(a):
    assert settings.IAMINA_D1_HTTP_MODE=="quarantine"
    assert connection.settings_dict["NAME"]==DB and connection.settings_dict["HOST"]=="127.0.0.1"
    assert q(a,"SELECT current_database(),session_user,current_setting('server_version_num')::int")[0][:2]==(DB,lab.ADMIN)
    assert 160000<=int(q(a,"SHOW server_version_num")[0][0])<170000
    assert q(a,"SELECT count(*) FROM pg_policy")==[(0,)]
    assert User.objects.count()==0
    assert q(a,"SELECT count(*) FROM pg_constraint WHERE conname IN ('e15_profile_base_uniq','e15_cgm_session_owner_uniq','e15_cgm_reading_session_owner_fk')")[0][0]==3
    ua=User.objects.create(username="fixture-a")
    ub=User.objects.create(username="fixture-b")
    A=seed(ua,"a"); B=seed(ub,"b")
    model("AuditLog").objects.create(patient=None,action="login")
    q(a,"CREATE ROLE fixture_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB; CREATE ROLE fixture_runtime LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD 'fixture-runtime-ci-only'")
    q(a,"CREATE SCHEMA fixture_private AUTHORIZATION fixture_owner; REVOKE CREATE ON SCHEMA public FROM PUBLIC; CREATE EXTENSION pgcrypto WITH SCHEMA fixture_private")
    q(a,"CREATE TABLE fixture_private.secret(key bytea NOT NULL); ALTER TABLE fixture_private.secret OWNER TO fixture_owner")
    q(a,"INSERT INTO fixture_private.secret VALUES (%s)",(psycopg2.Binary(lab.KEY),))
    # Reuse verifier verbatim from previously green fixture, adapting only its account lookup.
    source=Path(lab.__file__).read_text()
    definition=source.split("CREATE FUNCTION fixture_private.uid()",1)[1].split("ALTER FUNCTION fixture_private.uid() OWNER",1)[0]
    definition="CREATE FUNCTION fixture_private.uid()"+definition
    old="fixture_private.accounts WHERE uid=u AND version=v AND active"
    new="public.core_basepatientprofile p JOIN public.auth_user a ON a.id=p.patient_id WHERE p.patient_id=u AND p.auth_token_version=v AND a.is_active"
    assert definition.count(old)==1 and definition.count("BEGIN\n        fields:=")==1
    definition=definition.replace(old,new).replace("BEGIN\n        fields:=","BEGIN\n        IF current_setting('transaction_isolation') <> 'read committed' THEN RETURN NULL; END IF;\n        fields:=")
    q(a,definition)
    q(a,"ALTER FUNCTION fixture_private.uid() OWNER TO fixture_owner; REVOKE ALL ON FUNCTION fixture_private.uid() FROM PUBLIC; GRANT USAGE ON SCHEMA fixture_private TO fixture_runtime; GRANT EXECUTE ON FUNCTION fixture_private.uid() TO fixture_runtime; GRANT SELECT(id,is_active) ON public.auth_user TO fixture_owner; GRANT SELECT(id,patient_id,auth_token_version) ON public.core_basepatientprofile TO fixture_owner")
    q(a,"CREATE FUNCTION fixture_private.owns_profile(bigint) RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,fixture_private AS $$ SELECT EXISTS (SELECT 1 FROM public.core_basepatientprofile p WHERE p.id=$1 AND p.patient_id=fixture_private.uid()) $$; ALTER FUNCTION fixture_private.owns_profile(bigint) OWNER TO fixture_owner; REVOKE ALL ON FUNCTION fixture_private.owns_profile(bigint) FROM PUBLIC; GRANT EXECUTE ON FUNCTION fixture_private.owns_profile(bigint) TO fixture_runtime")
    indirect={
      "diabetes_aftervisitfactrecord":("diabetes_aftervisitanchor","anchor_id"),
      "diabetes_companionreviewobservationsnapshot":("diabetes_companionreviewanchor","anchor_id"),
      "diabetes_proactiveinsightstate":("diabetes_clinicalobservationstate","observation_id"),
    }
    for tbl in sorted(A):
        if tbl in indirect:
            parent,fk=indirect[tbl]
            pred=f"EXISTS (SELECT 1 FROM public.{parent} p WHERE p.id={tbl}.{fk} AND p.patient_id=fixture_private.uid())"
            cols="id"
        elif tbl=="diabetes_patientprofile":
            pred="fixture_private.owns_profile(base_profile_id)"; cols="id"
        else:
            pred="patient_id=fixture_private.uid()"; cols="id,patient_id"
        q(a,f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY; ALTER TABLE public.{tbl} FORCE ROW LEVEL SECURITY; CREATE POLICY fixture_positive ON public.{tbl} FOR SELECT TO fixture_runtime USING ({pred}); GRANT SELECT({cols}) ON public.{tbl} TO fixture_runtime")
    return ua,ub,A,B

def token(conn,bearer):
    ident=decode_native_identity(bearer,require_session=True)
    assert verify_native_token(bearer).pk==ident.user_id
    xid,pid,now=q(conn,"SELECT pg_current_xact_id()::text, pg_backend_pid(), floor(extract(epoch from clock_timestamp()))::bigint")[0]
    sid=hashlib.sha256(ident.session_id.encode("ascii")).hexdigest()
    payload="|".join(map(str,["IAMINA-E15-V1",ident.user_id,ident.version,sid,DB,xid,pid,now+20]))
    return payload+"|"+hmac.new(lab.KEY,payload.encode("ascii"),"sha256").hexdigest()

def main():
    a=lab.connect(lab.ADMIN,lab.PASSWORD); a.autocommit=True
    ua,ub,A,B=setup(a)
    b=lab.connect(lab.RUNTIME,lab.RUNTIME_PASSWORD)
    c=lab.connect(lab.RUNTIME,lab.RUNTIME_PASSWORD)
    ta,tb=issue_native_token(ua),issue_native_token(ub)
    def scan(conn,expected,label):
        for tbl in sorted(A):
            got=q(conn,f"SELECT id FROM public.{tbl} ORDER BY id")
            check(label+" "+tbl,got==([] if expected is None else [(expected[tbl],)]))
    check("actual_runtime_login",q(b,"SELECT session_user,current_user")==[(lab.RUNTIME,lab.RUNTIME)])
    check("runtime_role_ceiling",q(b,"SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole) FROM pg_roles WHERE rolname=current_user")==[(True,)])
    scan(b,None,"no_ctx")
    old=token(b,ta);lab.bind(b,old); scan(b,A,"A")
    lab.bind(c,old); scan(c,None,"other_connection_replay");c.rollback()
    b.commit(); scan(b,None,"after_commit")
    lab.bind(b,old);scan(b,None,"old_transaction_replay")
    lab.bind(b,token(b,tb));scan(b,B,"B")
    b.rollback()
    lab.bind(b,token(b,ta)); BasePatientProfile.objects.filter(patient=ua).update(auth_token_version=5)
    scan(b,None,"revoked")
    b.rollback(); ua.refresh_from_db();fresh=issue_native_token(ua)
    lab.bind(b,token(b,fresh));scan(b,A,"fresh")
    User.objects.filter(pk=ua.pk).update(is_active=False); scan(b,None,"inactive")
    b.rollback()
    for stmt in ["SELECT encrypted_credential FROM public.diabetes_cgmconnection","SELECT password FROM public.auth_user","SELECT * FROM public.core_basepatientprofile","SELECT key FROM fixture_private.secret","SET ROLE fixture_owner","UPDATE public.diabetes_auditlog SET patient_id=NULL"]:
        lab.bind(b,token(b,tb))
        check("privilege_denied "+stmt,lab.denied(b,stmt));b.rollback()
    scan(b,None,"final")
    assert lab.count==188
    print(f"E15_POSITIVE_READ_PASS {lab.count}/{lab.count}; TABLES=18; ID_ONLY; NO_CLINICAL_ADMISSION; QUARANTINE_UNCHANGED",flush=True)
if __name__=="__main__":main()
