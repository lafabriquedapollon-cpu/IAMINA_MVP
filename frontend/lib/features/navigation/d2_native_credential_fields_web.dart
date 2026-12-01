import 'dart:js_interop';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:web/web.dart' as web;

/// Experimental Web-only editing surface. Browser-native controls are the
/// editor; Dart controllers are volatile mirrors for the existing D2 gate.
/// No browser form action, credential storage, remote requests or auth logic.
class D2NativeCredentialFields extends StatefulWidget {
  const D2NativeCredentialFields({
    super.key, required this.email, required this.password,
    required this.emailLabel, required this.passwordLabel,
    required this.enabled, required this.register, required this.onSubmit,
    required this.beforeFocus, required this.afterFocus,
  });
  final TextEditingController email, password;
  final String emailLabel, passwordLabel;
  final bool enabled, register;
  final VoidCallback onSubmit;
  final FocusNode beforeFocus, afterFocus;
  @override
  D2NativeCredentialFieldsState createState() => D2NativeCredentialFieldsState();
}

class D2NativeCredentialFieldsState extends State<D2NativeCredentialFields> {
  web.HTMLElement? _root;
  web.HTMLInputElement? _email, _password;
  web.HTMLElement? _emailLabel, _passwordLabel;
  final _listeners = <void Function()>[];
  bool _reading = false;
  bool _composing = false;
  final _editingFocus = FocusNode(debugLabel: 'd2-native-editing', skipTraversal: true);

  // Flutter receives Web key events in the window capture phase. A native
  // input's own listener is too late when Flutter consumes Tab. Bridge only
  // adjacent controls in this mounted form, including its Flutter buttons.
  KeyEventResult _handleNativeTab(KeyEvent event) {
    if (!mounted || !widget.enabled || _composing ||
        event is! KeyDownEvent || event.logicalKey != LogicalKeyboardKey.tab) {
      return KeyEventResult.ignored;
    }
    final keyboard = HardwareKeyboard.instance;
    if (keyboard.isAltPressed || keyboard.isControlPressed || keyboard.isMetaPressed) {
      return KeyEventResult.ignored;
    }
    final active = web.document.activeElement;
    final email = _email, password = _password;
    if (email == null || password == null || email.disabled || password.disabled) {
      return KeyEventResult.ignored;
    }
    final reverse = keyboard.isShiftPressed;
    // DOM ownership wins over Flutter's retained focus while editing.
    if (active == email) {
      if (reverse) {
        if (!widget.beforeFocus.canRequestFocus || widget.beforeFocus.context == null) {
          return KeyEventResult.ignored;
        }
        widget.beforeFocus.requestFocus();
      } else {
        password.focus();
      }
      return KeyEventResult.handled;
    }
    if (active == password) {
      if (reverse) {
        email.focus();
      } else {
        if (!widget.afterFocus.canRequestFocus || widget.afterFocus.context == null) {
          return KeyEventResult.ignored;
        }
        widget.afterFocus.requestFocus();
      }
      return KeyEventResult.handled;
    }
    // Do not divert keys from another native editor or from unrelated
    // Flutter controls. Only the exact adjacent Flutter focus nodes qualify.
    if (active?.tagName == 'INPUT' || active?.tagName == 'TEXTAREA' ||
        active?.tagName == 'SELECT' || active?.getAttribute('contenteditable') == 'true') {
      return KeyEventResult.ignored;
    }
    if (widget.beforeFocus.hasPrimaryFocus && !reverse) {
      email.focus();
      return KeyEventResult.handled;
    }
    if (widget.afterFocus.hasPrimaryFocus && reverse) {
      password.focus();
      return KeyEventResult.handled;
    }
    return KeyEventResult.ignored;
  }

  @override
  void initState() {
    super.initState();
    FocusManager.instance.addEarlyKeyEventHandler(_handleNativeTab);
    widget.email.addListener(_writeMirrors);
    widget.password.addListener(_writeMirrors);
  }

  void _listen(web.HTMLInputElement input, String type, void Function(web.Event) fn) {
    final callback = fn.toJS;
    input.addEventListener(type, callback);
    _listeners.add(() => input.removeEventListener(type, callback));
  }

  // Only actual input/change events, or explicit submit, mirror DOM to Dart.
  // Avoid rewriting the DOM during user editing, including IME composition.
  void _readMirrors() {
    final email = _email, password = _password;
    if (!mounted || !widget.enabled || email == null || password == null) return;
    _reading = true;
    try {
      if (widget.email.text != email.value) widget.email.text = email.value;
      if (widget.password.text != password.value) widget.password.text = password.value;
    } finally {
      _reading = false;
    }
  }

  void _writeMirrors() {
    if (_reading) return;
    final email = _email, password = _password;
    if (email != null && email.value != widget.email.text) {
      email.value = widget.email.text;
    }
    if (password != null && password.value != widget.password.text) {
      password.value = widget.password.text;
    }
  }

  bool syncBeforeSubmit() {
    if (!mounted || !widget.enabled || _email == null || _password == null) return false;
    _readMirrors();
    return true;
  }

  String _css(Color color) =>
      '#${(color.toARGB32() & 0xffffff).toRadixString(16).padLeft(6, '0')}';

  void _refresh() {
    final root = _root;
    if (root == null) return;
    final theme = Theme.of(context);
    final decoration = theme.inputDecorationTheme;
    final colors = theme.colorScheme;
    final border = decoration.enabledBorder;
    final outline = border is OutlineInputBorder ? border : null;
    final radius = outline?.borderRadius.topLeft.x ?? 12.0;
    final borderColor = outline?.borderSide.color ?? colors.outline;
    final labelColor = decoration.labelStyle?.color ?? colors.onSurface;
    final fill = decoration.fillColor ?? colors.surface;
    final direction = Directionality.of(context) == TextDirection.rtl ? 'rtl' : 'ltr';
    root.setAttribute('dir', direction);
    root.style.cssText = 'box-sizing:border-box;width:100%;height:100%;'
        'display:flex;flex-direction:column;gap:8px;padding:3px;'
        'font-family:system-ui,sans-serif;color:${_css(labelColor)};'
        '--d2-focus-ring:${_css(colors.onSurface)};';
    for (final label in [_emailLabel, _passwordLabel]) {
      label?.style.cssText = 'display:block;font-size:13px;font-weight:600;line-height:18px;';
    }
    _emailLabel?.textContent = widget.emailLabel;
    _passwordLabel?.textContent = widget.passwordLabel;
    for (final input in [_email, _password]) {
      if (input == null) continue;
      input.disabled = !widget.enabled;
      input.style.cssText = 'box-sizing:border-box;width:100%;height:44px;'
          'font:16px system-ui,sans-serif;direction:ltr;'
          'padding:10px 12px;border:1px solid ${_css(borderColor)};'
          'border-radius:${radius}px;background:${_css(fill)};'
          'color:${_css(colors.onSurface)};outline-offset:1px;';
    }
    _password?.setAttribute('autocomplete', widget.register ? 'new-password' : 'current-password');
  }

  void _create(Object element) {
    if (!mounted) return;
    final root = element as web.HTMLElement;
    _root = root;
    root.setAttribute('data-d2-native-group', '');
    // Scope the purely visual rule to this native group. The browser paints
    // focus without rewriting inputs or labels during focus/blur.
    final style = web.document.createElement('style');
    style.textContent = '[data-d2-native-group] input[data-d2-native]:focus'
        '{outline:2px solid var(--d2-focus-ring);outline-offset:1px;}';
    root.appendChild(style);
    web.HTMLInputElement field(String type, bool email) {
      final group = web.document.createElement('label') as web.HTMLElement;
      group.style.cssText = 'display:flex;flex-direction:column;gap:2px;';
      final label = web.document.createElement('span') as web.HTMLElement;
      final input = web.document.createElement('input') as web.HTMLInputElement;
      input.type = type;
      input.spellcheck = false;
      input.setAttribute('autocapitalize', 'none');
      input.setAttribute('autocorrect', 'off');
      input.setAttribute('autocomplete', email ? 'username' : 'current-password');
      input.setAttribute('data-d2-native', email ? 'email' : 'password');
      group.appendChild(label);
      group.appendChild(input);
      root.appendChild(group);
      if (email) { _emailLabel = label; } else { _passwordLabel = label; }
      _listen(input, 'focus', (_) {
        if (mounted && widget.enabled) _editingFocus.requestFocus();
      });
      _listen(input, 'input', (_) => _readMirrors());
      _listen(input, 'change', (_) => _readMirrors());
      _listen(input, 'compositionstart', (_) => _composing = true);
      _listen(input, 'compositionend', (_) => _composing = false);
      _listen(input, 'blur', (_) => _composing = false);
      _listen(input, 'keydown', (event) {
        final key = event as web.KeyboardEvent;
        if (key.isComposing || !widget.enabled) return;
        // Flutter and the platform view have separate keyboard traversal.
        // Handle only transitions within this two-input group, leaving
        // the outer boundaries to normal browser/Flutter traversal.
        if (key.key == 'Tab' && !key.altKey && !key.ctrlKey && !key.metaKey) {
          if ((email && !key.shiftKey) || (!email && key.shiftKey)) {
            final next = email ? _password : _email;
            if (next == null || next.disabled) return;
            event.preventDefault();
            event.stopImmediatePropagation();
            next.focus();
          }
          return;
        }
        if (key.key != 'Enter' || key.altKey || key.ctrlKey || key.metaKey) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (email) {
          _password?.focus();
        } else {
          widget.onSubmit();
        }
      });
      return input;
    }
    _email = field('email', true);
    _password = field('password', false);
    _writeMirrors();
    _refresh();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _refresh();
  }

  @override
  void didUpdateWidget(covariant D2NativeCredentialFields oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.email != widget.email || oldWidget.password != widget.password) {
      oldWidget.email.removeListener(_writeMirrors);
      oldWidget.password.removeListener(_writeMirrors);
      widget.email.addListener(_writeMirrors);
      widget.password.addListener(_writeMirrors);
      _writeMirrors();
    }
    _refresh();
  }

  @override
  void dispose() {
    FocusManager.instance.removeEarlyKeyEventHandler(_handleNativeTab);
    widget.email.removeListener(_writeMirrors);
    widget.password.removeListener(_writeMirrors);
    for (final remove in _listeners) { remove(); }
    _listeners.clear();
    _email?.value = '';
    _password?.value = '';
    _root?.textContent = '';
    _email = null;
    _password = null;
    _root = null;
    _editingFocus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Focus(
    focusNode: _editingFocus,
    includeSemantics: false,
    skipTraversal: true,
    child: SizedBox(
      height: 144,
      child: HtmlElementView.fromTagName(tagName: 'div', onElementCreated: _create),
    ),
  );
}
