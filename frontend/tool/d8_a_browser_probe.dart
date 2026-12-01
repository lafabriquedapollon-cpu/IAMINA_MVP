// D8-A isolated browser fixture. Not a production entrypoint or authority.
import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/features/notifications/d2_live_notifications_screen.dart';
import 'package:amina/features/notifications/d2_notifications_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/auth_epoch.dart';
import 'package:amina/services/d2_notification_gateway.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/semantics.dart';
import 'package:go_router/go_router.dart';

@JS('d8Mount') external set _mount(JSFunction f);
@JS('d8Read') external set _read(JSFunction f);
@JS('d8Change') external set _change(JSFunction f);
@JS('d8Release') external set _release(JSFunction f);
@JS('d8FailNext') external set _fail(JSFunction f);
@JS('d8Swap') external set _swap(JSFunction f);
@JS('d8ReleaseMutation') external set _releaseMutation(JSFunction f);

final errors = <String>[];
late Fixture gateway;
late ValueNotifier<String> locale;
late ValueNotifier<int> rebuild;
SemanticsHandle? semantics;

class Fixture implements D2NotificationGateway {
  Fixture(this.hold, this.fail);
  final bool hold;
  bool fail;
  bool holdMutation = false;
  Completer<D2InboxState>? mutation;
  D2InboxState? frozenMutation;
  bool enabled = false;
  bool deleted = false;
  bool read = false;
  bool proactiveRead = false;
  int owner = 1;
  int calls = 0;
  final actions = <String>[];
  final pending = <int, Completer<D2InboxState>>{};
  final frozen = <int, D2InboxState>{};

  D2NoticeItem item(int id, String kind, String code, bool seen) =>
      D2NoticeItem(id:id, kind:kind, code:code,
        createdAt: DateTime.utc(2026,12,1),
        expiresAt: DateTime.utc(2026,12,8),
        readAt: seen ? DateTime.utc(2026,12,1,1) : null);

  D2InboxState snapshot(String lang) => D2InboxState(
    proactivityEnabled: enabled, locale: lang,
    noticeVersion: 'd2.inapp.proactivity.2026-11-08.v1',
    noticeDigest: List.filled(64, lang == 'ar' ? 'b' : 'a').join(),
    noticeText: lang == 'ar'
      ? 'معلومات اختيارية غير طبية. لا إشعارات خارج التطبيق.'
      : 'Informations facultatives non médicales. Aucun envoi externe.',
    items: [
      if (!deleted) item(owner == 1 ? 8 : 18, 'event',
        owner == 1 ? 'ai_consent_given' : 'ai_consent_withdrawn', read),
      if (enabled) item(9,'proactive','language_pref_available',proactiveRead),
    ],
  );
  @override
  Future<D2InboxState> inbox(String lang) async {
    calls++;
    actions.add('inbox:$owner:$lang');
    if (fail) { fail = false; throw StateError('synthetic outage'); }
    final state = snapshot(lang);
    if (!hold) return state;
    final c = Completer<D2InboxState>();
    pending[calls] = c;
    frozen[calls] = state;
    return c.future;
  }
  void release(int id) {
    final c = pending.remove(id);
    final s = frozen.remove(id);
    if(c == null || s == null) throw StateError('missing pending response');
    c.complete(s);
  }
  @override
  Future<D2InboxState> enable(D2InboxState accepted) async {
    actions.add('enable:$owner:${accepted.locale}');
    enabled = true;
    final state = snapshot(accepted.locale);
    if (!holdMutation) return state;
    final c = Completer<D2InboxState>();
    mutation = c;
    frozenMutation = state;
    return c.future;
  }
  @override
  Future<D2InboxState> disable(String lang) async {
    actions.add('disable:$owner:$lang'); enabled=false; return snapshot(lang);
  }
  @override
  Future<D2InboxState> readOne(int id, String lang) async {
    actions.add('read:$id'); if (id == 9) { proactiveRead=true; } else { read=true; }
    return snapshot(lang);
  }
  @override
  Future<D2InboxState> readAll(String lang) async {
    actions.add('read-all'); read=true; proactiveRead=true; return snapshot(lang);
  }
  @override
  Future<D2InboxState> deleteOne(int id, String lang) async {
    actions.add('delete:$id'); if(id == 9) { enabled=false; } else { deleted=true; }
    return snapshot(lang);
  }
}

Map<String,Object?> inspect() {
  final out=<String,Object?>{'errors':List.of(errors),'calls':gateway.calls,
    'actions':List.of(gateway.actions),'owner':gateway.owner,
    'pending':gateway.pending.keys.toList(),'enabled':gateway.enabled,
    'locale':locale.value,'mutationPending':gateway.mutation!=null};
  final paragraphs=<Map<String,Object?>>[];
  out['paragraphs']=paragraphs;
  void visit(Element e) {
    final w=e.widget;
    String? name;
    final key=w.key;
    if (key is ValueKey<String> && (key.value.startsWith('d2-') || key.value=='amina-page-exit' || key.value=='d8-home')) name=key.value;
    if (w is AlertDialog) name='dialog';
    if (w is ListView) name='scrollViewport';
    if (w is FilledButton && w.child is Text) name='button:${(w.child as Text).data}';
    if (w is TextButton && w.child is Text && name==null) name='button:${(w.child as Text).data}';
    if (w is OutlinedButton && w.child is Text) name='button:${(w.child as Text).data}';
    if (w is IconButton && w.tooltip!=null && name==null) {
      String? card;
      e.visitAncestorElements((a) {
        final k=a.widget.key;
        if(k is ValueKey<String> && k.value.startsWith('d2-notice-')) {card=k.value;return false;}
        return true;
      });
      if(card!=null) name='$card:${w.tooltip}';
    }
    if (w is D2LiveNotificationsScreen || w is D2NotificationsScreen) {
      out['direction']=Directionality.of(e).name;
      out['scale']=MediaQuery.textScalerOf(e).scale(16)/16;
    }
    final r=e.findRenderObject();
    if(r is RenderBox && r.attached && r.hasSize) {
      final p=r.localToGlobal(Offset.zero);
      if(p.dx.isFinite && p.dy.isFinite) {
        final bounds=<String,Object?>{'x':p.dx,'y':p.dy,'w':r.size.width,'h':r.size.height};
        if(name!=null) out[name]={...bounds,
          if(w is SwitchListTile) 'value':w.value,
          if(w is SwitchListTile) 'enabled':w.onChanged!=null,
          if(w is IconButton) 'enabled':w.onPressed!=null,
        };
        if(w is Text && r is RenderParagraph) paragraphs.add({...bounds,'text':w.data??'','exceeded':r.didExceedMaxLines});
      }
    }
    e.visitChildren(visit);
  }
  final root=WidgetsBinding.instance.rootElement;
  if(root!=null) visit(root);
  return out;
}

void mount(String lang,String mode,bool large) {
  gateway=Fixture(mode=='race',mode=='outage');
  gateway.holdMutation=mode=='adversarial-mutation';
  locale=ValueNotifier(lang);
  rebuild=ValueNotifier(0);
  semantics=SemanticsBinding.instance.ensureSemantics();
  final router=GoRouter(initialLocation:'/notifications',routes:[
    GoRoute(path:'/notifications',builder:(_,__) => mode=='shell'
      ? const D2NotificationsScreen()
      : ValueListenableBuilder<int>(valueListenable:rebuild,
          builder:(_,__,___)=>D2LiveNotificationsScreen(gateway:gateway))),
    GoRoute(path:'/dashboard',builder:(_,__) => const Scaffold(body:Center(child:Text('Fixture home',key:Key('d8-home'))))),
  ]);
  final base=AminaVisualLanguage.harmonize(AminaTheme.light);
  runApp(ValueListenableBuilder<String>(valueListenable:locale,builder:(_,lang,__) {
    final family=lang=='ar'?'NotoSansArabic':'Inter';
    return MaterialApp.router(routerConfig:router,locale:Locale(lang),
      localizationsDelegates:AppLocalizations.localizationsDelegates,
      supportedLocales:AppLocalizations.supportedLocales,
      builder:(context,child)=>MediaQuery(data:MediaQuery.of(context).copyWith(
        textScaler:TextScaler.linear(large?2:1)),child:child!),
      theme:base.copyWith(textTheme:base.textTheme.apply(fontFamily:family,
        fontFamilyFallback:kOfflineFontFallbacks),primaryTextTheme:base.primaryTextTheme.apply(
        fontFamily:family,fontFamilyFallback:kOfflineFontFallbacks)),
      debugShowCheckedModeBanner:false);
  }));
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError=(d){errors.add(d.exceptionAsString());FlutterError.presentError(d);};
  _mount=((JSString lang,JSString mode,JSBoolean large)=>mount(lang.toDart,mode.toDart,large.toDart)).toJS;
  _read=(()=>jsonEncode(inspect()).toJS).toJS;
  _change=((JSString lang,JSBoolean swap){
    if(swap.toDart){AuthEpoch.advance();gateway.owner=2;}
    locale.value=lang.toDart;
  }).toJS;
  _swap=((JSBoolean notify){
    AuthEpoch.advance();
    gateway.owner=gateway.owner==1?2:1;
    gateway.enabled=false;
    gateway.deleted=false;
    gateway.read=false;
    gateway.proactiveRead=false;
    if(notify.toDart) rebuild.value++;
  }).toJS;
  _releaseMutation=(() {
    final c=gateway.mutation;
    final snapshot=gateway.frozenMutation;
    if(c==null || snapshot==null) throw StateError('missing delayed mutation');
    gateway.mutation=null;
    gateway.frozenMutation=null;
    c.complete(snapshot);
  }).toJS;
  _release=((JSNumber id)=>gateway.release(id.toDartInt)).toJS;
  _fail=(()=>gateway.fail=true).toJS;
}
