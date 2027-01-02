@TestOn('browser')
library;

import 'package:flutter_test/flutter_test.dart';
import 'package:amina/services/d1_erasure_r2_wire.dart';

const op='00000000-0000-0000-0000-000000000001';
final cap=List.filled(64,'a').join();
Map<String,dynamic> pending()=>{'operation':op,'status':'PENDING','scope':d1R2Scope,
  'status_capability':cap,'backup_disposition':d1R2Backup};
Map<String,dynamic> state(String status)=>{'status':status,'scope':d1R2Scope,
  'backup_disposition':d1R2Backup,'retention_days':30};

void main(){
  test('source gate dormant',()=>expect(kD1R2ErasureUiApproved,isFalse));
  test('prepare exact body',()=>expect(d1R2PrepareBody('test',true),
      {'action':'prepare','password':'test','confirmation':'ERASE_SYNTHETIC_B_ONLY'}));
  test('prepare rejects no confirmation and invalid password',(){
    expect(()=>d1R2PrepareBody('test',false),throwsFormatException);
    expect(()=>d1R2PrepareBody('',true),throwsFormatException);
    expect(()=>d1R2PrepareBody(List.filled(1025,'x').join(),true),throwsFormatException);
  });
  test('pending response exact',(){
    final p=D1R2Pending.parse(pending());expect(p.operation,op);expect(p.capability,cap);
    expect(()=>D1R2Pending.parse({...pending(),'owner':201}),throwsFormatException);
    expect(()=>D1R2Pending.parse({...pending(),'status':'COMPLETED'}),throwsFormatException);
    expect(()=>D1R2Pending.parse({...pending(),'backup_disposition':'ERASED'}),throwsFormatException);
    expect(()=>D1R2Pending.parse({...pending(),'operation':'00000000-0000-0000-0000-000000000000'}),throwsFormatException);
    expect(()=>D1R2Pending.parse({...pending(),'status_capability':'token'}),throwsFormatException);
  });
  test('capability only status body, no bearer or identity',(){
    expect(d1R2StatusBody(op,cap),{'operation':op,'status_capability':cap});
    expect(()=>d1R2StatusBody('x',cap),throwsFormatException);
    expect(()=>d1R2StatusBody(op,cap.toUpperCase()),throwsFormatException);
  });
  test('status strict and bounded truthful backup disposition',(){
    expect(d1R2ParseStatus(state('PENDING')),D1R2Status.pending);
    expect(d1R2ParseStatus(state('REVIEW_REQUIRED')),D1R2Status.reviewRequired);
    expect(d1R2ParseStatus(state('COMPLETED')),D1R2Status.completed);
    // Web JS represents 30 and 30.0 by the same number; the exact numeric
    // 30-day contract is still enforced, including rejection of nonintegers.
    expect(d1R2ParseStatus({...state('COMPLETED'),'retention_days':30.0}),D1R2Status.completed);
    expect(()=>d1R2ParseStatus({...state('COMPLETED'),'retention_days':30.5}),throwsFormatException);
    expect(()=>d1R2ParseStatus({...state('COMPLETED'),'retention_days':31}),throwsFormatException);
    expect(()=>d1R2ParseStatus({...state('COMPLETED'),'backup_disposition':'ERASED'}),throwsFormatException);
    expect(()=>d1R2ParseStatus({...state('PENDING'),'owner':201}),throwsFormatException);
    expect(()=>d1R2ParseStatus(state('PENDING_TERMINAL')),throwsFormatException);
  });
  test('authenticated evidence stage response exact; no terminal POST action',(){
    expect(d1R2ParseEvidenceResponse('custody',{'status':'PENDING_LOCAL','scope':d1R2Scope}),'PENDING_LOCAL');
    expect(d1R2ParseEvidenceResponse('local-disposition',{'status':'PENDING_TERMINAL','scope':d1R2Scope}),'PENDING_TERMINAL');
    expect(()=>d1R2ParseEvidenceResponse('terminal',{'status':'COMPLETED','scope':d1R2Scope}),throwsFormatException);
    expect(()=>d1R2ParseEvidenceResponse('custody',{'status':'PENDING_TERMINAL','scope':d1R2Scope}),throwsFormatException);
  });
}
