"""E1.6 hosted witness transport. Metadata only, never an admission authority.

This adapter does not activate routes, provision credentials or confirm source
commits. The independent confirmer and rollback anchor must be qualified before
binding to the coordinator. No QA guard is relaxed.
"""
from contextlib import closing
from dataclasses import dataclass, field
import re

import psycopg2

_HOST = "ep-young-bonus-bg5svp99.c-9.eu-central-1.aws.neon.tech"
_DATABASE = "iamina_witness"
_ROLE = "e16_reserver_runtime"
_MAX = 2**63 - 1
_SUBJECT = re.compile(r"[0-9a-f]{32}")
_OP = re.compile(r"(logout|password|reset):[0-9a-f]{32}")
_IDENTITY = """
SELECT session_user, current_user, current_database(),
       current_setting('server_version_num')::int,
       r.rolcanlogin, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
       r.rolreplication, r.rolbypassrls,
       pg_has_role(current_user, 'e16_reserver', 'USAGE'),
       has_function_privilege(current_user, 'e16_w.observe(text)', 'EXECUTE'),
       has_function_privilege(current_user, 'e16_w.reserve(text,bigint,bigint,text,text)', 'EXECUTE'),
       has_function_privilege(current_user, 'e16_w.confirm(text,bigint,bigint,text)', 'EXECUTE'),
       has_schema_privilege(current_user, 'e16_w', 'CREATE'),
       EXISTS (
         SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='e16_w' AND c.relkind='r'
         AND (has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
              OR has_any_column_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
       ),
       EXISTS (SELECT 1 FROM pg_stat_ssl WHERE pid=pg_backend_pid() AND ssl),
       EXISTS (SELECT 1 FROM pg_roles extra WHERE extra.rolname NOT IN (current_user, 'e16_reserver')
               AND pg_has_role(current_user, extra.oid, 'MEMBER'))
FROM pg_roles r WHERE r.rolname=current_user
"""


def _subject(s):
    return type(s) is str and _SUBJECT.fullmatch(s) is not None


def _op(o, birth=False):
    return type(o) is str and ((birth and o == "birth") or _OP.fullmatch(o) is not None)


def _integer(v, lo, hi=_MAX):
    return type(v) is int and lo <= v <= hi


def _identity_ok(row):
    return (
        type(row) is tuple and len(row) == 18
        and row[:3] == (_ROLE, _ROLE, _DATABASE)
        and _integer(row[3], 160000, 169999)
        and all(a is b for a, b in zip(
            row[4:], (True, False, False, False, False, False,
                      True, True, True, False, False, False, True, False)))
    )


@dataclass(frozen=True)
class HostedWitness:
    password: str = field(repr=False)
    sslrootcert: str = field(repr=False)

    def _query(self, statement, params):
        if not isinstance(self.password, str) or not self.password or not isinstance(self.sslrootcert, str) or not self.sslrootcert:
            return None
        try:
            with closing(psycopg2.connect(
                host=_HOST, port=5432, dbname=_DATABASE, user=_ROLE,
                password=self.password, sslmode="verify-full",
                sslrootcert=self.sslrootcert, connect_timeout=3,
                options="-c statement_timeout=8000 -c lock_timeout=3000",
                target_session_attrs="read-write",
            )) as db:
                with db, db.cursor() as cur:
                    cur.execute(_IDENTITY)
                    if not _identity_ok(cur.fetchone()):
                        return None
                    cur.execute("SET LOCAL synchronous_commit=on")
                    cur.execute(statement, params)
                    rows = cur.fetchmany(2)
                    # Return only after the enclosing transaction commits.
                return rows[0] if len(rows) == 1 else None
        except Exception:
            # Do not log credentials, SQL errors, identifiers, or retry a mutation.
            return None

    def observe(self, subject):
        if not _subject(subject):
            return None
        row = self._query("SELECT epoch,version,op,previous,pending FROM e16_w.observe(%s)", (subject,))
        if (type(row) is not tuple or len(row) != 5 or
            not _integer(row[0], 1) or not _integer(row[1], 0) or
            not _op(row[2], birth=True) or not _op(row[3], birth=True) or
            type(row[4]) is not bool):
            return None
        return row[0], row[1], row[2], row[4]

    def reserve(self, previous, operation):
        try:
            s,e,v,p = previous.subject,previous.epoch,previous.version,previous.operation
            if not (_subject(s) and _integer(e,1) and _integer(v,0,_MAX-1)
                    and _op(p,birth=True) and _op(operation) and p != operation):
                return False
            row = self._query("SELECT e16_w.reserve(%s,%s,%s,%s,%s)", (s,e,v,p,operation))
            return type(row) is tuple and len(row) == 1 and row[0] is True
        except Exception:
            return False
