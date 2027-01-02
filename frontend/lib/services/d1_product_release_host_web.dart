// Web product admission host. Normal guest entry and native AuthService;
// never instantiate legacy DB/providers, synthetic accounts, or test host.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../features/auth/login_screen_fr_certified.dart' as certified_fr;
import '../features/auth/login_screen_mena.dart' as mena;

import '../features/navigation/d2_guest_entry.dart';
import '../features/auth/d1_product_first_use_gate.dart';
import '../features/journal/d1_journal_measure_read_port.dart';
import '../features/journal/d1_product_journal_surface.dart';
import 'app_lock_authenticator.dart';
import 'app_lock_service.dart';
import 'auth_service.dart';
import 'd1_cutover_policy.dart';
import 'd1_journal_runtime_contract.dart';
import 'd1_prf_possession_web.dart';
import 'd1_product_credential_store.dart';
import 'd1_product_native_host_context.dart';
import 'd1_product_rights_surface.dart';
import 'd1_erasure_r2_wire.dart';
import 'd1_product_erasure_r2_surface.dart';
import 'd1_product_runtime_backend_web.dart';
import 'd1_runtime_admission.dart';
import 'firebase_migration_policy.dart';

Widget? createD1ProductReleaseHost(){
  if(!kD1ProductReleaseCandidate||!kD1CutoverCandidate||kD1SyntheticEntryCandidate||
      kFirebaseMigrationEnabled||Uri.base.scheme!='https'||
      (kD1ProtectedRegistrationReviewEnabled
        ? (!kD1ProtectedNativeContinuationEnabled||Uri.base.origin!='https://iamina-review.vercel.app')
        : !kRemoteAccountSignInEnabled)) {
    return null;
  }
  return const _ProductHost();
}

enum _Intent { initial, open, rights }

class _ProductHost extends StatefulWidget {
  const _ProductHost();
  @override
  State<_ProductHost> createState()=>_ProductHostState();
}

class _ProductHostState extends State<_ProductHost> with WidgetsBindingObserver {
  final _auth=kD1ProtectedNativeContinuationEnabled
      ? AuthService.protectedProductReviewHost() : AuthService();
  final _prf=const D1WebPrfAcquirer();
  D1ProductNativeHostContext? _native;
  D1ProductCredentialStore? _credentials;
  AppLockService? _lock;
  D1RuntimeSession? _session;
  ({int owner,int epoch,int generation,int attempt,String email})? _rightsIdentity;
  D1SessionJournalMeasureReadPort? _dashboardMeasurePort;
  _Intent? _intent;
  int _attempt=0;
  bool _ready=false,_busy=false,_closing=false,_retirementUnconfirmed=false;
  D1ProtectedReviewPhase? _reviewPhase;
  bool _booting=false;
  bool _uncertainWrite=false;
  bool _remoteRevocationUnconfirmed=false;
  String? _profileWriteInFlight;
  String? _r2SessionEmail;
  String? _enrollmentDiagnostic;
  int? _enrollmentDiagnosticAttempt;

  @override
  void initState(){
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _auth.addAdmissionTransitionListener(_identityChanged);
    unawaited(_boot());
  }

  Future<void> _boot() async {
    if(_booting||_session!=null||_rightsIdentity!=null)return;
    _booting=true;
    try{
      if(!_auth.isInitialized)await _auth.initialize();
      if(!mounted)return;
      if(kD1ProtectedNativeContinuationEnabled){
        final phase=await _auth.readProtectedReviewPhase();
        if(!mounted)return;
        if(phase==null){setState((){_reviewPhase=null;_ready=false;});return;}
        if(phase==D1ProtectedReviewPhase.registration){
          // Same compiled Review, but no clinical/native identity yet.
          // No product bridge installed, no legacy DB/providers.
          setState((){_reviewPhase=phase;_ready=true;});return;
        }
        _reviewPhase=phase;
      }
      // Missing vault bridge must never grant vault access or block account rights.
      // Outside this protected Review, preserve the existing fail-closed boot.
      try{
        _native??=D1ProductNativeHostContext(_auth);
        _credentials??=D1ProductCredentialStore(_auth);
      }catch(_){
        if(!kD1ProtectedNativeContinuationEnabled)rethrow;
        _native?.dispose();_native=null;_credentials=null;
      }
      setState(()=>_ready=true);
    }catch(_){
      if(mounted)setState((){_reviewPhase=null;_ready=false;});
    }finally{_booting=false;if(mounted)setState((){});}
  }

  ({int owner,int epoch,int generation}) _binding(){
    final owner=_auth.boundNativeAccountId,generation=_auth.verifiedNativeAdmissionGeneration;
    if(owner==null||generation==null)throw const AppLockException('vault_prf_possession_refused');
    return (owner:owner,epoch:AuthService.authEpoch,generation:generation);
  }
  bool _current(({int owner,int epoch,int generation}) b,int attempt)=>
      mounted&&attempt==_attempt&&!_closing&&
      _auth.boundNativeAccountId==b.owner&&
      _auth.verifiedNativeAdmissionGeneration==b.generation&&AuthService.authEpoch==b.epoch;

  Future<bool> _authenticate(String email,String password,bool register) async {
    final intent=_intent, native=_native, credentials=_credentials;
    // Native phase admits only prior owner-approved born accounts.
    // Signup is handled by the separate protected phase UI, never here.
    if(register||intent==null||
        (intent!=_Intent.rights&&(native==null||credentials==null))||
        (kD1ProtectedNativeContinuationEnabled&&_reviewPhase!=D1ProtectedReviewPhase.native)||
        !_ready||_busy||_closing||_retirementUnconfirmed||_uncertainWrite||
        _remoteRevocationUnconfirmed||_session!=null||_rightsIdentity!=null||
        (intent==_Intent.rights&&!kD1ProtectedNativeContinuationEnabled)) {
      return false;
    }
    final attempt=++_attempt;
    setState((){
      _busy=true;
      _enrollmentDiagnostic=null;
      _enrollmentDiagnosticAttempt=null;
    });
    D1RuntimeSession? next;
    try{
      if(kD1ProtectedNativeContinuationEnabled){
        await _auth.signInProtectedProduct(email,password);
      }else{
        await _auth.signInWithEmail(email,password);
      }
      final identity=_binding();
      if(!_current(identity,attempt))throw const AppLockException('vault_prf_possession_refused');
      if(intent==_Intent.rights){
        // Account rights require native identity, not possession of a local vault.
        // The rights service reauthenticates each sensitive operation itself.
        setState(()=>_rightsIdentity=(owner:identity.owner,epoch:identity.epoch,
          generation:identity.generation,attempt:attempt,email:email.trim().toLowerCase()));
        return true;
      }

      if(native==null||credentials==null)throw const AppLockException('vault_prf_possession_refused');
      final raw=await credentials.readVerifiedRaw();
      if(!_current(identity,attempt))throw const AppLockException('vault_prf_possession_refused');
      if(raw==null){
        // Only explicit initial intent can request first native enrollment.
        // A registered server credential with missing local metadata is refused
        // by the existing native enrollment endpoint; never replace it.
        if(intent!=_Intent.initial)throw const AppLockException('vault_prf_provisioning_required');
        _enrollmentDiagnosticAttempt=attempt;
        final enrollment=await native.enrollFresh(password,onDiagnostic:(code){
          // Enum only; retain through this attempt's lifecycle lock, never
          // let an older attempt overwrite a new login.
          if(mounted&&_enrollmentDiagnosticAttempt==attempt){
            setState(()=>_enrollmentDiagnostic=code);
          }
        });
        if(!native.matchesEnrollment(enrollment)||!_current(identity,attempt)) {
          throw const AppLockException('vault_prf_possession_refused');
        }
        await credentials.persistEnrollment(enrollment);
        if(!native.matchesEnrollment(enrollment)||!_current(identity,attempt)) {
          throw const AppLockException('vault_prf_possession_refused');
        }
      }

      final lock=AppLockService(d1PrfAcquirer:_prf,authService:_auth,
        d1ProductCredentials:credentials);
      _lock=lock;
      await lock.initialize();
      if(!_current(identity,attempt)||!lock.isConfigured||lock.recoveryRequired) {
        throw const AppLockException('vault_prf_possession_refused');
      }
      // prepare consumes only the same ephemeral password submission.
      // AppLock issues the proof; D1RuntimeAdmission owns lease activation.
      await native.prepare(password,initial:intent==_Intent.initial);
      if(!_current(identity,attempt))throw const AppLockException('vault_prf_possession_refused');
      final admission=D1RuntimeAdmission(_auth,lock,D1WebProductRuntimeBackend(_prf),prf:_prf);
      next=await admission.admit();
      if(!_current(identity,attempt)||!next.isActive)throw const AppLockException('vault_prf_possession_refused');

      final admitted=next;
      setState((){
        _session=admitted;
        _r2SessionEmail=email.trim().toLowerCase();
        _dashboardMeasurePort=D1SessionJournalMeasureReadPort(admitted);
      });
      unawaited(admitted.locallyRetired.then((_){
        if(mounted&&identical(_session,admitted)){
          unawaited(_close(retirementUnconfirmed:admitted.durableRetirementFailed));
        }
      }));
      return true;
    }catch(error){
      var unconfirmed=error is D1JournalRetirementUnconfirmed;
      if(next!=null&&!identical(_session,next)){
        try{await next.retire();}
        catch(_){unconfirmed=true;}
      }
      if(mounted&&attempt==_attempt){
        await _close(retirementUnconfirmed:unconfirmed);
      }else if(mounted&&unconfirmed){
        setState(()=>_retirementUnconfirmed=true);
      }
      return false;
    }finally{
      native?.clear();
      if(mounted)setState(()=>_busy=false);
    }
  }

  void _identityChanged(){
    // Own login transition precedes session creation; it is not an admitted
    // session. A transition with a live session retires it immediately.
    if((_session!=null||_rightsIdentity!=null)&&!_closing)unawaited(_close(signOut:false));
  }

  // Presentation callbacks are scoped to the exact captured admission.
  // A late callback never closes or updates a successor session.
  Future<void> _closePresentation(D1RuntimeSession session,{
    bool retirementUnconfirmed=false,String? uncertainUuid,
  }) async {
    if(!mounted||!identical(_session,session)){return;}
    await _close(
      retirementUnconfirmed:retirementUnconfirmed||session.durableRetirementFailed,
      uncertainUuid:uncertainUuid,
    );
  }

  void _markProfileWrite(D1RuntimeSession session,String operationId){
    if(!mounted||_closing||!identical(_session,session)||!session.isActive||
        _profileWriteInFlight!=null){
      throw const AppLockException('vault_prf_possession_refused');
    }
    _profileWriteInFlight=operationId;
  }

  void _confirmProfileWrite(D1RuntimeSession session,String operationId){
    if(!mounted||_closing||!identical(_session,session)||!session.isActive||
        _profileWriteInFlight!=operationId){
      throw const AppLockException('vault_prf_possession_refused');
    }
    _profileWriteInFlight=null;
  }

  Future<void> _close({bool signOut=true,bool retirementUnconfirmed=false,String? uncertainUuid}) async {
    if(retirementUnconfirmed)_retirementUnconfirmed=true;
    if(uncertainUuid!=null||_profileWriteInFlight!=null)_uncertainWrite=true;
    _profileWriteInFlight=null;
    if(_closing)return;
    _closing=true;_attempt++;
    final session=_session,lock=_lock;
    _session=null;_r2SessionEmail=null;_rightsIdentity=null;_dashboardMeasurePort=null;_lock=null;_intent=null;
    _native?.clear();
    lock?.lock();
    if(mounted)setState((){});
    try{
      if(session!=null&&!session.durableRetirementFailed)await session.retire();
      if(session?.durableRetirementFailed==true)_retirementUnconfirmed=true;
    }catch(_){_retirementUnconfirmed=true;}
    finally{lock?.dispose();}
    if(signOut){
      try{await _auth.signOut();}
      catch(_){
        // Local state is retired; do not claim durable remote revocation.
        if(kD1ProtectedNativeContinuationEnabled)_remoteRevocationUnconfirmed=true;
      }
    }
    _closing=false;
    if(mounted)setState((){});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.hidden||state==AppLifecycleState.paused||
        state==AppLifecycleState.detached){
      _native?.clear();
      if(_session!=null||_rightsIdentity!=null||_busy)unawaited(_close());
    }
  }

  String _t(BuildContext c,String fr,String ar,String en)=>
      switch(Localizations.localeOf(c).languageCode){'ar'=>ar,'en'=>en,_=>fr};

  // Capability-only status entry has no IAMINA account dependency. It may
  // be used after identity removal or even when native Review is unavailable.
  // Exact origin and compile contract plus server-side SSO/rate still apply.
  bool get _r2StatusAvailable=>kD1R2ErasureUiApproved&&mounted&&
      kD1ProtectedNativeContinuationEnabled&&Uri.base.origin==d1R2Origin&&
      _session==null&&_rightsIdentity==null&&!_busy&&!_closing;
  Future<void> _openR2Status() async {
    if(!_r2StatusAvailable)return;
    await Navigator.of(context).push<void>(MaterialPageRoute(builder:(_)=>
      const D1R2StatusSurface()));
  }

  bool _r2LocalAvailable(D1RuntimeSession session)=>kD1R2ErasureUiApproved&&
    D1ProductNativeHostContext.r2TerminalLocalAvailable&&mounted&&!_busy&&!_closing&&
    !_uncertainWrite&&!_retirementUnconfirmed&&!_remoteRevocationUnconfirmed&&
    _profileWriteInFlight==null&&identical(_session,session)&&session.isActive&&
    _auth.boundNativeAccountId==201&&_r2SessionEmail!=null&&_native!=null&&_credentials!=null&&
    Uri.base.origin==d1R2Origin;
  Future<void> _openR2Local(D1RuntimeSession session) async {
    if(!_r2LocalAvailable(session))return;
    final email=_r2SessionEmail!,native=_native!,credentials=_credentials!;
    // Modal blocks presentation; actual private bridge serializes the lease
    // queue and exact snapshots. Visibility/identity loss still retires it.
    await Navigator.of(context).push<void>(MaterialPageRoute(builder:(_)=>
      D1R2LocalDispositionSurface(auth:_auth,verifiedEmail:email,
        isCurrent:()=>_r2LocalAvailable(session),
        prepareDevice:(operation) async {
          if(!_r2LocalAvailable(session))throw const AppLockException('vault_prf_possession_refused');
          return native.prepareTerminalDeviceB(credentials,operation);
        },
        eraseLocal:(intent,confirmed) async {
          if(!_r2LocalAvailable(session)||!confirmed||!intent.current){
            throw const AppLockException('vault_prf_possession_refused');
          }
          try{
            // The private lease and intent gates block any successor/other
            // owner. After local key removal, close B before returning the
            // observation; no clinical access or automatic recreation.
            final observed=await native.eraseTerminalLocalB(credentials,intent,confirmed);
            await _close();
            if(_retirementUnconfirmed||_uncertainWrite||_remoteRevocationUnconfirmed){
              throw const AppLockException('vault_prf_possession_refused');
            }
            return observed;
          }catch(_){
            if(mounted&&identical(_session,session))await _close(uncertainUuid:'R2_LOCAL_OUTCOME_UNVERIFIED');
            throw const AppLockException('vault_prf_possession_refused');
          }
        })));
  }

  Widget _choice()=>Builder(builder:(context){
    final disabled=_busy||_closing||_retirementUnconfirmed||_uncertainWrite||_remoteRevocationUnconfirmed;
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text(_t(context,'Choisissez votre parcours de coffre','اختر مسار الخزنة','Choose your vault flow')),
      const SizedBox(height:8),
      Wrap(spacing:8,runSpacing:8,children:[
        ChoiceChip(label:Text(_t(context,'Premier coffre','إنشاء الخزنة الأولى','First vault')),
          selected:_intent==_Intent.initial,
          onSelected:disabled||_native==null||_credentials==null?null:(selected)=>setState(()=>_intent=selected?_Intent.initial:null)),
        ChoiceChip(label:Text(_t(context,'Coffre existant','فتح خزنة موجودة','Existing vault')),
          selected:_intent==_Intent.open,
          onSelected:disabled||_native==null||_credentials==null?null:(selected)=>setState(()=>_intent=selected?_Intent.open:null)),
        if(kD1ProtectedNativeContinuationEnabled)
          ChoiceChip(label:Text(_t(context,'Droits du compte','حقوق الحساب','Account rights')),
            selected:_intent==_Intent.rights,
            onSelected:disabled?null:(selected)=>setState(()=>_intent=selected?_Intent.rights:null)),
      ]),
      if(_r2StatusAvailable)
        TextButton(onPressed:_openR2Status,child:Text(_t(context,'Suivi d’une demande d’effacement','متابعة طلب الحذف','Check erasure request'))),
      if(_intent==_Intent.initial)
        Text(_t(context,'Uniquement pour un compte neuf. Un coffre perdu ne peut pas être recréé ici.',
          'للحساب الجديد فقط. لا يمكن إعادة إنشاء خزنة مفقودة هنا.',
          'New accounts only. A lost vault cannot be recreated here.')),
      if(kD1ProtectedNativeContinuationEnabled&&_enrollmentDiagnostic!=null)
        Text(_enrollmentDiagnostic!,key:const Key('d1-enrollment-diagnostic')),
      const SizedBox(height:16),
    ]);
  });

  @override
  Widget build(BuildContext context){
    if(kD1ProtectedNativeContinuationEnabled&&_reviewPhase==D1ProtectedReviewPhase.registration&&_ready){
      final locale=Localizations.localeOf(context).languageCode;
      return ChangeNotifierProvider<AuthService>.value(value:_auth,
        child:locale=='fr'
          ? const certified_fr.LoginScreen(syntheticLoginOnly:false)
          : const mena.LoginScreen(syntheticLoginOnly:false));
    }
    if(kD1ProtectedNativeContinuationEnabled&&(_reviewPhase==null||!_ready)){
      return Scaffold(body:SafeArea(child:Center(child:Padding(
        padding:const EdgeInsets.all(24),child:Column(mainAxisSize:MainAxisSize.min,children:[
          Text(_t(context,'Review indisponible. Aucun accès ouvert.','المراجعة غير متاحة؛ لم يُفتح أي وصول.','Review unavailable. No access granted.')),
          if(_enrollmentDiagnostic!=null)
            Text(_enrollmentDiagnostic!,key:const Key('d1-enrollment-diagnostic')),
          const SizedBox(height:12),
          TextButton(onPressed:_booting?null:()=>unawaited(_boot()),child:Text(_t(context,'Vérifier à nouveau','إعادة التحقق','Check again'))),
          if(_r2StatusAvailable)
            TextButton(onPressed:_openR2Status,child:Text(_t(context,'Suivi d’une demande d’effacement','متابعة طلب الحذف','Check erasure request'))),
        ]),
      ))));
    }
    final rights=_rightsIdentity;
    if(rights!=null&&!_closing&&!_retirementUnconfirmed&&!_uncertainWrite&&!_remoteRevocationUnconfirmed){
      return D1ProductRightsSurface(key:ObjectKey(rights),auth:_auth,verifiedEmail:rights.email,
        isCurrent:()=>_rightsIdentity==rights&&_current((owner:rights.owner,epoch:rights.epoch,
          generation:rights.generation),rights.attempt),
        probeLocalDisposition:rights.owner==201&&_native!=null&&_credentials!=null?() async {
          if(_rightsIdentity!=rights||!_current((owner:rights.owner,epoch:rights.epoch,
              generation:rights.generation),rights.attempt))throw StateError('F13 identity refused');
          return await _native!.probeTerminalDispositionB(_credentials!);
        }:null,
        onExit:() async {
          if(_rightsIdentity!=rights||!_current((owner:rights.owner,epoch:rights.epoch,
              generation:rights.generation),rights.attempt))return;
          await _close();
        });
    }
    final session=_session,measurePort=_dashboardMeasurePort;
    if(session!=null&&session.isActive&&!_retirementUnconfirmed&&!_uncertainWrite&&!_remoteRevocationUnconfirmed&&!_closing){
      final vault=D1ProductFirstUseGate(
        key:ObjectKey(session),readPort:session,writePort:session,
        onLock:()=>_closePresentation(session),
        onWriteDispatch:(operationId)=>_markProfileWrite(session,operationId),
        onWriteConfirmed:(operationId)=>_confirmProfileWrite(session,operationId),
        onFailure:(uncertainOperationId)=>_closePresentation(
          session,uncertainUuid:uncertainOperationId,
        ),
        measurePort:measurePort,
        onDashboardFailure:measurePort==null?null:(error)=>_closePresentation(
          session,retirementUnconfirmed:error is D1JournalRetirementUnconfirmed||
            session.durableRetirementFailed,
        ),
        presentJournalBuilder:measurePort==null?null:(_,onReturn)=>D1ProductJournalSurface(
          key:ObjectKey(session),session:session,
          onReturnToDashboard:onReturn,
          onLock:()=>_closePresentation(session),
          onFailure:(unconfirmed,uuid)=>_closePresentation(
            session,retirementUnconfirmed:unconfirmed,uncertainUuid:uuid,
          ),
        ),
        journalBuilder:(_)=>D1ProductJournalSurface(
          key:ObjectKey(session),session:session,
          onLock:()=>_closePresentation(session),
          onFailure:(unconfirmed,uuid)=>_closePresentation(
            session,retirementUnconfirmed:unconfirmed,uncertainUuid:uuid,
          ),
        ),
      );
      if(_r2LocalAvailable(session)){
        return Column(children:[Expanded(child:vault),SafeArea(top:false,child:
          TextButton(onPressed:()=>unawaited(_openR2Local(session)),child:Text(_t(context,
            'Disposition locale du compte test B','حذف محلي لحساب الاختبار B','Test B local disposition'))))]);
      }
      return vault;
    }
    if(_retirementUnconfirmed||_uncertainWrite||_remoteRevocationUnconfirmed){
      return Scaffold(body:SafeArea(child:Center(child:Padding(
        padding:const EdgeInsets.all(24),child:Column(mainAxisSize:MainAxisSize.min,children:[
          if(_retirementUnconfirmed)Text(_t(context,'Retrait durable non confirmé. Le coffre est verrouillé. Fermez cet onglet.',
            'لم يتم تأكيد الإغلاق الدائم. الخزنة مقفلة. أغلق هذه الصفحة.',
            'Durable retirement unconfirmed. Vault is locked. Close this tab.')),
          if(_remoteRevocationUnconfirmed)Text(_t(context,'Déconnexion distante non confirmée. Coffre verrouillé localement. Fermez cet onglet.','لم يتم تأكيد تسجيل الخروج عن بعد. الخزنة مقفلة محليًا. أغلق هذه الصفحة.','Remote sign-out unconfirmed. Vault locked locally. Close this tab.')),
          if(_uncertainWrite)Text(_t(context,'Écriture non confirmée. Ne recréez pas automatiquement. Fermez cet onglet.','لم يتم تأكيد الكتابة. لا تُعد الإنشاء تلقائيًا. أغلق هذه الصفحة.','Write not confirmed. Do not automatically recreate. Close this tab.')),
        ]),
      ))));
    }
    return D2GuestEntry(
      key:const ValueKey('d1-product-guest'),
      nativeWebFields:true,
      authenticate:_ready&&!_closing?_authenticate:null,
      registrationAvailable:false,
      identityChoice:_choice(),
      identityChoiceReady:_intent!=null&&!_busy&&!_closing,
      resetIdentityChoice:(){if(mounted&&!_busy)setState(()=>_intent=null);},
    );
  }

  @override
  void dispose(){
    WidgetsBinding.instance.removeObserver(this);
    _auth.removeAdmissionTransitionListener(_identityChanged);
    _attempt++;
    final session=_session;
    _session=null;
    _rightsIdentity=null;
    _dashboardMeasurePort=null;
    _native?.dispose();
    _lock?.lock();
    if(session!=null&&!session.durableRetirementFailed){
      unawaited(session.retire().catchError((Object _) {}));
    }
    _lock?.dispose();_auth.dispose();
    super.dispose();
  }
}
