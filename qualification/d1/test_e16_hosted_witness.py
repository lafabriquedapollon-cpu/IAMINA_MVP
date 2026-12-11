"""Focused transport-contract tests; no network, no production credentials."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from core.d1_hosted_witness import HostedWitness, _HOST, _ROLE, _DATABASE

S = "a" * 32
OP = "logout:" + "b" * 32
IDENTITY = (_ROLE,_ROLE,_DATABASE,160016,True,False,False,False,False,False,
            True,True,True,False,False,False,True,False)

class Tests(unittest.TestCase):
    def setUp(self):
        self.w=HostedWitness("synthetic-only","/fixture/ca.pem")
        self.previous=SimpleNamespace(subject=S,epoch=1,version=0,operation="birth")

    def transport(self, rows, identity=IDENTITY):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=identity
        cur.fetchmany.return_value=rows
        return db,cur

    def test_observe_valid_and_tls(self):
        db,cur=self.transport([(1,0,"birth","birth",False)])
        with patch("core.d1_hosted_witness.psycopg2.connect",return_value=db) as connect:
            self.assertEqual(self.w.observe(S),(1,0,"birth",False))
            kw=connect.call_args.kwargs
            self.assertEqual((kw["host"],kw["user"],kw["dbname"],kw["sslmode"]),(_HOST,_ROLE,_DATABASE,"verify-full"))
            self.assertEqual(cur.execute.call_args.args[1],(S,))
            db.close.assert_called_once()

    def test_reserve_exact_true(self):
        for rows,expected in [([(True,)],True), ([(False,)],False), ([(1,)],False), ([],False), ([(True,),(True,)],False)]:
            db,cur=self.transport(rows)
            with patch("core.d1_hosted_witness.psycopg2.connect",return_value=db):
                self.assertIs(self.w.reserve(self.previous,OP),expected)
                self.assertEqual(cur.execute.call_args.args[1],(S,1,0,"birth",OP))

    def test_invalid_role_and_privileges(self):
        for i,bad in [(0,"owner"),(1,"owner"),(2,"wrong"),(3,150000),(4,False),(5,True),(6,True),(7,True),(8,True),(9,True),(10,False),(11,False),(12,False),(13,True),(14,True),(15,True),(16,False),(17,True)]:
            identity=list(IDENTITY);identity[i]=bad
            db,cur=self.transport([(True,)],tuple(identity))
            with patch("core.d1_hosted_witness.psycopg2.connect",return_value=db):
                self.assertFalse(self.w.reserve(self.previous,OP))
                self.assertEqual(cur.execute.call_count,1)

    def test_missing_or_malformed_observe(self):
        for rows in [[],[(1,0,"birth","birth",False)]*2,[(True,0,"birth","birth",False)],[(1,-1,"birth","birth",False)],[(1,0,"bad","birth",False)],[(1,0,"birth","birth",0)]]:
            db,_=self.transport(rows)
            with patch("core.d1_hosted_witness.psycopg2.connect",return_value=db):
                self.assertIsNone(self.w.observe(S))

    def test_ambiguous_commit_no_retry(self):
        db,_=self.transport([(True,)])
        db.__exit__.side_effect=RuntimeError("synthetic commit failure")
        with patch("core.d1_hosted_witness.psycopg2.connect",return_value=db) as connect:
            self.assertFalse(self.w.reserve(self.previous,OP))
            connect.assert_called_once()
            db.close.assert_called_once()

    def test_network_error_no_retry(self):
        with patch("core.d1_hosted_witness.psycopg2.connect",side_effect=RuntimeError("synthetic")) as connect:
            self.assertFalse(self.w.reserve(self.previous,OP))
            connect.assert_called_once()

    def test_invalid_input_no_network(self):
        with patch("core.d1_hosted_witness.psycopg2.connect") as connect:
            self.assertIsNone(self.w.observe("bad"))
            self.assertFalse(self.w.reserve(self.previous,"birth"))
            self.assertFalse(self.w.reserve(SimpleNamespace(subject=S,epoch=True,version=0,operation="birth"),OP))
            self.assertFalse(self.w.reserve(SimpleNamespace(subject=S,epoch=1,version=2**63-1,operation="birth"),OP))
            self.assertFalse(HostedWitness("","/ca").reserve(self.previous,OP))
            connect.assert_not_called()

    def test_no_confirmation_surface_or_secret_repr(self):
        self.assertFalse(hasattr(self.w,"confirm"))
        self.assertNotIn("synthetic-only",repr(self.w))
        self.assertNotIn("/fixture/ca.pem",repr(self.w))

if __name__ == "__main__":
    unittest.main()
