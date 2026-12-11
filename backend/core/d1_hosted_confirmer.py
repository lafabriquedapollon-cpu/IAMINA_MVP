"""Independent E1.6 confirmation transport, not an admission authority.

Run in a separate trust domain, never construct from Django's credentials.
The injected anchor must read the authoritative, independently restored control
state. Until that service and the atomic source producer are qualified, do not
bind this module to product routes. A positive result is metadata only.
"""
from contextlib import closing
from dataclasses import dataclass, field
import psycopg2
from core.d1_hosted_witness import _subject, _op, _integer, _HOST, _DATABASE

_SOURCE_HOST = "ep-shiny-dust-b10ng7ru.c-5.eu-central-1.aws.neon.tech"
_SOURCE_ROLE = "e16_commit_reader_runtime"
_CONFIRM_ROLE = "e16_confirmer_runtime"
_BASE = """SELECT session_user,current_user,current_database(),
 current_setting('server_version_num')::int,
 r.rolcanlogin,r.rolsuper,r.rolcreatedb,r.rolcreaterole,r.rolreplication,r.rolbypassrls,
 EXISTS(SELECT 1 FROM pg_stat_ssl WHERE pid=pg_backend_pid() AND ssl), """
_SOURCE_ID = _BASE + """
 pg_has_role(current_user,'e16_commit_reader','USAGE'),
 has_table_privilege(current_user,'e16_source.committed','SELECT'),
 has_schema_privilege(current_user,'e16_source','CREATE'),
 has_table_privilege(current_user,'e16_source.receipt','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_table_privilege(current_user,'public.auth_user','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_table_privilege(current_user,'public.core_basepatientprofile','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_table_privilege(current_user,'e16_source.committed','INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_any_column_privilege(current_user,'e16_source.committed','INSERT,UPDATE,REFERENCES')
 OR has_function_privilege(current_user,'e16_source.record(integer,text,bigint,bigint,text,text)','EXECUTE')
 OR EXISTS(SELECT 1 FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
 JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE a.attnum>0 AND NOT a.attisdropped
 AND ((n.nspname='public' AND c.relname IN ('auth_user','core_basepatientprofile'))
 OR (n.nspname='e16_source' AND c.relname='receipt'))
 AND has_column_privilege(current_user,c.oid,a.attnum,'SELECT,INSERT,UPDATE,REFERENCES')),
 EXISTS(SELECT 1 FROM pg_roles extra WHERE extra.rolname NOT IN (current_user,'e16_commit_reader')
 AND pg_has_role(current_user,extra.oid,'MEMBER'))
 FROM pg_roles r WHERE r.rolname=current_user
"""
_WITNESS_ID = _BASE + """
 pg_has_role(current_user,'e16_confirmer','USAGE'),
 has_function_privilege(current_user,'e16_w.observe(text)','EXECUTE'),
 has_function_privilege(current_user,'e16_w.confirm(text,bigint,bigint,text)','EXECUTE'),
 has_function_privilege(current_user,'e16_w.reserve(text,bigint,bigint,text,text)','EXECUTE'),
 has_schema_privilege(current_user,'e16_w','CREATE'),
 EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='e16_w' AND c.relkind='r'
 AND (has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_any_column_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))),
 EXISTS(SELECT 1 FROM pg_roles extra WHERE extra.rolname NOT IN (current_user,'e16_confirmer')
 AND pg_has_role(current_user,extra.oid,'MEMBER'))
 FROM pg_roles r WHERE r.rolname=current_user
"""

def _exact(row, expected):
    return type(row) is tuple and len(row)==len(expected) and all(
        type(x) is type(y) and x==y for x,y in zip(row,expected))

def _identity(row, role, database, source):
    flags=(True,False,False,False,False,False,True)
    flags+= (True,True,False,False,False) if source else (True,True,True,False,False,False,False)
    return (type(row) is tuple and len(row)==4+len(flags)
            and row[:3]==(role,role,database)
            and _integer(row[3],160000,169999)
            and _exact(row[4:],flags))

@dataclass(frozen=True)
class HostedConfirmer:
    source_password: str = field(repr=False)
    witness_password: str = field(repr=False)
    sslrootcert: str = field(repr=False)
    anchor: object = field(repr=False)

    def _query(self, source, statement, params):
        host,db,role,password,identity=(
            (_SOURCE_HOST,"neondb",_SOURCE_ROLE,self.source_password,_SOURCE_ID)
            if source else (_HOST,_DATABASE,_CONFIRM_ROLE,self.witness_password,_WITNESS_ID))
        if not password or not self.sslrootcert:
            return None
        try:
            with closing(psycopg2.connect(host=host,port=5432,dbname=db,user=role,
                password=password,sslmode="verify-full",sslrootcert=self.sslrootcert,
                connect_timeout=3,options="-c statement_timeout=8000 -c lock_timeout=3000",
                target_session_attrs="read-write")) as conn:
                if source:
                    conn.set_session(readonly=True)
                with conn,conn.cursor() as cur:
                    cur.execute(identity)
                    if not _identity(cur.fetchone(),role,db,source):
                        return None
                    cur.execute("SET LOCAL synchronous_commit=on")
                    cur.execute(statement,params)
                    rows=cur.fetchmany(2)
                return rows[0] if len(rows)==1 else None
        except Exception:
            return None

    def _ready(self, epoch):
        return _exact(self.anchor.read_state(),(epoch,False))

    def _source(self, subject):
        return self._query(True,"SELECT subject,epoch,version,op FROM e16_source.committed WHERE subject=%s",(subject,))

    def _observe(self, subject):
        row=self._query(False,"SELECT epoch,version,op,previous,pending FROM e16_w.observe(%s)",(subject,))
        if (type(row) is not tuple or len(row)!=5 or not _integer(row[0],1)
            or not _integer(row[1],0) or not _op(row[2],birth=True)
            or not _op(row[3],birth=True) or type(row[4]) is not bool):
            return None
        return row[0],row[1],row[2],row[4]

    def confirm_committed(self, subject, epoch, version, operation):
        """Recover exact receipt, never execute a source mutation or admit a session."""
        try:
            if not (_subject(subject) and _integer(epoch,1) and _integer(version,1) and _op(operation)):
                return False
            expected=(subject,epoch,version,operation)
            pending=(epoch,version,operation,True)
            confirmed=(epoch,version,operation,False)
            if not self._ready(epoch) or not _exact(self._source(subject),expected):
                return False
            observed=self._observe(subject)
            if _exact(observed,pending):
                if not self._ready(epoch):
                    return False
                ack=self._query(False,"SELECT e16_w.confirm(%s,%s,%s,%s)",expected)
                if not _exact(ack,(True,)):
                    return False
            elif not _exact(observed,confirmed):
                return False
            return (self._ready(epoch) and _exact(self._source(subject),expected)
                    and _exact(self._observe(subject),confirmed) and self._ready(epoch))
        except Exception:
            return False
