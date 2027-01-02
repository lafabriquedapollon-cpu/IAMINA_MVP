// R2 UI source-only, hard closed. No persistence, clipboard, evidence minting,
// automatic repeat, terminal dispatch or local deletion trigger.
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'auth_service.dart';
import 'd1_erasure_r2_wire.dart';
import '../features/navigation/d2_native_credential_fields.dart';

class D1R2Transport {
  final http.Client _client=http.Client();
  void dispose()=>_client.close();

  bool _origin()=>kD1R2ErasureUiApproved&&
      Uri.base.origin==d1R2Origin&&Uri.base.userInfo.isEmpty;

  Future<Map<String,dynamic>> _post(String path,Map<String,dynamic> body,
      {String? bearer,required bool Function() current}) async {
    if(!_origin()||!current()||
        !{d1R2ErasePath,d1R2StatusPath,d1R2EvidencePath}.contains(path)||
        (path==d1R2StatusPath)!=(bearer==null)){
      body.clear();throw const FormatException('R2_WIRE_REFUSED');
    }
    if(bearer!=null&&(bearer.length>4096||
        !RegExp(r'^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$').hasMatch(bearer))){
      body.clear();throw const FormatException('R2_WIRE_REFUSED');
    }
    final bytes=utf8.encode(jsonEncode(body));
    body.clear();
    if(bytes.isEmpty||bytes.length>4096)throw const FormatException('R2_WIRE_REFUSED');
    final request=http.Request('POST',Uri.parse('$d1R2Origin$path'))
      ..followRedirects=false
      ..headers.addAll({'Accept':'application/json','Content-Type':'application/json',
        if(bearer!=null)'Authorization':'Bearer $bearer'})
      ..bodyBytes=bytes;
    // Fixed same-origin path. Browser may include Vercel SSO cookie;
    // exact protected relay strips cookies and must not forward a status bearer.
    final response=await _client.send(request).timeout(const Duration(seconds:25));
    final raw=<int>[];
    await for(final chunk in response.stream.timeout(const Duration(seconds:25))){
      if(raw.length+chunk.length>4096)throw const FormatException('R2_WIRE_REFUSED');
      raw.addAll(chunk);
    }
    if(!current()||response.statusCode!=200||
        response.headers['content-type']?.split(';').first!='application/json'){
      throw const FormatException('R2_WIRE_REFUSED');
    }
    final decoded=jsonDecode(utf8.decode(raw));
    if(decoded is! Map<String,dynamic>)throw const FormatException('R2_WIRE_REFUSED');
    return decoded;
  }
  Future<String> _bBearer(AuthService auth,bool Function() current) async {
    if(!_origin()||!current()||auth.boundNativeAccountId!=201){
      throw const FormatException('R2_WIRE_REFUSED');
    }
    final token=await auth.getProtectedProductNativeBearer();
    if(token==null||!current()||auth.boundNativeAccountId!=201)throw const FormatException('R2_WIRE_REFUSED');
    return token;
  }
  Future<D1R2Pending> prepare(AuthService auth,String password,bool confirmed,
      bool Function() current) async {
    final token=await _bBearer(auth,current);
    return D1R2Pending.parse(await _post(d1R2ErasePath,
      d1R2PrepareBody(password,confirmed),bearer:token,current:current));
  }
  // Retrieval reads an already-signed operator envelope, never an issuer.
  Future<D1R2TrustedEvidence> retrieveEvidence(AuthService auth,String password,
      String operation,String kind,bool Function() current,{String? expectedSource}) async {
    final token=await _bBearer(auth,current);
    final envelope=await _post(d1R2EvidencePath,d1R2EvidenceReadBody(password,operation,kind),
      bearer:token,current:()=>current()&&auth.boundNativeAccountId==201);
    return D1R2TrustedEvidence.verify(envelope,operation,kind,
      ()=>current()&&auth.boundNativeAccountId==201,expectedSource:expectedSource);
  }
  // Exact authenticated evidence seam, only a verified signed packet may
  // provide the reference. Never accept a manual UUID or local success bool.
  Future<String> submitTrustedEvidence(AuthService auth,String password,
      D1R2TrustedEvidence receipt,bool Function() current) async {
    final token=await _bBearer(auth,current);
    final response=await _post(d1R2ErasePath,d1R2EvidenceBody(password,receipt),
      bearer:token,current:()=>current()&&receipt.current&&auth.boundNativeAccountId==201);
    return d1R2ParseEvidenceResponse(receipt.action,response);
  }
  Future<D1R2Status> readStatus(String operation,String capability,bool Function() current) async =>
      d1R2ParseStatus(await _post(d1R2StatusPath,d1R2StatusBody(operation,capability),current:current));
}

class D1R2PrepareSurface extends StatefulWidget {
  const D1R2PrepareSurface({super.key,required this.auth,required this.verifiedEmail,
    required this.isCurrent});
  final AuthService auth;
  final String verifiedEmail;
  final bool Function() isCurrent;
  @override
  State<D1R2PrepareSurface> createState()=>_PrepareState();
}

class _PrepareState extends State<D1R2PrepareSurface> with WidgetsBindingObserver {
  final _transport=D1R2Transport();
  final _password=TextEditingController();
  late final _email=TextEditingController(text:widget.verifiedEmail);
  final _fields=GlobalKey<D2NativeCredentialFieldsState>();
  final _before=FocusNode(),_after=FocusNode();
  bool _busy=false,_confirmed=false,_dispatched=false,_unknown=false,_inactive=false;
  D1R2Pending? _pending;
  String _t(String fr,String ar,String en)=>switch(Localizations.localeOf(context).languageCode){
    'ar'=>ar,'en'=>en,_=>fr,
  };
  bool get _current=>mounted&&!_inactive&&kD1R2ErasureUiApproved&&
    widget.isCurrent()&&widget.auth.boundNativeAccountId==201&&Uri.base.origin==d1R2Origin;
  @override
  void initState(){super.initState();WidgetsBinding.instance.addObserver(this);}
  @override
  void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.resumed)return;
    // Never keep a capability in UI after lifecycle loss. Owner must retain it
    // securely before leaving; ambiguous committed prepare is not repeated.
    _inactive=true;_password.clear();_pending=null;
    if(mounted)setState(()=>_unknown=_dispatched);
  }
  Future<void> _prepare() async {
    if(!_current||_busy||!_confirmed||_dispatched||
        _fields.currentState?.syncBeforeSubmit()!=true)return;
    if(_email.text!=widget.verifiedEmail||!d1R2Password(_password.text)){
      _password.clear();return;
    }
    final password=_password.text;
    _password.clear();
    setState((){_busy=true;_dispatched=true;});
    try{
      final result=await _transport.prepare(widget.auth,password,_confirmed,()=>_current);
      if(_current)setState(()=>_pending=result);
    }catch(_){if(mounted)setState(()=>_unknown=true);}
    finally{if(mounted)setState(()=>_busy=false);}
  }
  @override
  Widget build(BuildContext context){
    final result=_pending;
    return Scaffold(appBar:AppBar(title:Text(_t('Demande d’effacement test B','طلب حذف حساب الاختبار B','Test B erasure request'))),
      body:SafeArea(child:ListView(padding:const EdgeInsets.all(24),children:[
        Text(_t('Compte fictif B uniquement. Cette demande ne lance aucun effacement. Une autorisation terminale distincte sera nécessaire.',
          'حساب الاختبار B فقط. لا ينفذ هذا الطلب أي حذف. يلزم إذن نهائي مستقل.',
          'Synthetic B only. This request does not erase anything. Separate terminal authorization is required.')),
        Text(_t('Les sauvegardes de récupération sont conservées hors restauration. Preuve minimale conservée 30 jours.',
          'تُحتفظ نسخ الاستعادة دون استرجاع. يُحتفظ بأدنى إثبات 30 يوماً.',
          'Recovery backups retained without restore. Minimal evidence retained for 30 days.')),
        if(!_dispatched)...[
          TextButton(focusNode:_before,onPressed:_busy?null:()=>Navigator.of(context).pop(),
            child:Text(_t('Annuler','إلغاء','Cancel'))),
          CheckboxListTile(value:_confirmed,onChanged:_current&&!_busy?(v)=>setState(()=>_confirmed=v==true):null,
            title:Text(_t('Je demande seulement la préparation B','أطلب تجهيز B فقط','Prepare B request only'))),
          D2NativeCredentialFields(key:_fields,email:_email,password:_password,
            emailLabel:_t('Compte connecté','الحساب المتصل','Signed-in account'),
            passwordLabel:_t('Confirmer le mot de passe','تأكيد كلمة المرور','Confirm password'),
            enabled:_current&&!_busy,register:false,onSubmit:_prepare,beforeFocus:_before,afterFocus:_after),
          FilledButton(focusNode:_after,onPressed:_current&&_confirmed&&!_busy?_prepare:null,
            child:Text(_t('Préparer la demande','تجهيز الطلب','Prepare request'))),
        ],
        if(_busy)const LinearProgressIndicator(),
        if(_unknown)Text(_t('Résultat à vérifier. Ne recommencez pas la demande.',
          'النتيجة بحاجة للتحقق. لا تكرر الطلب.','Result needs review. Do not repeat the request.')),
        if(result!=null)...[
          Text(_t('Demande en attente. Aucun effacement confirmé.',
            'الطلب قيد الانتظار. لم يتم تأكيد أي حذف.','Request pending. No erasure confirmed.')),
          Text(_t('Conservez ces deux éléments dans un endroit privé et sûr avant de quitter. Ne les transmettez pas. Le code ne sera pas réaffiché.',
            'احتفظ بهذين العنصرين في مكان خاص وآمن قبل المغادرة. لا تشاركهما. لن يُعرض الرمز مجدداً.',
            'Keep both values in a private secure place before leaving. Do not share them. The code will not be shown again.')),
          SelectableText(result.operation),
          SelectableText(result.capability),
          Text(_t('Vérifiez ensuite le suivi dans un autre contexte sécurisé. Une preuve de possession indépendante est requise avant toute suppression locale.',
            'تحقق بعد ذلك من المتابعة في سياق آمن آخر. يلزم إثبات حيازة مستقل قبل أي حذف محلي.',
            'Next check status in another secure context. Independent proof of possession is required before any local deletion.')),
        ],
      ])));
  }
  @override
  void dispose(){
    WidgetsBinding.instance.removeObserver(this);
    _transport.dispose();_pending=null;
    _password.clear();_email.clear();_password.dispose();_email.dispose();
    _before.dispose();_after.dispose();super.dispose();
  }
}



// Operator evidence step after a verified status possession or actual local
// B disposition. Operation ID is public lookup only, never evidence authority.
class D1R2EvidenceSurface extends StatefulWidget {
  const D1R2EvidenceSurface({super.key,required this.auth,required this.verifiedEmail,required this.isCurrent});
  final AuthService auth;
  final String verifiedEmail;
  final bool Function() isCurrent;
  @override State<D1R2EvidenceSurface> createState()=>_EvidenceState();
}
class _EvidenceState extends State<D1R2EvidenceSurface> with WidgetsBindingObserver {
  final _transport=D1R2Transport(),_password=TextEditingController();
  static const _reviewPublicOperation='7266fbf7-5578-438a-81b3-215454385978';
  late final _operation=TextEditingController(text:_current?_reviewPublicOperation:'');
  late final _email=TextEditingController(text:widget.verifiedEmail);
  final _fields=GlobalKey<D2NativeCredentialFieldsState>(),_before=FocusNode(),_after=FocusNode();
  String _kind=d1R2StatusPossession;
  String? _result,_validation;
  bool _busy=false,_sent=false,_unknown=false,_inactive=false,_error=false;
  bool get _current=>mounted&&!_inactive&&widget.isCurrent()&&widget.auth.boundNativeAccountId==201&&
    kD1R2ErasureUiApproved&&Uri.base.origin==d1R2Origin;
  String _t(String fr,String ar,String en)=>switch(Localizations.localeOf(context).languageCode){
    'ar'=>ar,'en'=>en,_=>fr,
  };
  @override void initState(){super.initState();WidgetsBinding.instance.addObserver(this);}
  @override void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.resumed)return;
    _inactive=true;_password.clear();if(mounted)setState((){_unknown=_sent;_validation=_t(
      'Session verrouillée. Fermez cet écran et reconnectez-vous au compte B.',
      'الجلسة مقفلة. أغلق هذه الشاشة وسجّل الدخول إلى B من جديد.',
      'Session locked. Close this screen and sign in to account B again.');});
  }
  Future<void> _submit() async {
    if(!mounted||_busy||_sent)return;
    if(!_current){setState(()=>_validation=_t('Session verrouillée ou compte B indisponible.',
      'الجلسة مقفلة أو حساب B غير متاح.','Session locked or account B unavailable.'));return;}
    if(!d1R2Uuid(_operation.text)){setState(()=>_validation=_t('Identifiant de demande invalide.',
      'معرّف الطلب غير صالح.','Invalid request ID.'));return;}
    if(_fields.currentState?.syncBeforeSubmit()!=true){setState(()=>_validation=_t(
      'Champs de confirmation non prêts. Fermez et rouvrez cet écran.',
      'حقول التأكيد غير جاهزة. أغلق الشاشة وأعد فتحها.',
      'Confirmation fields are not ready. Close and reopen this screen.'));return;}
    if(_email.text!=widget.verifiedEmail){setState(()=>_validation=_t('Le compte confirmé ne correspond pas au compte B connecté.',
      'الحساب المؤكد لا يطابق حساب B المتصل.','Confirmed account does not match signed-in B.'));return;}
    if(!d1R2Password(_password.text)){setState(()=>_validation=_t('Mot de passe de confirmation manquant ou invalide.',
      'كلمة مرور التأكيد مفقودة أو غير صالحة.','Confirmation password missing or invalid.'));return;}
    final operation=_operation.text,password=_password.text,kind=_kind;
    _password.clear();setState((){_busy=true;_error=false;_validation=null;});
    try{
      final receipt=await _transport.retrieveEvidence(widget.auth,password,operation,kind,()=>_current);
      // The backend independently requires signed LOCAL_A_UNCHANGED as
      // well as LOCAL_B_DISPOSITION; the browser cannot issue or select it.
      if(!_current||!receipt.current)return;
      _sent=true; // no ambiguous write replay
      final status=await _transport.submitTrustedEvidence(widget.auth,password,receipt,()=>_current);
      if(_current)setState(()=>_result=status);
    }catch(_){
      if(mounted)setState((){_error=true;_unknown=_sent;});
    }finally{if(mounted)setState(()=>_busy=false);}
  }
  @override Widget build(BuildContext context)=>Scaffold(
    appBar:AppBar(title:Text(_t('Preuve signée','إثبات موقّع','Signed evidence'))),
    body:SafeArea(child:ListView(padding:const EdgeInsets.all(24),children:[
      Text(_t('Uniquement une preuve publiée par l’opérateur indépendant. Aucun identifiant de preuve saisi manuellement.',
        'إثبات منشور من المشغّل المستقل فقط. لا يُدخل معرّف إثبات يدوياً.',
        'Only independently published operator evidence. No manually entered evidence identifier.')),
      TextField(controller:_operation,enabled:_current&&!_busy&&!_sent,enableSuggestions:false,autocorrect:false,
        decoration:InputDecoration(labelText:_t('Identifiant de demande','معرّف الطلب','Request ID'))),
      DropdownButton<String>(value:_kind,items:[
        DropdownMenuItem(value:d1R2StatusPossession,child:Text(_t('Possession du suivi','حيازة المتابعة','Tracking possession'))),
        DropdownMenuItem(value:d1R2LocalObserved,child:Text(_t('Disposition locale B et témoin A','حذف B المحلي وشاهد A','B local disposition and A witness'))),
      ],onChanged:_current&&!_busy&&!_sent?(v){if(v!=null)setState(()=>_kind=v);}:null),
      TextButton(focusNode:_before,onPressed:_busy?null:()=>Navigator.of(context).pop(),child:Text(_t('Fermer','إغلاق','Close'))),
      D2NativeCredentialFields(key:_fields,email:_email,password:_password,
        emailLabel:_t('Compte connecté','الحساب المتصل','Signed-in account'),
        passwordLabel:_t('Confirmer le mot de passe','تأكيد كلمة المرور','Confirm password'),
        enabled:_current&&!_busy&&!_sent,register:false,onSubmit:_submit,beforeFocus:_before,afterFocus:_after),
      FilledButton(focusNode:_after,onPressed:_current&&!_busy&&!_sent?_submit:null,
        child:Text(_t('Vérifier et soumettre la preuve signée','التحقق وإرسال الإثبات الموقّع','Verify and submit signed evidence'))),
      if(_validation!=null)Text(_validation!,key:const ValueKey('r2-evidence-validation')),
      if(_busy)const LinearProgressIndicator(),
      if(_result!=null)Text(_result=='PENDING_LOCAL'?
        _t('Possession confirmée. Disposition locale toujours en attente.','تم تأكيد الحيازة. الحذف المحلي قيد الانتظار.','Possession confirmed. Local disposition still pending.'):
        _t('Disposition locale attestée. Effacement serveur toujours en attente d’autorisation indépendante.','تم إثبات الحذف المحلي. حذف الخادم ينتظر إذناً مستقلاً.','Local disposition attested. Server erasure still awaits independent authorization.')),
      if(_error)Text(_unknown?_t('Résultat à vérifier. Ne relancez pas.','النتيجة بحاجة للتحقق. لا تكرر.','Result needs review. Do not repeat.'):
        _t('Preuve signée indisponible ou non vérifiée.','الإثبات الموقّع غير متاح أو غير مؤكد.','Signed evidence unavailable or unverified.')),
    ])));
  @override void dispose(){WidgetsBinding.instance.removeObserver(this);_transport.dispose();
    _password.clear();_email.clear();_operation.clear();_password.dispose();_email.dispose();_operation.dispose();
    _before.dispose();_after.dispose();super.dispose();}
}

class D1R2LocalDispositionSurface extends StatefulWidget {
  const D1R2LocalDispositionSurface({super.key,required this.auth,required this.verifiedEmail,
    required this.isCurrent,required this.prepareDevice,required this.eraseLocal});
  final AuthService auth;
  final String verifiedEmail;
  final bool Function() isCurrent;
  final Future<Map<String,String>> Function(String operation) prepareDevice;
  final Future<String> Function(D1R2TrustedEvidence intent,bool confirmed) eraseLocal;
  @override State<D1R2LocalDispositionSurface> createState()=>_LocalState();
}
class _LocalState extends State<D1R2LocalDispositionSurface> with WidgetsBindingObserver {
  final _transport=D1R2Transport(),_password=TextEditingController();
  static const _reviewPublicOperation='7266fbf7-5578-438a-81b3-215454385978';
  late final _operation=TextEditingController(text:_current?_reviewPublicOperation:'');
  late final _email=TextEditingController(text:widget.verifiedEmail);
  final _fields=GlobalKey<D2NativeCredentialFieldsState>(),_before=FocusNode(),_after=FocusNode();
  Map<String,String>? _challenge;
  D1R2TrustedEvidence? _intent;
  String? _observation,_validation;
  bool _busy=false,_confirmed=false,_dispatched=false,_inactive=false,_error=false;
  bool get _current=>mounted&&!_inactive&&widget.isCurrent()&&widget.auth.boundNativeAccountId==201&&
    kD1R2ErasureUiApproved&&Uri.base.origin==d1R2Origin;
  String _t(String fr,String ar,String en)=>switch(Localizations.localeOf(context).languageCode){
    'ar'=>ar,'en'=>en,_=>fr,
  };
  @override void initState(){super.initState();WidgetsBinding.instance.addObserver(this);}
  @override void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.resumed)return;
    _inactive=true;_password.clear();_intent=null;_confirmed=false;
    if(mounted)setState(()=>_error=true);
  }
  Future<void> _prepareDevice() async {
    if(!_current||_busy||_dispatched||!d1R2Uuid(_operation.text))return;
    final op=_operation.text;setState((){_busy=true;_error=false;_validation=null;});
    try{
      final value=await widget.prepareDevice(op);
      if(_current&&value['operation']==op&&d1R2Token(value['deviceNonce'])&&d1R2Token(value['sourceDigest'])&&d1R2Token(value['snapshotDigest'])&&
          value['diagnosticBuild']=='F12_IDB_DIAG_R1'&&
          {'ABSENT_CREATED','REUSED','EXPIRED_REPLACED'}.contains(value['diagnosticStage'])){
        setState(()=>_challenge=value);
      }
    }catch(_){if(mounted)setState(()=>_validation=_t(
      'Preuve locale indisponible : version F12 non confirmée, coffre verrouillé, état différent ou disposition déjà engagée. Ne recréez pas le coffre.',
      'الإثبات المحلي غير متاح: الإصدار F12 غير مؤكد أو الخزنة مقفلة أو الحالة مختلفة أو بدأ الحذف. لا تعد إنشاء الخزنة.',
      'Local proof unavailable: F12 version not confirmed, vault locked, state differs, or disposition already dispatched. Do not recreate the vault.'));}
    finally{if(mounted)setState(()=>_busy=false);}
  }
  Future<void> _retrieveIntent() async {
    final challenge=_challenge;
    if(!_current||_busy||_dispatched||challenge==null||_intent!=null)return;
    if(_fields.currentState?.syncBeforeSubmit()!=true||_email.text!=widget.verifiedEmail||
        !d1R2Password(_password.text)){
      if(mounted)setState(()=>_validation=_t('Confirmez le mot de passe du compte B connecté.',
        'أكّد كلمة مرور الحساب B المتصل.','Confirm the signed-in B account password.'));return;
    }
    final password=_password.text;
    _password.clear();setState((){_busy=true;_error=false;_validation=null;});
    try{
      final value=await _transport.retrieveEvidence(widget.auth,password,challenge['operation']!,
        d1R2DeviceIntent,()=>_current,expectedSource:challenge['sourceDigest']);
      if(_current&&value.current)setState(()=>_intent=value);
    }catch(_){if(mounted)setState(()=>_validation=_t(
      'Autorisation locale non vérifiée pour ces empreintes : elle peut être différente, expirée ou la session verrouillée. Aucune suppression locale déclenchée. Attendez le contrôle de cette preuve.',
      'لم يتم التحقق من الإذن المحلي لهذه البصمات: قد يكون مختلفاً أو منتهياً أو الجلسة مقفلة. لم يبدأ حذف محلي. انتظر التحقق من هذا الإثبات.',
      'Local authorization not verified for these fingerprints: it may differ, be expired, or the session may be locked. No local removal dispatched. Wait for this proof to be checked.'));}
    finally{if(mounted)setState(()=>_busy=false);}
  }
  Future<void> _remove() async {
    final intent=_intent;
    if(!_current||_busy||_dispatched||!_confirmed||intent==null||!intent.current)return;
    setState((){_busy=true;_dispatched=true;_error=false;_validation=null;});
    try{
      final observed=await widget.eraseLocal(intent,true);
      // Host locks/logs out B after local effect; this finite observation
      // remains device-specific and not an authoritative erasure receipt.
      if(observed=='LOCAL_B_OBSERVED_ABSENT'&&mounted)setState(()=>_observation=observed);
      else if(mounted)setState(()=>_error=true);
    }catch(_){if(mounted)setState(()=>_error=true);}
    finally{if(mounted)setState((){_busy=false;_intent=null;_confirmed=false;});}
  }
  @override Widget build(BuildContext context){
    final challenge=_challenge,intent=_intent;
    if((_inactive||!widget.isCurrent())&&!_dispatched&&_observation==null)return Scaffold(
      appBar:AppBar(title:Text(_t('Reprise sécurisée','استئناف آمن','Secure resume'))),
      body:SafeArea(child:ListView(padding:const EdgeInsets.all(24),children:[
        Text(_t('Le coffre est verrouillé. Revenez à la connexion du compte test B, ouvrez le coffre existant avec Face ID, puis préparez la preuve. Les trois empreintes publiques sont retrouvées si elles sont encore valides et correspondent exactement au coffre.',
          'الخزنة مقفلة. عُد إلى تسجيل دخول الحساب التجريبي B، وافتح الخزنة الموجودة باستخدام Face ID، ثم جهّز الإثبات. تُستعاد البصمات العامة الثلاث إذا كانت صالحة وتطابق الخزنة تماماً.',
          'The vault is locked. Return to synthetic B sign-in, open the existing vault with Face ID, then prepare the proof. The three public fingerprints resume only if still valid and exactly matching the vault.')),
        FilledButton(onPressed:()=>Navigator.of(context).pop(),child:Text(_t('Revenir à la connexion','العودة إلى تسجيل الدخول','Return to sign-in'))),
      ])));
    return Scaffold(appBar:AppBar(title:Text(_t('Disposition locale test B','حذف الاختبار B المحلي','Test B local disposition'))),
      body:SafeArea(child:ListView(padding:const EdgeInsets.all(24),children:[
        Text(_t('Action irréversible sur ce navigateur seulement. Compte fictif B, jamais A. Aucun effacement serveur lancé.',
          'إجراء محلي لا رجعة فيه على هذا المتصفح فقط. حساب B التجريبي لا A. لا حذف للخادم.',
          'Irreversible action on this browser only. Synthetic B, never A. No server erasure launched.')),
        TextField(controller:_operation,enabled:_current&&!_busy&&challenge==null&&!_dispatched,
          enableSuggestions:false,autocorrect:false,decoration:InputDecoration(labelText:_t('Identifiant de demande','معرّف الطلب','Request ID'))),
        FilledButton(onPressed:_current&&!_busy&&challenge==null&&!_dispatched?_prepareDevice:null,
          child:Text(_t('Préparer la preuve de cet appareil','تجهيز إثبات هذا الجهاز','Prepare device proof'))),
        if(challenge!=null)...[
          Text(_t('Code témoin non secret pour l’opérateur indépendant','رمز شاهد غير سري للمشغّل المستقل','Non-secret witness code for independent operator')),
          SelectableText(challenge['deviceNonce']!),SelectableText(challenge['snapshotDigest']!),SelectableText(challenge['sourceDigest']!),
          SelectableText('${challenge['diagnosticBuild']} | ${challenge['diagnosticStage']}'),
          SelectableText('createdAt=${challenge['createdAt']} | observedAt=${challenge['observedAt']} | expiresAt=${challenge['expiresAt']}'),
          if(intent==null&&!_dispatched)...[
            TextButton(focusNode:_before,onPressed:_busy?null:()=>Navigator.of(context).pop(),child:Text(_t('Fermer','إغلاق','Close'))),
            D2NativeCredentialFields(key:_fields,email:_email,password:_password,
              emailLabel:_t('Compte connecté','الحساب المتصل','Signed-in account'),
              passwordLabel:_t('Confirmer le mot de passe','تأكيد كلمة المرور','Confirm password'),
              enabled:_current&&!_busy,register:false,onSubmit:_retrieveIntent,beforeFocus:_before,afterFocus:_after),
            FilledButton(focusNode:_after,onPressed:_current&&!_busy?_retrieveIntent:null,
              child:Text(_t('Vérifier l’autorisation locale signée','التحقق من إذن الحذف المحلي الموقّع','Verify signed local authorization'))),
          ],
        ],
        if(intent!=null&&!_dispatched)...[
          CheckboxListTile(value:_confirmed,onChanged:_current&&!_busy&&intent.current?(v)=>setState(()=>_confirmed=v==true):null,
            title:Text(_t('Je confirme la suppression irréversible du coffre local B de cet appareil.',
              'أؤكد حذف خزنة B المحلية نهائياً من هذا الجهاز.',
              'I confirm irreversible removal of the local B vault on this device.'))),
          FilledButton(onPressed:_current&&!_busy&&_confirmed&&intent.current?_remove:null,
            child:Text(_t('Supprimer uniquement le coffre local B','حذف خزنة B المحلية فقط','Remove only B local vault'))),
        ],
        if(_observation!=null)SelectableText(_observation!),
        if(_observation!=null)Text(_t('Absence locale B observée. Vérification indépendante de A et reçu signé requis. Aucun effacement serveur confirmé.',
          'تمت ملاحظة غياب B المحلي. يلزم تحقق مستقل من A وإيصال موقّع. لا تأكيد لحذف الخادم.',
          'Local B absence observed. Independent A verification and signed receipt required. No server erasure confirmed.')),
        if(_validation!=null)Text(_validation!),
        if(_error)Text(_t('État à vérifier. Ne recommencez pas une suppression lancée.',
          'الحالة بحاجة للتحقق. لا تكرر حذفاً بدأ.',
          'State needs review. Do not repeat a dispatched removal.')),
      ])));
  }
  @override void dispose(){WidgetsBinding.instance.removeObserver(this);_transport.dispose();
    _intent=null;_password.clear();_email.clear();_operation.clear();
    _password.dispose();_email.dispose();_operation.dispose();_before.dispose();_after.dispose();super.dispose();}
}

// Post-identity tracking has no AuthService, no native identity, no bearer,
// no storage, no automatic polling and no account/clinical data.
class D1R2StatusSurface extends StatefulWidget {
  const D1R2StatusSurface({super.key});
  @override
  State<D1R2StatusSurface> createState()=>_StatusState();
}
class _StatusState extends State<D1R2StatusSurface> with WidgetsBindingObserver {
  final _transport=D1R2Transport();
  // Public reference of the one existing synthetic B Review request; never a secret.
  static const _reviewPublicOperation='7266fbf7-5578-438a-81b3-215454385978';
  final _operation=TextEditingController(text:kD1R2ErasureUiApproved&&
      Uri.base.origin==d1R2Origin?_reviewPublicOperation:''),_token=TextEditingController();
  D1R2Status? _status;
  bool _busy=false,_error=false;
  int _attempt=0;
  bool get _current=>mounted&&kD1R2ErasureUiApproved&&Uri.base.origin==d1R2Origin;
  String _t(String fr,String ar,String en)=>switch(Localizations.localeOf(context).languageCode){
    'ar'=>ar,'en'=>en,_=>fr,
  };
  @override
  void initState(){super.initState();WidgetsBinding.instance.addObserver(this);}
  @override
  void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.resumed)return;
    _attempt++;_token.clear();
    // A private code is never retained across app lifecycle changes. Restore
    // only the fixed public lookup reference in the protected Review surface.
    if(_current){_operation.text=_reviewPublicOperation;}else{_operation.clear();}
    if(mounted)setState((){_busy=false;_status=null;_error=false;});
  }
  Future<void> _read() async {
    if(!_current||_busy||!d1R2Uuid(_operation.text)||!d1R2Token(_token.text))return;
    final operation=_operation.text,token=_token.text;
    _token.clear();_operation.clear();
    final attempt=++_attempt;
    setState((){_busy=true;_status=null;_error=false;});
    try{
      final value=await _transport.readStatus(operation,token,()=>_current&&_attempt==attempt);
      if(_current&&_attempt==attempt)setState(()=>_status=value);
    }catch(_){if(_current&&_attempt==attempt)setState(()=>_error=true);}
    finally{if(_current&&_attempt==attempt)setState(()=>_busy=false);}
  }
  @override
  Widget build(BuildContext context){
    final value=_status;
    return Scaffold(appBar:AppBar(title:Text(_t('Suivi de la demande','متابعة الطلب','Request status'))),
      body:SafeArea(child:ListView(padding:const EdgeInsets.all(24),children:[
        TextField(controller:_operation,enabled:_current&&!_busy,enableSuggestions:false,autocorrect:false,
          decoration:InputDecoration(labelText:_t('Identifiant de la demande','معرّف الطلب','Request ID'))),
        TextField(controller:_token,enabled:_current&&!_busy,obscureText:true,enableSuggestions:false,autocorrect:false,
          decoration:InputDecoration(labelText:_t('Code privé de suivi','رمز المتابعة الخاص','Private tracking code'))),
        FilledButton(onPressed:_current&&!_busy?_read:null,
          child:Text(_t('Vérifier','تحقق','Check'))),
        if(_error)Text(_t('Suivi indisponible','المتابعة غير متاحة','Status unavailable')),
        if(value!=null)Text(switch(value){
          D1R2Status.pending=>_t('En attente','قيد الانتظار','Pending'),
          D1R2Status.reviewRequired=>_t('Vérification requise. Ne relancez pas.','يلزم التحقق. لا تكرر العملية.','Review required. Do not repeat.'),
          D1R2Status.completed=>_t('Effacement actif du compte test confirmé dans le périmètre de preuve.',
            'تم تأكيد حذف الحساب التجريبي النشط ضمن نطاق الإثبات.',
            'Active test-account erasure confirmed within the evidence scope.'),
        }),
        if(value!=null)Text(_t('Sauvegardes de récupération conservées sans restauration ; preuve minimale 30 jours.',
          'نسخ الاستعادة محفوظة دون استرجاع؛ أدنى إثبات 30 يوماً.',
          'Recovery backups retained without restore; minimal evidence 30 days.')),
      ])));
  }
  @override
  void dispose(){
    WidgetsBinding.instance.removeObserver(this);_attempt++;
    _transport.dispose();_token.clear();_operation.clear();_token.dispose();_operation.dispose();
    super.dispose();
  }
}
