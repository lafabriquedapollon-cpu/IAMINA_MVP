import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'd2_guest_shell.dart';
import 'd2_native_credential_fields.dart';

typedef D2Authenticate = Future<bool> Function(String email, String password, bool register);

/// Candidate admission boundary. No DB, patient providers, API client, or
/// auth object is constructed by this widget. Only explicit form submission
/// invokes the injected authentication operation. The pending route is
/// volatile and never grants access to a protected route by itself.
class D2GuestEntry extends StatefulWidget {
  final D2Authenticate? authenticate;
  final bool registrationAvailable;
  // Optional return to guest after identity verification, not admission.
  final VoidCallback? onEndSession;
  /// Diagnostic candidate only; unchanged default production behavior.
  final bool nativeWebFields;

  const D2GuestEntry({
    super.key,
    this.authenticate,
    this.registrationAvailable = false,
    this.onEndSession,
    this.nativeWebFields = false,
  });

  @override
  State<D2GuestEntry> createState() => _D2GuestEntryState();
}

class _D2GuestEntryState extends State<D2GuestEntry> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _nativeFieldsKey = GlobalKey<D2NativeCredentialFieldsState>();
  final _cancelFocus = FocusNode(debugLabel: 'd2-native-cancel');
  final _submitFocus = FocusNode(debugLabel: 'd2-native-submit');
  bool get _useNativeFields => kIsWeb && widget.nativeWebFields;
  String? _pending;
  bool _register = false;
  bool _busy = false;
  bool _verified = false;
  bool _failed = false;

  String _t(String fr, String ar, String en) =>
      switch (Localizations.localeOf(context).languageCode) {
        'ar' => ar,
        'en' => en,
        _ => fr,
      };

  String? _pendingLabel() => switch (_pending) {
    '/ajouter' => _t('Ajouter une mesure', 'إضافة قياس', 'Add a measurement'),
    '/companion' => _t('Compagnon IA', 'المساعد الذكي', 'AI companion'),
    '/notifications' => _t('Notifications', 'الإشعارات', 'Notifications'),
    '/reminders' => _t('Rappels', 'التذكيرات', 'Reminders'),
    '/medications' => _t('Traitements', 'الأدوية', 'Medication'),
    '/cgm' => _t('Capteurs', 'أجهزة الاستشعار', 'Sensors'),
    '/summary' => _t('Voir mes rapports', 'عرض تقاريري', 'View my reports'),
    '/importer' => _t('Importer un document', 'استيراد مستند', 'Import a document'),
    '/profile' => _t('Accéder à mon profil', 'الوصول إلى ملفي', 'Access my profile'),
    _ => null,
  };

  void _request(String route) {
    setState(() {
      _pending = route;
      _register = false;
      _failed = false;
      _verified = false;
    });
  }

  void _cancel() {
    if (_busy || _verified) return;
    _email.clear();
    _password.clear();
    setState(() {
      _pending = null;
      _failed = false;
      _register = false;
    });
  }

  void _endSession() {
    if (!_verified || _busy || widget.onEndSession == null) return;
    widget.onEndSession!();
    if (!mounted) return;
    _email.clear();
    _password.clear();
    setState(() {
      _pending = null;
      _verified = false;
      _failed = false;
      _register = false;
    });
  }

  Future<void> _submit() async {
    final authenticate = widget.authenticate;
    if (_busy || _verified || authenticate == null || _pending == null ||
        (_register && !widget.registrationAvailable)) return;
    if (_useNativeFields && _nativeFieldsKey.currentState?.syncBeforeSubmit() != true) {
      setState(() => _failed = true);
      return;
    }
    final email = _email.text.trim();
    final password = _password.text;
    if (email.isEmpty || password.isEmpty) {
      setState(() => _failed = true);
      return;
    }
    setState(() {
      _busy = true;
      _failed = false;
    });
    bool verified = false;
    try {
      verified = await authenticate(email, password, _register);
    } catch (_) {
      verified = false;
    }
    if (!mounted) return;
    _password.clear();
    if (verified) _email.clear();
    setState(() {
      _busy = false;
      _verified = verified;
      _failed = !verified;
    });
  }

  @override
  void dispose() {
    _cancelFocus.dispose();
    _submitFocus.dispose();
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_pending == null) return D2GuestShell(onRequireIdentity: _request);
    final unavailable = widget.authenticate == null;
    final colors = Theme.of(context).colorScheme;
    ButtonStyle focusRing(Color color) => ButtonStyle(
      side: WidgetStateProperty.resolveWith<BorderSide?>((states) =>
        states.contains(WidgetState.focused) ? BorderSide(color: color, width: 2) : null),
    );
    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: false,
        title: Text(_t('Identification', 'تسجيل الدخول', 'Identity')),
        leading: !_busy && !_verified ? IconButton(
          key: const Key('d2-cancel'),
          focusNode: _useNativeFields ? _cancelFocus : null,
          style: _useNativeFields ? focusRing(colors.onSurface) : null,
          tooltip: _t('Retour', 'رجوع', 'Back'),
          onPressed: _cancel,
          icon: const Icon(Icons.arrow_back),
        ) : null,
      ),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: ListView(
              shrinkWrap: true,
              padding: const EdgeInsets.fromLTRB(24, 32, 24, 24),
              children: [
                Align(
                  alignment: AlignmentDirectional.centerStart,
                  child: CircleAvatar(
                    radius: 28,
                    backgroundColor: colors.primaryContainer,
                    foregroundColor: colors.onPrimaryContainer,
                    child: Icon(_verified ? Icons.lock_outline : Icons.person_outline, size: 28),
                  ),
                ),
                const SizedBox(height: 20),
                if (_verified) ...[
                  if (_pendingLabel() case final String action)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: Text(action, key: const Key('d2-pending-action'),
                        style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
                    ),
                  Text(
                    _t('Identité vérifiée. Ouverture du coffre indisponible tant que la sécurité locale n’est pas validée.',
                       'تم التحقق من الهوية. فتح المخزن غير متاح قبل التحقق من الأمان المحلي.',
                       'Identity verified. Vault access is unavailable until local security is validated.'),
                    key: const Key('d2-admission-blocked'),
                  ),
                  if (widget.onEndSession != null) ...[
                    const SizedBox(height: 16),
                    OutlinedButton(
                      key: const Key('d2-end-session'),
                      style: OutlinedButton.styleFrom(minimumSize: const Size(0, 52)),
                      onPressed: _endSession,
                      child: Text(_t('Se déconnecter', 'تسجيل الخروج', 'Sign out')),
                    ),
                  ],
                ] else ...[
                  Text(_t('Connectez-vous pour continuer cette action.', 'سجّل الدخول لمتابعة هذا الإجراء.', 'Sign in to continue this action.')),
                  const SizedBox(height: 16),
                  if (unavailable)
                    Text(_t('Connexion indisponible dans cette version de test.', 'تسجيل الدخول غير متاح في هذه النسخة التجريبية.', 'Sign-in unavailable in this test build.'))
                  else ...[
                    if (_useNativeFields)
                      D2NativeCredentialFields(
                        key: _nativeFieldsKey,
                        email: _email,
                        password: _password,
                        emailLabel: _t('E-mail', 'البريد الإلكتروني', 'Email'),
                        passwordLabel: _t('Mot de passe', 'كلمة المرور', 'Password'),
                        enabled: !_busy,
                        register: _register,
                        onSubmit: _submit,
                        beforeFocus: _cancelFocus,
                        afterFocus: _submitFocus,
                      )
                    else ...[
                    TextField(
                      key: const Key('d2-email'),
                      controller: _email,
                      enabled: !_busy,
                      keyboardType: TextInputType.emailAddress,
                      decoration: InputDecoration(labelText: _t('E-mail', 'البريد الإلكتروني', 'Email')),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      key: const Key('d2-password'),
                      controller: _password,
                      enabled: !_busy,
                      obscureText: true,
                      enableSuggestions: false,
                      autocorrect: false,
                      decoration: InputDecoration(labelText: _t('Mot de passe', 'كلمة المرور', 'Password')),
                    ),
                    ],
                    if (_failed)
                      Text(_t('Identification non confirmée. Réessayez.', 'لم يتم تأكيد الهوية. حاول مجددًا.', 'Identity not confirmed. Try again.'), key: const Key('d2-auth-failed')),
                    const SizedBox(height: 16),
                    FilledButton(
                      key: const Key('d2-submit'),
                      focusNode: _useNativeFields ? _submitFocus : null,
                      style: (_useNativeFields ? focusRing(colors.onPrimary) : const ButtonStyle()).copyWith(
                        minimumSize: const WidgetStatePropertyAll(Size(0, 52)),
                      ),
                      onPressed: _busy ? null : _submit,
                      child: Text(_register
                        ? _t('Créer un compte', 'إنشاء حساب', 'Create account')
                        : _t('Se connecter', 'تسجيل الدخول', 'Sign in')),
                    ),
                    if (widget.registrationAvailable)
                      TextButton(
                        key: const Key('d2-toggle-register'),
                        onPressed: _busy ? null : () => setState(() {
                          _register = !_register;
                          _password.clear();
                          _failed = false;
                        }),
                        child: Text(_register
                          ? _t('Compte existant', 'حساب موجود', 'Existing account')
                          : _t('Créer un compte', 'إنشاء حساب', 'Create account')),
                      ),
                  ],
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
