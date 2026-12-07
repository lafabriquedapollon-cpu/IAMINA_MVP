import 'dart:async';
import 'dart:js_interop';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:web/web.dart' as web;

// Diagnostic candidate: real form, same controller and live step authority.
// No clinical arithmetic or persistence inside the DOM adapter.
Widget? buildD22NativeEditor({
  required TextEditingController controller, required String unit,
  required bool stacked, required bool enabled, required bool Function() canEdit,
  required FocusNode before, required FocusNode after,
  required bool lowerEnabled, required bool upperEnabled,
  required ValueChanged<String> onChanged, required ValueChanged<int> onStep,
  required String fieldLabel, required String minusLabel, required String plusLabel,
}) => _Editor(controller:controller,unit:unit,stacked:stacked,enabled:enabled,
    canEdit:canEdit,before:before,after:after,lowerEnabled:lowerEnabled,
    upperEnabled:upperEnabled,onChanged:onChanged,onStep:onStep,
    fieldLabel:fieldLabel,minusLabel:minusLabel,plusLabel:plusLabel);

class _Editor extends StatefulWidget {
  const _Editor({required this.controller,required this.unit,required this.stacked,
    required this.enabled,required this.canEdit,required this.before,required this.after,
    required this.lowerEnabled,required this.upperEnabled,required this.onChanged,
    required this.onStep,required this.fieldLabel,required this.minusLabel,required this.plusLabel});
  final TextEditingController controller;
  final String unit,fieldLabel,minusLabel,plusLabel;
  final bool stacked,enabled,lowerEnabled,upperEnabled;
  final bool Function() canEdit;
  final FocusNode before,after;
  final ValueChanged<String> onChanged;
  final ValueChanged<int> onStep;
  @override State<_Editor> createState()=>_EditorState();
}

class _EditorState extends State<_Editor> {
  web.HTMLElement? root, box, unitLabel;
  web.HTMLInputElement? field;
  web.HTMLButtonElement? minus,plus;
  ModalRoute<dynamic>? route;
  bool? lastStacked;
  web.HTMLButtonElement? pressedSpace;
  final _nativeOwner = FocusNode(debugLabel: 'd22-native-owner', skipTraversal: true);
  FocusNode? pending;
  bool? queuedReverse;
  Timer? abortTimer;
  bool ackScheduled=false;
  final formatter=FilteringTextInputFormatter.allow(RegExp(r'[0-9,.]'));
  late final OnKeyEventCallback early=routeKey;
  late final JSFunction focusListener=((web.Event e){
    if(allowed && pending==null && inside(deepActive()) &&
        _nativeOwner.canRequestFocus && !_nativeOwner.hasPrimaryFocus) {
      _nativeOwner.requestFocus();
    }
    scheduleAck();
  }).toJS;
  late final JSFunction cancelListener=((web.Event e){pressedSpace=null;cancelHandoff();}).toJS;
  late final JSFunction inputListener=((web.Event e){inputChanged();}).toJS;
  late final JSFunction minusListener=((web.Event e){step(-1);}).toJS;
  late final JSFunction plusListener=((web.Event e){step(1);}).toJS;
  bool get allowed=>mounted && widget.enabled && widget.canEdit() && (route?.isCurrent??true);
  web.Element? deepActive() {
    web.Element? active=web.document.activeElement;
    while(active?.shadowRoot?.activeElement!=null) active=active!.shadowRoot!.activeElement;
    return active;
  }
  bool inside(web.Element? e)=>e!=null&&(e==field||e==minus||e==plus);
  String boundaryId(FocusNode n)=>identical(n,widget.before)?'d22-boundary-before':'d22-boundary-after';
  bool isAck(FocusNode node) {
    final active=deepActive();
    if(!node.hasPrimaryFocus||inside(active)||!web.document.hasFocus()) return false;
    if(!SemanticsBinding.instance.semanticsEnabled)return true;
    // The engine may put the identifier on the semantic parent rather than
    // on the focusable child. Only the nearest identifier is authoritative.
    // Do not acknowledge arbitrary DOM or a native control in this island.
    if (active == null || active.tagName != 'FLT-SEMANTICS') return false;
    web.Element? current = active;
    for (var depth = 0; current != null && depth < 8; depth++) {
      if (current.hasAttribute('data-d22-island')) return false;
      final identifier = current.getAttribute('flt-semantics-identifier');
      if (identifier != null && identifier.isNotEmpty) {
        return current.tagName == 'FLT-SEMANTICS' &&
            identifier == boundaryId(node);
      }
      current = current.parentElement;
    }
    return false;
  }
  List<web.HTMLElement> get order {
    final f=field,m=minus,p=plus;
    if(f==null||m==null||p==null||f.disabled)return [];
    return widget.stacked
      ? <web.HTMLElement>[f,if(!m.disabled)m,if(!p.disabled)p]
      : <web.HTMLElement>[if(!m.disabled)m,f,if(!p.disabled)p];
  }
  void enterNative(web.HTMLElement target) {
    if(!allowed || !_nativeOwner.canRequestFocus || !target.isConnected)return;
    _nativeOwner.requestFocus();
    target.focus();
  }
  void cancelHandoff() {
    pending=null;queuedReverse=null;abortTimer?.cancel();abortTimer=null;
  }
  void scheduleAck() {
    if(pending==null||ackScheduled)return;
    ackScheduled=true;
    scheduleMicrotask((){
      ackScheduled=false;
      final node=pending;
      if(!allowed){cancelHandoff();return;}
      if(node==null||!isAck(node))return;
      final reverse=queuedReverse;
      cancelHandoff();
      if(reverse==null||!isAck(node))return;
      final controls=order;
      if(controls.isEmpty)return;
      if((identical(node,widget.before)&&!reverse)||(identical(node,widget.after)&&reverse)) {
        enterNative(reverse?controls.last:controls.first);
      } else {
        if(reverse){node.previousFocus();}else{node.nextFocus();}
      }
    });
  }
  void startHandoff(FocusNode node) {
    cancelHandoff();pending=node;
    abortTimer=Timer(const Duration(seconds:1),cancelHandoff);
    if(!SemanticsBinding.instance.semanticsEnabled) {
      final active=deepActive();
      if(active!=null&&inside(active))(active as web.HTMLElement).blur();
    }
    node.requestFocus();scheduleAck();
  }
  KeyEventResult routeKey(KeyEvent event) {
    if(!allowed||!(field?.isConnected??false)) {cancelHandoff();return KeyEventResult.ignored;}
    final active=deepActive();
    final own=inside(active);
    final keyboard=HardwareKeyboard.instance;
    final key=event.logicalKey;
    if(keyboard.isControlPressed||keyboard.isAltPressed||keyboard.isMetaPressed)return KeyEventResult.ignored;
    if(key==LogicalKeyboardKey.tab&&(event is KeyDownEvent||event is KeyRepeatEvent)) {
      final reverse=keyboard.isShiftPressed;
      if(pending!=null) {
        if(!own&&!isAck(pending!)){cancelHandoff();return KeyEventResult.ignored;}
        if(queuedReverse!=null&&event is! KeyRepeatEvent){cancelHandoff();return KeyEventResult.ignored;}
        queuedReverse??=reverse;scheduleAck();return KeyEventResult.handled;
      }
      final controls=order;
      if(controls.isEmpty)return KeyEventResult.ignored;
      final index=controls.indexWhere((e)=>e==active);
      if(own&&index>=0) {
        final next=index+(reverse?-1:1);
        if(next>=0&&next<controls.length){enterNative(controls[next]);}
        else{startHandoff(reverse?widget.before:widget.after);}
        return KeyEventResult.handled;
      }
      if(!own&&((!reverse&&isAck(widget.before))||(reverse&&isAck(widget.after)))) {
        enterNative(reverse?controls.last:controls.first);return KeyEventResult.handled;
      }
    }
    final button=active==minus?minus:active==plus?plus:null;
    if(button!=null&&!button.disabled&&(key==LogicalKeyboardKey.space||key==LogicalKeyboardKey.enter)) {
      if(key==LogicalKeyboardKey.space) {
        if(event is KeyDownEvent)pressedSpace=button;
        if(event is KeyUpEvent){if(pressedSpace==button)button.click();pressedSpace=null;}
      }else if(event is KeyDownEvent){button.click();}
      return KeyEventResult.handled;
    }
    if(key==LogicalKeyboardKey.space&&event is KeyUpEvent)pressedSpace=null;
    return KeyEventResult.ignored;
  }
  @override void initState(){
    super.initState();
    widget.controller.addListener(sync);
    FocusManager.instance.addEarlyKeyEventHandler(early);
    FocusManager.instance.addListener(scheduleAck);
    web.window.addEventListener('focusin',focusListener,true.toJS);
    web.window.addEventListener('pointerdown',cancelListener,true.toJS);
    web.window.addEventListener('blur',cancelListener,false.toJS);
  }
  @override void didChangeDependencies(){
    super.didChangeDependencies();route=ModalRoute.of(context);sync();
  }
  @override void didUpdateWidget(covariant _Editor old){
    super.didUpdateWidget(old);
    if(old.controller!=widget.controller){old.controller.removeListener(sync);widget.controller.addListener(sync);}
    if(old.before!=widget.before||old.after!=widget.after)cancelHandoff();
    sync();
  }
  @override void dispose(){
    cancelHandoff();pressedSpace=null;
    widget.controller.removeListener(sync);
    FocusManager.instance.removeEarlyKeyEventHandler(early);
    FocusManager.instance.removeListener(scheduleAck);
    web.window.removeEventListener('focusin',focusListener,true.toJS);
    web.window.removeEventListener('pointerdown',cancelListener,true.toJS);
    web.window.removeEventListener('blur',cancelListener,false.toJS);
    field?.removeEventListener('input',inputListener);
    minus?.removeEventListener('click',minusListener);
    plus?.removeEventListener('click',plusListener);
    root?.setAttribute('inert','');
    root=null;field=null;minus=null;plus=null;
    _nativeOwner.dispose();
    super.dispose();
  }
  void inputChanged(){
    final f=field;
    if(f==null)return;
    if(!allowed){sync();return;}
    final raw=f.value;
    final value=formatter.formatEditUpdate(widget.controller.value,TextEditingValue(
      text:raw,selection:TextSelection(baseOffset:f.selectionStart??raw.length,
        extentOffset:f.selectionEnd??raw.length)));
    if(f.value!=value.text){
      f.value=value.text;
      f.setSelectionRange(value.selection.start,value.selection.end);
    }
    widget.controller.value=value;
    widget.onChanged(value.text);
  }
  void step(int direction){if(allowed)widget.onStep(direction);}
  void create(Object element){
    final r=element as web.HTMLElement;
    final f=web.document.createElement('input') as web.HTMLInputElement;
    final container=web.document.createElement('div') as web.HTMLElement;
    final caption=web.document.createElement('div') as web.HTMLElement;
    web.HTMLButtonElement button(String key,String glyph){
      final b=web.document.createElement('button') as web.HTMLButtonElement;
      b.type='button';b.textContent=glyph;b.setAttribute('data-d22-key',key);return b;
    }
    root=r;field=f;box=container;unitLabel=caption;
    minus=button('glucose-half-dial-minus','−');plus=button('glucose-half-dial-plus','+');
    r.setAttribute('dir','ltr');r.setAttribute('role','group');
    r.setAttribute('data-d22-island','true');
    f.type='text';f.inputMode='decimal';f.autocomplete='off';
    f.placeholder='—';f.setAttribute('data-d22-key','glucose-input');
    container.setAttribute('data-d22-key','glucose-half-dial-edit-center');
    caption.setAttribute('aria-hidden','true');
    container.appendChild(f);container.appendChild(caption);
    f.addEventListener('input',inputListener);
    minus!.addEventListener('click',minusListener);plus!.addEventListener('click',plusListener);
    lastStacked=null;sync();
  }
  String css(Color c)=>'rgba('+((c.r*255).round()).toString()+','+
      ((c.g*255).round()).toString()+','+((c.b*255).round()).toString()+','+c.a.toString()+')';
  void sync(){
    final r=root,f=field,m=minus,p=plus,b=box,u=unitLabel;
    if(r==null||f==null||m==null||p==null||b==null||u==null||!mounted)return;
    final current=route?.isCurrent??true;
    final edit=allowed;
    if(!edit){cancelHandoff();pressedSpace=null;}
    if(current){r.removeAttribute('inert');}else{r.setAttribute('inert','');}
    f.disabled=!edit;m.disabled=!edit||!widget.lowerEnabled;p.disabled=!edit||!widget.upperEnabled;
    f.setAttribute('aria-label',widget.fieldLabel+' '+widget.unit);
    m.setAttribute('aria-label',widget.minusLabel);p.setAttribute('aria-label',widget.plusLabel);
    r.setAttribute('aria-label',widget.fieldLabel);
    r.setAttribute('lang',Localizations.localeOf(context).languageCode);
    final value=widget.controller.value;
    if(f.value!=value.text){
      f.value=value.text;
      if(deepActive()==f&&value.selection.isValid){
        f.setSelectionRange(value.selection.start.clamp(0,value.text.length).toInt(),
          value.selection.end.clamp(0,value.text.length).toInt());
      }
    }
    final colors=Theme.of(context).colorScheme;
    final scale=MediaQuery.textScalerOf(context);
    final fg=css(colors.onSurface), bg=css(colors.surface), line=css(colors.outlineVariant);
    final large=scale.scale(39);
    r.style.cssText='box-sizing:border-box;width:100%;height:100%;display:grid;align-items:center;gap:8px;'+
      (widget.stacked?'grid-template-columns:1fr 1fr;grid-template-rows:1fr 48px;':'grid-template-columns:48px minmax(0,1fr) 48px;')+
      'visibility:'+(current?'visible':'hidden')+';pointer-events:'+(edit?'auto':'none')+';color:'+fg+';font-family:Arial,sans-serif;';
    b.style.cssText='box-sizing:border-box;min-width:0;border:1px solid '+line+
      ';background:'+bg+';border-radius:19px;padding:7px 10px 10px;text-align:center;'+
      (widget.stacked?'grid-column:1 / 3;':'');
    f.style.cssText='width:100%;min-width:0;box-sizing:border-box;text-align:center;background:transparent;border:0;color:'+fg+
      ';font-size:'+large.toString()+'px;font-weight:800;line-height:1.1;font-family:inherit;';
    u.textContent=widget.unit;u.style.cssText='margin-top:5px;font-size:'+scale.scale(12).toString()+'px;font-weight:700;color:'+css(colors.onSurfaceVariant)+';';
    for(final button in [m,p]){
      button.style.cssText='box-sizing:border-box;justify-self:center;width:48px;height:48px;border-radius:24px;border:1px solid '+line+
        ';background:'+bg+';color:'+fg+';font-size:24px;opacity:'+(button.disabled?'0.45':'1')+';';
    }
    if(lastStacked!=widget.stacked){
      final focused=deepActive();
      if(widget.stacked){r.appendChild(b);r.appendChild(m);r.appendChild(p);}
      else{r.appendChild(m);r.appendChild(b);r.appendChild(p);}
      lastStacked=widget.stacked;
      if(edit&&inside(focused)&&focused!=null)(focused as web.HTMLElement).focus();
    }
  }
  @override Widget build(BuildContext context){
    final scale=MediaQuery.textScalerOf(context);
    // Same visible unit, editor and 48px targets; no Flutter duplicate input.
    final height=scale.scale(39)*1.1+scale.scale(12)+31+(widget.stacked?56:0);
    return Focus(focusNode:_nativeOwner,includeSemantics:false,
      skipTraversal:true,canRequestFocus:widget.enabled,
      child:SizedBox(height:height,
        child:HtmlElementView.fromTagName(tagName:'div',onElementCreated:create)));
  }
}
