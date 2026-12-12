"""Unit tests for independent confirmation contract, no real credentials/network."""
import unittest
from unittest.mock import Mock, patch, MagicMock
from core.d1_hosted_confirmer import HostedConfirmer, _identity, _SOURCE_ROLE, _CONFIRM_ROLE

S="a"*32
O="logout:"+"b"*32
R=(S,1,2,O)
P=(1,2,O,True)
C=(1,2,O,False)

class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.anchor=Mock()
        self.anchor.read_state.return_value=(1,False)
        self.w=HostedConfirmer("synthetic-source","synthetic-witness","/fixture/ca",self.anchor)

    def test_confirm_and_recheck(self):
        with patch.object(HostedConfirmer,"_source",return_value=R) as source, patch.object(HostedConfirmer,"_observe",side_effect=[P,C]), patch.object(HostedConfirmer,"_query",return_value=(True,)) as query:
            self.assertTrue(self.w.confirm_committed(*R))
            self.assertEqual(source.call_count,2)
            query.assert_called_once_with(False,"SELECT e16_w.confirm(%s,%s,%s,%s)",R)

    def test_already_confirmed_no_mutation(self):
        with patch.object(HostedConfirmer,"_source",return_value=R),patch.object(HostedConfirmer,"_observe",return_value=C),patch.object(HostedConfirmer,"_query") as query:
            self.assertTrue(self.w.confirm_committed(*R))
            query.assert_not_called()

    def test_anchor_hold_missing_or_malformed(self):
        for state in [(1,True),(2,False),None,(True,False),(1,0)]:
            self.anchor.read_state.return_value=state
            with patch.object(HostedConfirmer,"_source") as source:
                self.assertFalse(self.w.confirm_committed(*R))
                source.assert_not_called()

    def test_divergence_or_no_receipt(self):
        for receipt in [None,(S,1,1,O),(S,True,2,O)]:
            with patch.object(HostedConfirmer,"_source",return_value=receipt),patch.object(HostedConfirmer,"_query") as query:
                self.assertFalse(self.w.confirm_committed(*R))
                query.assert_not_called()

    def test_wrong_witness_or_lost_ack(self):
        for ack in [None,(False,),(1,)]:
            with patch.object(HostedConfirmer,"_source",return_value=R),patch.object(HostedConfirmer,"_observe",return_value=P),patch.object(HostedConfirmer,"_query",return_value=ack) as query:
                self.assertFalse(self.w.confirm_committed(*R))
                query.assert_called_once()
        with patch.object(HostedConfirmer,"_source",return_value=R),patch.object(HostedConfirmer,"_observe",return_value=(1,3,O,True)),patch.object(HostedConfirmer,"_query") as query:
            self.assertFalse(self.w.confirm_committed(*R))
            query.assert_not_called()

    def test_hold_or_source_change_after_confirmation(self):
        self.anchor.read_state.side_effect=[(1,False),(1,False),(2,True)]
        with patch.object(HostedConfirmer,"_source",return_value=R),patch.object(HostedConfirmer,"_observe",return_value=P),patch.object(HostedConfirmer,"_query",return_value=(True,)):
            self.assertFalse(self.w.confirm_committed(*R))
        self.anchor.read_state.side_effect=None
        with patch.object(HostedConfirmer,"_source",side_effect=[R,None]),patch.object(HostedConfirmer,"_observe",return_value=P),patch.object(HostedConfirmer,"_query",return_value=(True,)):
            self.assertFalse(self.w.confirm_committed(*R))

    def test_identity_and_no_secret_repr(self):
        common=(True,False,False,False,False,False,True)
        src=(_SOURCE_ROLE,_SOURCE_ROLE,"neondb",160016)+common+(True,True,False,False,False)
        wit=(_CONFIRM_ROLE,_CONFIRM_ROLE,"iamina_witness",160016)+common+(True,True,True,False,False,False,False)
        for row,role,db,source in [(src,_SOURCE_ROLE,"neondb",True),(wit,_CONFIRM_ROLE,"iamina_witness",False)]:
            self.assertTrue(_identity(row,role,db,source))
            for i in range(4,len(row)):
                bad=list(row);bad[i]=not bad[i]
                self.assertFalse(_identity(tuple(bad),role,db,source))
        self.assertNotIn("synthetic",repr(self.w))
        self.assertFalse(hasattr(self.w,"reserve"))

    def test_source_tls_readonly_and_commit_failure(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(_SOURCE_ROLE,_SOURCE_ROLE,"neondb",160016,True,False,False,False,False,False,True,True,True,False,False,False)
        cur.fetchmany.return_value=[R]
        with patch("core.d1_hosted_confirmer.psycopg2.connect",return_value=db) as connect:
            self.assertEqual(self.w._source(S),R)
            self.assertEqual(connect.call_args.kwargs["sslmode"],"verify-full")
            db.set_session.assert_called_once_with(readonly=True)
            db.__exit__.side_effect=RuntimeError("commit failure")
            self.assertIsNone(self.w._source(S))

if __name__=="__main__":
    unittest.main()
