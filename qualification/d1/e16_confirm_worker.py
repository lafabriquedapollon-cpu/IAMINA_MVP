"""Independent synthetic confirmation worker. No source writer or reserve credentials."""
import os
from contextlib import closing
import psycopg2
from core.d1_revocation_coordinator import Receipt


def _query(port, dbname, role, password, statement, args):
    with closing(psycopg2.connect(host="127.0.0.1", port=port, dbname=dbname,
                 user=role, password=password, connect_timeout=3,
                 options="-c statement_timeout=8000 -c lock_timeout=3000")) as db:
        with db, db.cursor() as c:
            c.execute("SELECT session_user,current_user,current_database(),current_setting('server_version_num')::int")
            s,u,d,v=c.fetchone()
            if (s,u,d)!=(role,role,dbname) or not 160000<=v<170000:
                raise RuntimeError("QA role refused")
            c.execute("SET LOCAL synchronous_commit=on")
            c.execute(statement,args)
            return c.fetchone()


def control_ready(epoch):
    """QA-only independent epoch and hold check. No mutation permission."""
    if os.environ.get("IAMINA_E16_COORDINATOR_QA")!="1":
        return False
    try:
        return _query(56432,"iamina_e16_control","qa_control_reader",
                      os.environ["E16_CONTROL_PASSWORD"],
                      "SELECT epoch,held FROM qa_control.state WHERE singleton=true",())==(epoch,False)
    except (psycopg2.Error, KeyError, RuntimeError):
        return False


def confirm_committed(expected):
    if not control_ready(expected.epoch):
        return False
    try:
        actual=_query(5432,"iamina_e16_source","qa_commit_read",
                      os.environ["E16_READ_PASSWORD"],
                      "SELECT subject,epoch,version,op FROM qa_e16.committed WHERE subject=%s",
                      (expected.subject,))
        if actual!=(expected.subject,expected.epoch,expected.version,expected.operation):
            return False
        result=_query(55432,"iamina_e16_witness","qa_confirmer",
                      os.environ["E16_CONFIRM_PASSWORD"],
                      "SELECT qa_w.confirm(%s,%s,%s,%s)",actual)
        if result==(True,):
            return control_ready(expected.epoch) and _query(5432,"iamina_e16_source","qa_commit_read",os.environ["E16_READ_PASSWORD"],"SELECT subject,epoch,version,op FROM qa_e16.committed WHERE subject=%s",(expected.subject,))==actual
        # Idempotent acknowledgement only, never reapply or grant.
        observed=_query(55432,"iamina_e16_witness","qa_confirmer",
                        os.environ["E16_CONFIRM_PASSWORD"],
                        "SELECT * FROM qa_w.observe(%s)",(expected.subject,))
        return control_ready(expected.epoch) and _query(5432,"iamina_e16_source","qa_commit_read",os.environ["E16_READ_PASSWORD"],"SELECT subject,epoch,version,op FROM qa_e16.committed WHERE subject=%s",(expected.subject,))==actual and observed is not None and (observed[0],observed[1],observed[2],observed[4])==(
            expected.epoch,expected.version,expected.operation,False)
    except (psycopg2.Error, KeyError, RuntimeError):
        return False


def recover_committed(subject, operation):
    """Recover by durable operation identifier; never replay a credential mutation."""
    if os.environ.get("IAMINA_E16_COORDINATOR_QA")!="1":
        return False
    try:
        actual=_query(5432,"iamina_e16_source","qa_commit_read",
                      os.environ["E16_READ_PASSWORD"],
                      "SELECT subject,epoch,version,op FROM qa_e16.committed WHERE subject=%s",
                      (subject,))
        if actual is None or actual[3]!=operation:
            return False
        return confirm_committed(Receipt(*actual))
    except (psycopg2.Error, KeyError, RuntimeError):
        return False
