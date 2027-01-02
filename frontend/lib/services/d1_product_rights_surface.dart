// Protected Review account metadata and consent rights, independent of a vault.
// No generic API, local persistence, automatic replay or asserted erasure.
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'auth_service.dart';
import 'd1_erasure_r2_wire.dart';
import 'd1_product_erasure_r2_surface.dart';
import '../features/navigation/d2_native_credential_fields.dart';

enum _Right { access, rectify, exportMetadata, withdraw, status }

class D1ProductRightsSurface extends StatefulWidget {
  const D1ProductRightsSurface({super.key,required this.auth,required this.verifiedEmail,
    required this.isCurrent,required this.onExit,this.probeLocalDisposition});
  final AuthService auth;
  final String verifiedEmail;
  final bool Function() isCurrent;
  final Future<void> Function() onExit;
  final Future<Map<String,String>> Function()? probeLocalDisposition;

  @override
  State<D1ProductRightsSurface> createState()=>_RightsState();
}

class _RightsState extends State<D1ProductRightsSurface> {
  static const _origin='https://iamina-review.vercel.app';
  final _client=http.Client();
  final _password=TextEditingController();
  late final TextEditingController _email=TextEditingController(text:widget.verifiedEmail);
  final _nativeFieldsKey=GlobalKey<D2NativeCredentialFieldsState>();
  final _exitFocus=FocusNode(debugLabel:'d1-rights-exit');
  final _submitFocus=FocusNode(debugLabel:'d1-rights-submit');
  final _first=TextEditingController();
  final _last=TextEditingController();
  final _operation=TextEditingController();
  _Right _action=_Right.access;
  Map<String,dynamic>? _result;
  Map<String,String>? _localReadback;
  String? _refusal;
  bool _busy=false,_unknownWrite=false,_withdrawDispatched=false;

  String _t(String fr,String ar,String en)=>switch(Localizations.localeOf(context).languageCode){
    'ar'=>ar,'en'=>en,_=>fr,
  };
  bool get _current=>mounted&&widget.isCurrent()&&
      kD1ProtectedNativeContinuationEnabled&&Uri.base.origin==_origin;
  String _path(_Right a)=>switch(a){
    _Right.access=>'access',_Right.rectify=>'rectify-names',
    _Right.exportMetadata=>'export-metadata',_Right.withdraw=>'withdraw-consent',_Right.status=>'status',
  };
  String _label(_Right a)=>switch(a){
    _Right.access=>_t('Accéder aux métadonnées','عرض بيانات الحساب','View account metadata'),
    _Right.rectify=>_t('Rectifier le nom','تصحيح الاسم','Correct names'),
    _Right.exportMetadata=>_t('Exporter les métadonnées','تصدير بيانات الحساب','Export account metadata'),
    _Right.withdraw=>_t('Retirer le consentement','سحب الموافقة','Withdraw consent'),
    _Right.status=>_t('Suivre une opération','متابعة العملية','Check operation status'),
  };
  bool _keys(Map<String,dynamic> v,Set<String> keys)=>
      v.length==keys.length&&v.keys.every(keys.contains);
  bool _metadata(dynamic data)=>data is Map<String,dynamic>&&
      _keys(data,{'email','first_name','last_name','created_at'})&&
      data.values.every((v)=>v is String);
  bool _uuid(dynamic s)=>s is String&&RegExp(r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$').hasMatch(s);
  bool _valid(_Right a,Map<String,dynamic> v){
    if(v['scope']!='PROTECTED_DEV')return false;
    if(a==_Right.access||a==_Right.rectify){
      return _keys(v,{'scope','data'})&&_metadata(v['data']);
    }
    if(a==_Right.exportMetadata){
      return _keys(v,{'scope','coverage','full_export','vault','data'})&&
        v['coverage']=='SERVER_ACCOUNT_METADATA_ONLY'&&v['full_export']==false&&
        v['vault']=='NOT_INCLUDED'&&_metadata(v['data']);
    }
    return _keys(v,{'operation_id','scope','purpose','status','revision','account_erased','local_vault_changed'})&&
      _uuid(v['operation_id'])&&
      (v['purpose']=='WITHDRAW_CONSENT'||(a==_Right.status&&v['purpose']=='ERASE_ACCOUNT'&&v['status']!='COMPLETED'))&&
      const {'PENDING','INCOMPLETE','REVIEW_REQUIRED','COMPLETED'}.contains(v['status'])&&
      v['revision'] is int&&(v['revision'] as int)>=0&&
      v['account_erased']==false&&v['local_vault_changed']==false;
  }
  bool _explicitRefusal(int status,Map<String,dynamic> v)=>const {400,401,403,404,409,422,429,503}.contains(status)&&
    _keys(v,{'code','detail'})&&v['code'] is String&&
    RegExp(r'^[A-Z_]{1,80}$').hasMatch(v['code'] as String)&&
    v['detail']=='Rights operation unavailable or refused.';

  Future<void> _submit() async {
    if(!_current||_busy)return;
    final action=_action;
    final write=action==_Right.rectify||action==_Right.withdraw;
    if((write&&_unknownWrite)||(action==_Right.withdraw&&_withdrawDispatched))return;
    final body=<String,dynamic>{};
    if(action==_Right.status){
      final id=_operation.text.trim();
      if(!_uuid(id))return;
      body['operation_id']=id;
    }else{
      // Reuse the actual browser-native login controls. Autofill selection
      // never changes authenticated owner or supplies a request email.
      if(_nativeFieldsKey.currentState?.syncBeforeSubmit()!=true)return;
      if(_email.text!=widget.verifiedEmail){
        _password.clear();_email.text=widget.verifiedEmail;
        setState(()=>_refusal='RIGHTS_REAUTH_ACCOUNT_MISMATCH');return;
      }
      final password=_password.text;
      if(password.isEmpty||password.runes.length>1024)return;
      body['password']=password;
      if(action==_Right.rectify){
        body['first_name']=_first.text;
        body['last_name']=_last.text;
      }
    }
    final bytes=utf8.encode(jsonEncode(body));
    body.clear();
    _password.clear();
    if(bytes.isEmpty||bytes.length>4096)return;
    setState((){_busy=true;_result=null;_refusal=null;});
    var dispatched=false;
    try{
      final token=await widget.auth.getProtectedProductNativeBearer();
      if(!_current||token==null||token.length>4096||
          !RegExp(r'^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$').hasMatch(token)){
        throw StateError('rights identity unavailable');
      }
      final request=http.Request('POST',Uri.parse('$_origin/api/v1/account/rights/${_path(action)}'))
        ..followRedirects=false
        ..headers.addAll({'Accept':'application/json','Content-Type':'application/json','Authorization':'Bearer $token'})
        ..bodyBytes=bytes;
      dispatched=true;
      if(action==_Right.withdraw)_withdrawDispatched=true;
      final response=await _client.send(request).timeout(const Duration(seconds:25));
      final raw=<int>[];
      await for(final chunk in response.stream.timeout(const Duration(seconds:25))){
        if(raw.length+chunk.length>4096)throw StateError('rights response too large');
        raw.addAll(chunk);
      }
      if(!_current)return;
      final decoded=jsonDecode(utf8.decode(raw));
      if(decoded is! Map<String,dynamic>)throw StateError('rights response invalid');
      if(response.statusCode!=200){
        if(!_explicitRefusal(response.statusCode,decoded))throw StateError('rights response unverified');
        // A refusal is not proof that a write had no effect. Never repeat it
        // automatically; require review/status, not another state-changing POST.
        if(write)_unknownWrite=true;
        setState(()=>_refusal=decoded['code'] as String);
        return;
      }
      if(!_valid(action,decoded))throw StateError('rights response invalid');
      if(action==_Right.status&&decoded['operation_id']!=_operation.text.trim()){
        throw StateError('rights operation changed');
      }
      if(action==_Right.withdraw)_operation.text=decoded['operation_id'] as String;
      if(action==_Right.rectify){_first.clear();_last.clear();}
      setState(()=>_result=decoded);
    }catch(_){
      if(_current){
        if(dispatched&&write)_unknownWrite=true;
        setState(()=>_refusal='RIGHTS_OUTCOME_UNVERIFIED');
      }
    }finally{
      if(_current)setState(()=>_busy=false);
    }
  }

  Widget _resultView(Map<String,dynamic> v){
    if(v['data'] is Map<String,dynamic>){
      final d=v['data'] as Map<String,dynamic>;
      return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        if(v['coverage']=='SERVER_ACCOUNT_METADATA_ONLY')
          Text(_t('Export des seules métadonnées du compte. Coffre local non inclus.','تصدير بيانات الحساب فقط. الخزنة المحلية غير مشمولة.','Server account metadata only. Local vault not included.')),
        SelectableText((const JsonEncoder.withIndent('  ')).convert(d)),
      ]);
    }
    final completed=v['status']=='COMPLETED'&&v['purpose']=='WITHDRAW_CONSENT';
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text(completed?_t('Retrait du consentement serveur confirmé','تم تأكيد سحب موافقة الخادم','Server consent withdrawal confirmed'):
        _t('Opération non confirmée comme terminée','لم يتم تأكيد اكتمال العملية','Operation not confirmed complete')),
      SelectableText('${v['operation_id']} — ${v['status']} (r${v['revision']})'),
      Text(_t('Compte non effacé. Coffre local inchangé.','لم يُحذف الحساب. الخزنة المحلية لم تتغير.','Account not erased. Local vault unchanged.')),
    ]);
  }
  Future<void> _probeLocalDisposition() async {
    final probe=widget.probeLocalDisposition;
    if(!_current||_busy||widget.auth.boundNativeAccountId!=201||probe==null)return;
    _password.clear();
    setState((){_busy=true;_localReadback=null;});
    try{
      final value=await probe();
      if(_current&&widget.auth.boundNativeAccountId==201&&mounted){
        setState(()=>_localReadback=value);
      }
    }catch(_){if(_current&&mounted)setState(()=>_localReadback={
      'version':'F13_LOCAL_READBACK_R1','journal':'UNKNOWN','lifecycle':'UNKNOWN',
      'witness':'UNKNOWN','marker':'UNKNOWN','fence':'UNKNOWN','counter':'UNKNOWN','metadata':'UNKNOWN'});}
    finally{if(mounted)setState(()=>_busy=false);}
  }
  @override
  Widget build(BuildContext context){
    final current=_current,result=_result;
    final write=_action==_Right.rectify||_action==_Right.withdraw;
    return Scaffold(appBar:AppBar(title:Text(_t('Droits du compte','حقوق الحساب','Account rights')),
      actions:[TextButton(focusNode:_exitFocus,onPressed:()=>widget.onExit(),child:Text(_t('Déconnexion','تسجيل الخروج','Sign out')))]),
      body:SafeArea(child:ListView(padding:const EdgeInsets.all(24),children:[
        Text(_t('Review protégé. Aucun accès au coffre clinique.','مراجعة محمية. لا وصول إلى الخزنة الطبية.','Protected Review. No clinical vault access.')),
        const SizedBox(height:12),
        DropdownButton<_Right>(value:_action,isExpanded:true,
          items:_Right.values.map((a)=>DropdownMenuItem(value:a,child:Text(_label(a)))).toList(),
          onChanged:!current||_busy?null:(a){if(a!=null)setState((){_action=a;_result=null;_refusal=null;_password.clear();_email.text=widget.verifiedEmail;});}),
        if(_action==_Right.status)
          TextField(controller:_operation,enabled:current&&!_busy,decoration:InputDecoration(labelText:_t('Identifiant de l’opération','معرّف العملية','Operation ID'))),
        if(_action!=_Right.status)
          D2NativeCredentialFields(key:_nativeFieldsKey,email:_email,password:_password,
            emailLabel:_t('Compte connecté','الحساب المتصل','Signed-in account'),
            passwordLabel:_t('Confirmer le mot de passe','تأكيد كلمة المرور','Confirm password'),
            enabled:current&&!_busy,register:false,onSubmit:_submit,
            beforeFocus:_exitFocus,afterFocus:_submitFocus),
        if(_action==_Right.rectify)...[
          TextField(controller:_first,enabled:current&&!_busy,maxLength:150,decoration:InputDecoration(labelText:_t('Prénom','الاسم الأول','First name'))),
          TextField(controller:_last,enabled:current&&!_busy,maxLength:150,decoration:InputDecoration(labelText:_t('Nom','اسم العائلة','Last name'))),
        ],
        if(_action==_Right.withdraw)
          Text(_t('Retirer les consentements et autorisations média serveur. Aucun effacement du compte ou du coffre.','سحب موافقات الخادم وتصاريح الوسائط. دون حذف الحساب أو الخزنة.','Withdraw server consent and media grants. No account or vault deletion.')),
        const SizedBox(height:12),
        FilledButton(focusNode:_submitFocus,onPressed:!current||_busy||(write&&_unknownWrite)||(_action==_Right.withdraw&&_withdrawDispatched)?null:_submit,
          child:Text(_label(_action))),
        if(_unknownWrite)
          Text(_t('Résultat d’écriture à vérifier. Ne relancez pas cette opération.','نتيجة الكتابة بحاجة للتحقق. لا تكرر العملية.','Write outcome needs review. Do not repeat this operation.')),
        if(_refusal!=null)Text(_t('Opération refusée ou non vérifiée.','العملية مرفوضة أو غير مؤكدة.','Operation refused or unverified.')),
        if(result!=null)_resultView(result),
        const SizedBox(height:24),
        if(kD1R2ErasureUiApproved&&_current&&widget.auth.boundNativeAccountId==201&&widget.probeLocalDisposition!=null)...[
          OutlinedButton(onPressed:_busy?null:_probeLocalDisposition,
            child:Text(_t('Vérifier l’état local B — lecture seule','التحقق من حالة B المحلية — قراءة فقط','Check local B state — read only'))),
          if(_localReadback!=null)...[
            Text(_t('Diagnostic non secret, aucune suppression ni recréation. Un résultat inconnu ne prouve pas une absence.',
              'تشخيص غير سري، دون حذف أو إعادة إنشاء. النتيجة المجهولة لا تثبت الغياب.',
              'Non-secret diagnostic, no deletion or recreation. An unknown result does not prove absence.')),
            for(final key in const ['version','marker','witness','journal','lifecycle','fence','counter','metadata'])
              SelectableText('$key: ${_localReadback![key]}'),
          ],
        ],
        if(kD1R2ErasureUiApproved&&_current&&widget.auth.boundNativeAccountId==201&&!_unknownWrite)
          ...[
            OutlinedButton(onPressed:_busy?null:() async {
              if(!_current||widget.auth.boundNativeAccountId!=201)return;
              await Navigator.of(context).push<void>(MaterialPageRoute(builder:(_)=>
                D1R2PrepareSurface(auth:widget.auth,verifiedEmail:widget.verifiedEmail,
                  isCurrent:()=>_current&&widget.auth.boundNativeAccountId==201)));
            },child:Text(_t('Préparer une demande d’effacement test B','تجهيز طلب حذف الاختبار B','Prepare test B erasure request'))),
            OutlinedButton(onPressed:_busy?null:() async {
              if(!_current||widget.auth.boundNativeAccountId!=201)return;
              await Navigator.of(context).push<void>(MaterialPageRoute(builder:(_)=>
                D1R2EvidenceSurface(auth:widget.auth,verifiedEmail:widget.verifiedEmail,
                  isCurrent:()=>_current&&widget.auth.boundNativeAccountId==201)));
            },child:Text(_t('Vérifier une preuve signée','التحقق من إثبات موقّع','Verify signed evidence'))),
          ]
        else
          Text(_t('Effacement indisponible : règles de conservation et preuves du fournisseur non validées.','الحذف غير متاح: قواعد الاحتفاظ وأدلة المزود غير معتمدة.','Erasure unavailable: retention rules and provider evidence not approved.')),
      ])));
  }
  @override
  void dispose(){
    _client.close();
    _password.clear();_email.clear();
    _password.dispose();_email.dispose();_first.dispose();_last.dispose();_operation.dispose();
    _exitFocus.dispose();_submitFocus.dispose();
    _result=null;
    super.dispose();
  }
}
