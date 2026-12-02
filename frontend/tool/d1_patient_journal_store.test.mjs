import {test} from 'node:test';
import assert from 'node:assert/strict';
import {prepareJournalRecordTransition} from './d1_patient_journal_store.mjs';

const c={owner:1234,binding:'fixture-binding',operationId:'a'.repeat(64)};
const record={version:1,...c,revision:2,iv:new Uint8Array(12),cipher:new Uint8Array(32)};
const fence={owner:c.owner,operationId:c.operationId,leaseId:'b'.repeat(64),
  serial:1,active:true,revision:2};
const lifecycle={version:1,...c,wrapped:new Uint8Array(40)};
const expected={record,fence,lifecycle};
const next={...record,revision:4,iv:new Uint8Array(12).fill(1),cipher:new Uint8Array(32).fill(2)};
const copy=()=>structuredClone(expected);
const refused=(actual,proposed=next,prior=expected)=>
  assert.throws(()=>prepareJournalRecordTransition(c,prior,actual,proposed),
    /D1_PATIENT_JOURNAL_STORE_REFUSED/);

test('CAS transition binds exact record and lease, preserving prior objects',()=>{
  const actual=copy(),before=structuredClone(actual);
  assert.deepEqual(prepareJournalRecordTransition(c,expected,actual,next),{...fence,revision:4});
  assert.deepEqual(actual,before);
  assert.deepEqual(expected.fence,fence);
  assert.deepEqual(prepareJournalRecordTransition(c,expected,actual,{...next,revision:3}),
    {...fence,revision:3});
});
test('CAS rejects concurrent update, retirement, supersession and lifecycle substitution',()=>{
  for(const modify of [
    a=>a.record.revision++,
    a=>a.record.cipher[0]=9,
    a=>a.record.iv[0]=9,
    a=>a.fence.active=false,
    a=>a.fence.serial++,
    a=>a.fence.leaseId='c'.repeat(64),
    a=>a.fence.owner++,
    a=>a.fence.revision++,
    a=>a.lifecycle.wrapped[0]=9,
    a=>a.lifecycle.owner++,
    a=>a.fence=undefined,
  ]){const a=copy();modify(a);refused(a);}
});
test('CAS rejects rollback and invalid successor metadata before staging',()=>{
  for(const changed of [{revision:1},{revision:2},{revision:0x100000000},
    {owner:2345},{binding:'other'},{operationId:'c'.repeat(64)},
    {version:2},{iv:new Uint8Array(11)},{cipher:new Uint8Array(16)}]){
    refused(copy(),{...next,...changed});
  }
  const inactive=copy();inactive.fence.active=false;
  refused(inactive,next,inactive);
});
