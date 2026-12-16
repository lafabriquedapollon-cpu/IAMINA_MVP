"""Isolated PG16 regression for the actual D5 exact read module."""
import os, sys, json, hashlib, pathlib
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch
from django.core import signing
from django.test.utils import CaptureQueriesContext
assert os.environ.get('GITHUB_ACTIONS')=='true'
assert os.environ.get('DATABASE_URL')=='postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_12_ci'
assert os.environ.get('IAMINA_D1_HTTP_MODE')=='quarantine' and not os.environ.get('VERCEL')
assert not pathlib.Path('.env').exists()
import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection, transaction, IntegrityError
from django.utils import timezone
from django.test import Client
from core.native_auth import issue_native_token, verify_native_token, revoke_native_tokens, NativeTokenError
from diabetes.models import LogEntry
from diabetes.services.d5_dev_snapshot import save_dev_snapshot
from diabetes.services.d5_dev_exact_read import read_dev_exact_glucose, _render_validated_row
from diabetes.services.clinical.whole_app_context_decision import resolve_whole_app_context
from core.contracts.advice_decision import AdviceDecision, AdviceAuthorityLevel, AdviceDisposition
from core.contracts.advice_resolution import AdviceResolution
from core.contracts.capabilities import Capability
from core.contracts.narration_envelope import NarrationFact, FactEgressPolicy
from companion.narration_envelope import build_shadow_envelope, verify_and_reinject_protected_narration
assert connection.vendor=='postgresql' and connection.settings_dict['HOST']=='127.0.0.1'
assert connection.settings_dict['NAME']=='iamina_d5_12_ci' and 160000<=connection.pg_version<170000
assert not User.objects.exists() and not LogEntry.objects.exists()
a,b=User.objects.create_user(username='synthetic-a'),User.objects.create_user(username='synthetic-b')
ta,tb=issue_native_token(a),issue_native_token(b)
def payload(value,unit,hour):
    when=(timezone.localtime()-timezone.timedelta(days=1)).replace(hour=hour,minute=15,second=0,microsecond=0)
    return {'envelope':{'version':'v1','client_uuid':str(uuid4()),'original_value':value,'original_unit':unit,
        'provenance':'user_entered','conversion_policy':'glucose-molar-mass-v1'},
        'context':{'logged_at':when.isoformat(),'glycemic_context':'','meal_type':'','meal_description':'','meal_items':[],'meal_portions':[]}}
fixtures=[(a,payload('7.83','mmol/L',20),'141.0620697'),(a,payload('126.53','mg/dL',19),'126.53'),(b,payload('299','mg/dL',20),'299')]
for user,p,expected in fixtures:
    result,created=save_dev_snapshot(user,p)
    assert created and Decimal(result['canonical_exact'])==Decimal(expected)
legacy=LogEntry.objects.create(patient=a,blood_sugar=Decimal('100'),client_uuid=uuid4())
ids=[p['envelope']['client_uuid'] for _,p,_ in fixtures]
labels={lang:json.loads(pathlib.Path('frontend/lib/l10n/app_'+lang+'.arb').read_text(encoding='utf-8'))['glucose'] for lang in ('fr','en','ar')}
# Import the actual new module, not a duplicate implementation.
def read_resolution(token,uid,lang):
    with CaptureQueriesContext(connection) as queries:
        result=read_dev_exact_glucose(token,uid,lang)
    assert queries.captured_queries and all(q['sql'].lstrip().upper().startswith('SELECT') for q in queries.captured_queries)
    resolution,fact=result.resolution,result.fact
    literal,provenance=fact.rendered_value,fact.provenance_ref
    env=build_shadow_envelope(resolution,language=lang,facts=(fact,))
    assert literal not in repr(env.provider_view()) and provenance not in repr(env.provider_view())
    body=build_shadow_envelope(resolution,language=lang)
    assert provenance not in repr(body.provider_view()) and resolution.reply not in repr(body.provider_view())
    return verify_and_reinject_protected_narration(body.protected_body_token,body),resolution
def snapshot():
    return list(LogEntry.objects.order_by('pk').values('pk','patient_id','blood_sugar','client_uuid','glucose_quantity_evidence','source'))
before=snapshot()
positives=0
for token,uid,value,unit in [(ta,ids[0],'7.83','mmol/L'),(ta,ids[1],'126.53','mg/dL'),(tb,ids[2],'299','mg/dL')]:
    for lang in labels:
        text,res=read_resolution(token,uid,lang)
        assert text==labels[lang]+': '+value+' '+unit+'.'
        assert res.decision.evidence_refs[0].startswith('d5-v1:'+uid+':')
        positives+=1
        print('D5_READ_CASE '+json.dumps({'locale':lang,'text':text,'protected':True,'owner_bound':True},ensure_ascii=True))
def rejected(fn):
    try: fn()
    except (ValueError,NativeTokenError): return
    raise AssertionError('invalid read admitted')
rejected(lambda: read_resolution(tb,ids[0],'fr'))
rejected(lambda: read_resolution(ta,ids[2],'fr'))
rejected(lambda: read_resolution(ta,str(uuid4()),'fr'))
rejected(lambda: read_resolution(ta,ids[0],'unknown'))
rejected(lambda: read_resolution('bad-token',ids[0],'fr'))
# Legacy row with a UUID cannot acquire original provenance by inference.
rejected(lambda: read_resolution(ta,str(legacy.client_uuid),'fr'))
# SQL guard is expected to reject writes; do not bypass or disable it.
sql_rejected=0
reader_rejected=0
for field,value in [('blood_sugar',Decimal('155')),('glucose_quantity_evidence',None)]:
    try:
        with transaction.atomic():
            LogEntry.objects.filter(client_uuid=ids[0]).update(**{field:value})
            raise AssertionError('immutable write accepted')
    except IntegrityError as exc:
        assert getattr(exc.__cause__,'pgcode',None)=='23514' and 'bound glucose is immutable' in str(exc)
        sql_rejected+=1
        print('D5_SQL_REJECTION '+field,flush=True)
    # Simulate corrupted readback in memory only, with the same validator used by read_resolution.
    row=LogEntry.objects.get(client_uuid=ids[0])
    setattr(row,field,value)
    rejected(lambda: _render_validated_row(row,a.pk,'fr'))
    reader_rejected+=1
    print('D5_READER_REJECTION '+field,flush=True)
assert sql_rejected==2 and reader_rejected==2
# Additional fail-closed checks for the new module boundary.
extra=0
for uid in [None,ids[0].upper(),ids[0].replace('-','')]:
    rejected(lambda: read_resolution(ta,uid,'fr'))
    extra+=1
legacy_token='iamina.'+signing.TimestampSigner(salt='iamina.native-auth.v1').sign_object({'uid':a.pk,'v':0})
rejected(lambda: read_resolution(legacy_token,ids[0],'fr'))
extra+=1
row=LogEntry.objects.get(client_uuid=ids[0])
rejected(lambda: _render_validated_row(row,b.pk,'fr'))
extra+=1
row.source='demo'
rejected(lambda: _render_validated_row(row,a.pk,'fr'))
extra+=1
for key,value in [('GITHUB_ACTIONS','false'),('IAMINA_D1_HTTP_MODE',''),('VERCEL','1'),('DATABASE_URL','')]:
    with patch.dict(os.environ,{key:value}):
        with CaptureQueriesContext(connection) as queries:
            try: read_dev_exact_glucose(ta,ids[0],'fr')
            except RuntimeError as exc: assert str(exc)=='isolated DEV required'
            else: raise AssertionError('non-lab read admitted')
        assert not queries.captured_queries
    extra+=1
assert extra==10
# Baseline route is already deterministic, but renders canonical rounded data, not the v1 source.
old=resolve_whole_app_context(a.pk,'Quelle était ma glycémie hier à 20h ?',language='fr')
assert old is not None and '141.1 mg/dL' in old.reply and '7.83 mmol/L' not in old.reply
assert old.decision.evidence_refs==('product.patient-owned-persisted-data.v1',)
assert snapshot()==before
revoke_native_tokens(a)
rejected(lambda: read_resolution(ta,ids[0],'fr'))
assert Client().post('/api/v1/logs',data='{}',content_type='application/json').status_code==503
assert snapshot()==before and len(before)==4
print('D5_READ_SUMMARY '+json.dumps({'positive':positives,'negative_rejected':9,'extra_boundary_rejected':extra,'sql_mutation_rejected':sql_rejected,'legacy_counterexample':True,'log_readback_unchanged':True,'product_route_quarantine':True,'native_review':'PENDING','qualification_eligible':False,'inference_api_spend_usd':0}),flush=True)
