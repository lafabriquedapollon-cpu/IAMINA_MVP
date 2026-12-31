import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../core/theme/app_theme.dart';
import '../../core/localization/auth_localized_copy.dart';
import '../../data/drift/database.dart';
import '../../services/api_client.dart';
import '../../services/auth_service.dart';

class LoginScreen extends StatefulWidget {
  final bool syntheticLoginOnly;
  const LoginScreen({super.key, this.syntheticLoginOnly = false});
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  bool _obscure = true;
  bool _isLoading = false;
  String? _error;

  Future<void> _handleForgotPassword() async {
    final emailCtrl = TextEditingController(
      text: _emailCtrl.text.trim().isNotEmpty ? _emailCtrl.text.trim() : null,
    );
    final l10n = AppLocalizations.of(context)!;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) {
        final dl10n = AppLocalizations.of(ctx)!;
        return AlertDialog(
          title: Text(dl10n.resetPassword),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                dl10n.resetPasswordDescription,
                style: const TextStyle(fontSize: 13, height: 1.45),
              ),
              const SizedBox(height: 14),
              _Field(
                controller: emailCtrl,
                hint: dl10n.emailPlaceholder,
                keyboardType: TextInputType.emailAddress,
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: Text(dl10n.cancel),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              style: FilledButton.styleFrom(
                backgroundColor: AminaTheme.teal500,
              ),
              child: Text(dl10n.send),
            ),
          ],
        );
      },
    );
    if (confirmed != true || !mounted) return;
    final email = emailCtrl.text.trim();
    if (email.isEmpty) return;
    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      await context.read<AuthService>().sendPasswordResetEmail(email);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(l10n.resetEmailSent),
          backgroundColor: AminaTheme.teal600,
          behavior: SnackBarBehavior.floating,
        ),
      );
    } catch (_) {
      if (mounted) setState(() => _error = l10n.emailNotFound);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _handleSignup() async {
    final l10n = AppLocalizations.of(context)!;
    final emailCtrl = TextEditingController(text: _emailCtrl.text);
    final passwordCtrl = TextEditingController();
    final confirmCtrl = TextEditingController();
    bool obscure = true;
    String? validationError;
    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlgState) => AlertDialog(
          scrollable: true,
          title: const Text('Créer un compte'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              _FieldLabel(l10n.emailLabel),
              const SizedBox(height: 6),
              _Field(
                controller: emailCtrl,
                hint: l10n.emailPlaceholder,
                keyboardType: TextInputType.emailAddress,
              ),
              const SizedBox(height: 12),
              _FieldLabel(l10n.passwordLabel),
              const SizedBox(height: 6),
              _Field(
                controller: passwordCtrl,
                hint: '••••••••  (min. 8 caractères)',
                obscureText: obscure,
                suffix: IconButton(
                  onPressed: () => setDlgState(() => obscure = !obscure),
                  icon: Icon(
                    obscure
                        ? Icons.visibility_off_outlined
                        : Icons.visibility_outlined,
                    size: 16,
                  ),
                ),
              ),
              const SizedBox(height: 12),
              const _FieldLabel('Confirmer le mot de passe'),
              const SizedBox(height: 6),
              _Field(
                controller: confirmCtrl,
                hint: '••••••••',
                obscureText: obscure,
              ),
              if (validationError != null) ...[
                const SizedBox(height: 12),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    validationError!,
                    key: const Key('signup-validation-feedback'),
                    style: TextStyle(
                      color: Theme.of(ctx).colorScheme.error,
                      fontSize: 13,
                      height: 1.4,
                    ),
                  ),
                ),
              ],
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: Text(l10n.cancel),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: AminaTheme.teal500,
              ),
              onPressed: () async {
                final email = emailCtrl.text.trim();
                final password = passwordCtrl.text;
                final confirm = confirmCtrl.text;
                if (email.isEmpty || password.isEmpty || confirm.isEmpty) {
                  setDlgState(() => validationError =
                      'Renseignez les trois champs pour créer votre compte.');
                  return;
                }
                if (password != confirm) {
                  setDlgState(() => validationError =
                      'Les mots de passe ne correspondent pas.');
                  return;
                }
                Navigator.pop(ctx);
                setState(() {
                  _isLoading = true;
                  _error = null;
                });
                try {
                  await context.read<AuthService>().registerWithEmail(
                    email,
                    password,
                  );
                  if (mounted && !kD1ProtectedRegistrationReviewEnabled) context.go('/onboarding');
                } catch (error) {
                  if (mounted) {
                    final message = switch (error) {
                      RegistrationCreatedPasskeyPending() =>
                        'Compte créé. L’enrôlement par passkey reste indisponible ici : aucun accès n’est ouvert. Ne recréez pas le compte.',
                      RegistrationFailure(
                        code: RegistrationFailureCode.weakPassword,
                      ) =>
                        'Mot de passe trop faible : utilisez au moins 8 caractères, évitez un mot de passe courant, uniquement numérique ou trop proche de votre e-mail.',
                      RegistrationFailure(
                        code: RegistrationFailureCode.accountExists,
                      ) =>
                        kD1ProtectedRegistrationReviewEnabled
                          ? 'Un compte existe déjà. Ne le recréez pas : la connexion et la récupération restent indisponibles ici.'
                          : 'Un compte existe déjà avec cette adresse e-mail. Connectez-vous ou utilisez « Mot de passe oublié ».',
                      RegistrationFailure(
                        code: RegistrationFailureCode.outcomeUnverified,
                      ) =>
                        kD1ProtectedRegistrationReviewEnabled
                          ? 'Résultat de l’inscription non confirmé. Ne recréez pas le compte : la connexion et la récupération restent indisponibles ici.'
                          : 'Résultat de l’inscription non confirmé. Ne recréez pas le compte : connectez-vous ou utilisez « Mot de passe oublié ».',
                      RegistrationFailure(
                        code: RegistrationFailureCode.inputRefused,
                      ) =>
                        'Inscription refusée : vérifiez l’adresse e-mail et le mot de passe.',
                      RegistrationFailure(
                        code: RegistrationFailureCode.phaseUnavailable,
                      ) =>
                        'Inscription indisponible dans cette phase. Actualisez la page : ne recréez pas le compte.',
                      RegistrationFailure(
                        code: RegistrationFailureCode.rateLimited,
                      ) =>
                        'Trop de demandes. Attendez avant de poursuivre.',
                      _ =>
                        'Échec de la création du compte — vérifiez votre connexion puis réessayez.',
                    };
                    setState(() => _error = message);
                  }
                } finally {
                  if (mounted) setState(() => _isLoading = false);
                }
              },
              child: const Text('Créer'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _handleLogin({bool isDemo = false}) async {
    if (kD1ProtectedRegistrationReviewEnabled) return;
    setState(() {
      _isLoading = true;
      _error = null;
    });
    final auth = context.read<AuthService>();
    final db = context.read<AppDatabase>();
    final api = context.read<ApiClient>();
    try {
      if (isDemo) {
        await auth.signInAnonymously();
        if (!kOfflineDemo) {
          await api.seedDemoData(); // best-effort backend mirror
        }
        await db.seedDemoData(); // complete local dataset before navigation
      } else {
        await auth.signInWithEmail(_emailCtrl.text.trim(), _passwordCtrl.text);
      }
      if (mounted) context.go('/dashboard');
    } on AuthCredentialsRejected {
      if (mounted) {
        setState(() => _error = AppLocalizations.of(context)!.loginError);
      }
    } catch (_) {
      if (mounted) {
        setState(() =>
            _error = AppLocalizations.of(context)!.accountSignInUnavailable);
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final fr = Localizations.localeOf(context).languageCode == 'fr';
    return Scaffold(
      backgroundColor: AminaTheme.bg(context),
      body: Stack(
        fit: StackFit.expand,
        children: [
          const _LoginBackdrop(),
          const _BottomWave(),
          SafeArea(
            child: SingleChildScrollView(
              padding: const EdgeInsetsDirectional.fromSTEB(26, 24, 26, 15),
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 390),
                  child: Column(
                    children: [
                      const _Brand(),
                      const SizedBox(height: 64),
                      _LoginCard(
                        emailCtrl: _emailCtrl,
                        passwordCtrl: _passwordCtrl,
                        obscure: _obscure,
                        onToggleObscure: () =>
                            setState(() => _obscure = !_obscure),
                        error: _error,
                        isLoading: _isLoading,
                        onSubmit: _handleLogin,
                        onForgotPassword: _handleForgotPassword,
                        onDemo: () => _handleLogin(isDemo: true),
                        onSignup: _handleSignup,
                        syntheticLoginOnly: widget.syntheticLoginOnly,
                        welcome: fr ? 'Bienvenue' : l10n.welcome,
                        subtitle: fr
                            ? 'Connectez-vous pour accéder à votre compagnon intelligent du diabète'
                            : l10n.loginSubtitle,
                        demoLabel: fr ? 'Accès démo' : l10n.demoAccess,
                      ),
                      const SizedBox(height: 14),
                      _Footer(
                        label: fr
                            ? 'Vos données de santé sont sécurisées et confidentielles.'
                            : l10n.dataPrivacyNote,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _LoginBackdrop extends StatelessWidget {
  const _LoginBackdrop();
  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      child: CustomPaint(
        painter: _LoginBackdropPainter(isDark: AminaTheme.isDark(context)),
      ),
    );
  }
}

class _BottomWave extends StatelessWidget {
  const _BottomWave();
  @override
  Widget build(BuildContext context) {
    if (AminaTheme.isDark(context)) return const SizedBox.shrink();
    return Align(
      alignment: Alignment.bottomCenter,
      child: IgnorePointer(
        child: ClipPath(
          clipper: const _BottomWaveClipper(),
          child: Container(
            height: 90,
            decoration: const BoxDecoration(
              gradient: LinearGradient(
                colors: [Color(0xFFDDF8F3), Color(0xFFA8E9DE)],
                begin: AlignmentDirectional.topStart,
                end: AlignmentDirectional.bottomEnd,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _BottomWaveClipper extends CustomClipper<Path> {
  const _BottomWaveClipper();
  @override
  Path getClip(Size size) => Path()
    ..moveTo(0, size.height * .45)
    ..cubicTo(
      size.width * .20,
      size.height * .32,
      size.width * .43,
      size.height * .78,
      size.width * .66,
      size.height * .52,
    )
    ..cubicTo(
      size.width * .82,
      size.height * .34,
      size.width * .94,
      size.height * .18,
      size.width,
      size.height * .14,
    )
    ..lineTo(size.width, size.height)
    ..lineTo(0, size.height)
    ..close();

  @override
  bool shouldReclip(covariant _BottomWaveClipper oldClipper) => false;
}

class _LoginBackdropPainter extends CustomPainter {
  final bool isDark;
  const _LoginBackdropPainter({required this.isDark});
  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = isDark ? AminaTheme.darkPaper : AminaTheme.paper,
    );
    if (isDark) return;
    void glow(Offset center, double radius, Color color) {
      canvas.drawCircle(
        center,
        radius,
        Paint()
          ..shader = RadialGradient(
            colors: [color, color.withValues(alpha: .16), Colors.transparent],
            stops: const [0, .48, 1],
          ).createShader(Rect.fromCircle(center: center, radius: radius)),
      );
    }

    glow(
      Offset(-size.width * .08, size.height * .18),
      size.width * .38,
      const Color(0x4028D8C2),
    );
    glow(
      Offset(size.width * 1.04, size.height * .20),
      size.width * .24,
      const Color(0x3837E4D0),
    );
    glow(
      Offset(size.width * 1.00, size.height * .72),
      size.width * .22,
      const Color(0x2228D8C2),
    );
  }

  @override
  bool shouldRepaint(covariant _LoginBackdropPainter oldDelegate) =>
      oldDelegate.isDark != isDark;
}

class _Brand extends StatelessWidget {
  const _Brand();
  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final logo = kIsWeb
        ? Image.network(
            'assets/assets/images/iamina_logo_vertical.png',
            fit: BoxFit.contain,
            webHtmlElementStrategy: WebHtmlElementStrategy.fallback,
            color: AminaTheme.isDark(context) ? Colors.white : null,
            colorBlendMode: BlendMode.srcIn,
            errorBuilder: (_, __, ___) => const _BrandFallback(),
          )
        : Image.asset(
            'assets/images/iamina_logo_vertical.png',
            fit: BoxFit.contain,
            filterQuality: FilterQuality.high,
            color: AminaTheme.isDark(context) ? Colors.white : null,
            colorBlendMode: BlendMode.srcIn,
            errorBuilder: (_, __, ___) => const _BrandFallback(),
          );
    return Semantics(
      label: l10n.appTitle,
      image: true,
      child: SizedBox(width: 140, height: 176, child: logo),
    );
  }
}

class _BrandFallback extends StatelessWidget {
  const _BrandFallback();
  @override
  Widget build(BuildContext context) {
    return const Column(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        Text(
          'IA',
          style: TextStyle(
            fontFamily: 'Georgia',
            fontSize: 58,
            height: .92,
            fontWeight: FontWeight.w600,
            color: Color(0xFF075A45),
          ),
        ),
        SizedBox(height: 6),
        Text(
          'آمينة',
          textDirection: TextDirection.rtl,
          style: TextStyle(
            fontSize: 35,
            height: 1,
            fontWeight: FontWeight.w500,
            color: Color(0xFF075A45),
          ),
        ),
      ],
    );
  }
}

class _LoginCard extends StatelessWidget {
  final TextEditingController emailCtrl;
  final TextEditingController passwordCtrl;
  final bool obscure;
  final VoidCallback onToggleObscure;
  final String? error;
  final bool isLoading;
  final void Function({bool isDemo}) onSubmit;
  final VoidCallback onForgotPassword;
  final VoidCallback onDemo;
  final VoidCallback onSignup;
  final bool syntheticLoginOnly;
  final String welcome;
  final String subtitle;
  final String demoLabel;
  const _LoginCard({
    required this.emailCtrl,
    required this.passwordCtrl,
    required this.obscure,
    required this.onToggleObscure,
    required this.error,
    required this.isLoading,
    required this.onSubmit,
    required this.onForgotPassword,
    required this.onDemo,
    required this.onSignup,
    required this.syntheticLoginOnly,
    required this.welcome,
    required this.subtitle,
    required this.demoLabel,
  });

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final dark = AminaTheme.isDark(context);
    return Container(
      padding: const EdgeInsetsDirectional.fromSTEB(26, 20, 26, 20),
      decoration: BoxDecoration(
        color: AminaTheme.surface(context).withValues(alpha: dark ? .98 : .975),
        borderRadius: BorderRadius.circular(24),
        border: Border.all(
          color: dark
              ? AminaTheme.divider(context).withValues(alpha: .58)
              : Colors.white.withValues(alpha: .90),
        ),
        boxShadow: dark
            ? AminaTheme.shadowDark
            : const [
                BoxShadow(
                  color: Color(0x1B11423A),
                  blurRadius: 32,
                  spreadRadius: -8,
                  offset: Offset(0, 15),
                ),
                BoxShadow(
                  color: Color(0x0D0D1A17),
                  blurRadius: 12,
                  spreadRadius: -4,
                  offset: Offset(0, 5),
                ),
              ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            welcome,
            style: TextStyle(
              fontFamily: 'Georgia',
              fontFamilyFallback: const ['Times New Roman', 'serif'],
              fontSize: 30,
              height: 1.08,
              fontWeight: FontWeight.w700,
              letterSpacing: -.7,
              color: dark ? AminaTheme.dark100 : const Color(0xFF073D31),
            ),
          ),
          const SizedBox(height: 6),
          Text(
            subtitle,
            style: TextStyle(
              fontSize: 13,
              height: 1.35,
              color: dark ? AminaTheme.dark300 : const Color(0xFF566B68),
            ),
          ),
          const SizedBox(height: 16),
          _FieldLabel(l10n.emailLabel),
          const SizedBox(height: 5),
          _Field(
            controller: emailCtrl,
            hint: l10n.emailPlaceholder,
            keyboardType: TextInputType.emailAddress,
            prefix: const Icon(Icons.mail_outline_rounded),
          ),
          const SizedBox(height: 15),
          _FieldLabel(l10n.passwordLabel),
          const SizedBox(height: 5),
          _Field(
            controller: passwordCtrl,
            hint: '••••••••••••',
            obscureText: obscure,
            prefix: const Icon(Icons.lock_outline_rounded),
            suffix: IconButton(
              onPressed: onToggleObscure,
              icon: Icon(
                obscure
                    ? Icons.visibility_outlined
                    : Icons.visibility_off_outlined,
                size: 19,
                color: AminaTheme.ink400,
              ),
            ),
            onSubmit: (_) => onSubmit(),
          ),
          if (!syntheticLoginOnly && !kD1ProtectedRegistrationReviewEnabled) Align(
            alignment: AlignmentDirectional.centerEnd,
            child: TextButton(
              onPressed: onForgotPassword,
              style: TextButton.styleFrom(
                padding: const EdgeInsetsDirectional.fromSTEB(6, 0, 0, 0),
                minimumSize: const Size(44, 32),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
              child: Text(
                l10n.forgotPassword,
                style: const TextStyle(
                  fontSize: 12.5,
                  color: Color(0xFF0B735F),
                  fontWeight: FontWeight.w500,
                ),
              ),
            ),
          ),
          if (error != null) ...[
            const SizedBox(height: 4),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
              decoration: BoxDecoration(
                color: AminaTheme.dangerBg,
                borderRadius: BorderRadius.circular(10),
              ),
              child: Row(
                children: [
                  const Icon(
                    Icons.error_outline,
                    size: 14,
                    color: AminaTheme.dangerFg,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      error!,
                      style: const TextStyle(
                        fontSize: 12,
                        color: AminaTheme.dangerFg,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
          const SizedBox(height: 13),
          if (!kD1ProtectedRegistrationReviewEnabled) _PrimaryLoginButton(
            isLoading: isLoading,
            label: l10n.signIn,
            onTap: () => onSubmit(),
          ),
          if (!syntheticLoginOnly && !kD1ProtectedRegistrationReviewEnabled) ...[
            const SizedBox(height: 6),
            _DividerOr(label: l10n.or),
            const SizedBox(height: 6),
            _DemoButton(isLoading: isLoading, label: demoLabel, onTap: onDemo),
            const SizedBox(height: 8),
          ],
          if (!syntheticLoginOnly || kD1ProtectedRegistrationReviewEnabled)
            _SignupRow(isLoading: isLoading, onTap: onSignup),
        ],
      ),
    );
  }
}

class _FieldLabel extends StatelessWidget {
  final String text;
  const _FieldLabel(this.text);
  @override
  Widget build(BuildContext context) {
    final dark = AminaTheme.isDark(context);
    return Text(
      text,
      style: TextStyle(
        fontSize: 13.2,
        fontWeight: FontWeight.w600,
        color: dark ? AminaTheme.dark200 : const Color(0xFF075A45),
      ),
    );
  }
}

class _Field extends StatelessWidget {
  final TextEditingController controller;
  final String hint;
  final bool obscureText;
  final TextInputType? keyboardType;
  final Widget? prefix;
  final Widget? suffix;
  final void Function(String)? onSubmit;
  const _Field({
    required this.controller,
    required this.hint,
    this.obscureText = false,
    this.keyboardType,
    this.prefix,
    this.suffix,
    this.onSubmit,
  });
  @override
  Widget build(BuildContext context) {
    final dark = AminaTheme.isDark(context);
    final iconColor = dark ? AminaTheme.dark300 : const Color(0xFF0B735F);
    return SizedBox(
      height: 36,
      child: TextField(
        controller: controller,
        obscureText: obscureText,
        keyboardType: keyboardType,
        onSubmitted: onSubmit,
        style: TextStyle(
          fontSize: 13.5,
          color: dark ? AminaTheme.dark100 : AminaTheme.ink900,
        ),
        decoration: InputDecoration(
          hintText: hint,
          hintStyle: TextStyle(
            color: AminaTheme.textSecondary(context),
            fontSize: 13.5,
          ),
          filled: true,
          fillColor: dark
              ? AminaTheme.darkCard
              : Colors.white.withValues(alpha: .92),
          contentPadding: const EdgeInsetsDirectional.fromSTEB(12, 8, 12, 8),
          prefixIcon: prefix == null
              ? null
              : IconTheme(
                  data: IconThemeData(size: 18, color: iconColor),
                  child: prefix!,
                ),
          prefixIconConstraints: const BoxConstraints(
            minWidth: 38,
            minHeight: 36,
          ),
          suffixIcon: suffix,
          suffixIconConstraints: const BoxConstraints(
            minWidth: 38,
            minHeight: 36,
          ),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(10),
            borderSide: const BorderSide(color: Color(0xFFC5CECC), width: 1.1),
          ),
          focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(10),
            borderSide: const BorderSide(color: AminaTheme.teal500, width: 1.4),
          ),
          errorBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(10),
            borderSide: const BorderSide(
              color: AminaTheme.dangerFg,
              width: 1.2,
            ),
          ),
        ),
      ),
    );
  }
}

class _PrimaryLoginButton extends StatelessWidget {
  final bool isLoading;
  final String label;
  final VoidCallback onTap;
  const _PrimaryLoginButton({
    required this.isLoading,
    required this.label,
    required this.onTap,
  });
  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: const RadialGradient(
          center: Alignment(0, -0.65),
          radius: 1.25,
          colors: [Color(0xFF087159), Color(0xFF04503F), Color(0xFF023A2E)],
          stops: [0, .62, 1],
        ),
        borderRadius: BorderRadius.circular(12),
        boxShadow: const [
          BoxShadow(
            color: Color(0x35034A39),
            blurRadius: 18,
            spreadRadius: -6,
            offset: Offset(0, 9),
          ),
        ],
      ),
      child: Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(12),
        child: InkWell(
          onTap: isLoading ? null : onTap,
          borderRadius: BorderRadius.circular(12),
          child: SizedBox(
            height: 42,
            child: Center(
              child: isLoading
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white,
                      ),
                    )
                  : Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(
                          Icons.lock_outline_rounded,
                          size: 17,
                          color: Colors.white,
                        ),
                        const SizedBox(width: 9),
                        Text(
                          label,
                          style: const TextStyle(
                            fontSize: 14.5,
                            fontWeight: FontWeight.w700,
                            color: Colors.white,
                          ),
                        ),
                      ],
                    ),
            ),
          ),
        ),
      ),
    );
  }
}

class _DividerOr extends StatelessWidget {
  final String label;
  const _DividerOr({required this.label});
  @override
  Widget build(BuildContext context) {
    final divider = AminaTheme.divider(context);
    return Row(
      children: [
        Expanded(child: Divider(color: divider, height: 1)),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 9),
          child: Container(
            width: 24,
            height: 24,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: AminaTheme.surface(context),
              shape: BoxShape.circle,
              border: Border.all(color: divider),
            ),
            child: Text(
              label,
              style: TextStyle(
                fontSize: 11,
                color: AminaTheme.textSecondary(context),
              ),
            ),
          ),
        ),
        Expanded(child: Divider(color: divider, height: 1)),
      ],
    );
  }
}

class _DemoButton extends StatelessWidget {
  final bool isLoading;
  final String label;
  final VoidCallback onTap;
  const _DemoButton({
    required this.isLoading,
    required this.label,
    required this.onTap,
  });
  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: double.infinity,
      height: 40,
      child: OutlinedButton.icon(
        onPressed: isLoading ? null : onTap,
        icon: const Icon(
          Icons.eco_outlined,
          size: 17,
          color: Color(0xFF075F4A),
        ),
        label: Text(
          label,
          style: const TextStyle(
            color: Color(0xFF075F4A),
            fontWeight: FontWeight.w700,
            fontSize: 13.5,
          ),
        ),
        style: OutlinedButton.styleFrom(
          side: const BorderSide(color: Color(0xFF0B735F), width: 1.15),
          backgroundColor: AminaTheme.surface(context).withValues(alpha: .88),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(12),
          ),
        ),
      ),
    );
  }
}

class _SignupRow extends StatelessWidget {
  final bool isLoading;
  final VoidCallback onTap;
  const _SignupRow({required this.isLoading, required this.onTap});
  @override
  Widget build(BuildContext context) {
    return Wrap(
      alignment: WrapAlignment.center,
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 2,
      children: [
        Text(
          'Pas encore de compte ?',
          style: TextStyle(
            fontSize: 12.8,
            color: AminaTheme.textSecondary(context),
          ),
        ),
        TextButton(
          onPressed: isLoading ? null : onTap,
          style: TextButton.styleFrom(
            minimumSize: const Size(44, 34),
            padding: const EdgeInsetsDirectional.fromSTEB(5, 0, 5, 0),
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          ),
          child: const Text(
            'Créer un compte',
            style: TextStyle(
              fontSize: 12.8,
              fontWeight: FontWeight.w500,
              color: Color(0xFF0B735F),
              decoration: TextDecoration.underline,
              decorationThickness: 1.1,
            ),
          ),
        ),
      ],
    );
  }
}

class _Footer extends StatelessWidget {
  final String label;
  const _Footer({required this.label});
  @override
  Widget build(BuildContext context) {
    final dark = AminaTheme.isDark(context);
    final foreground = dark ? AminaTheme.dark300 : const Color(0xFF526865);
    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 260),
      child: Column(
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: const Color(
                0xFFE4F7F2,
              ).withValues(alpha: dark ? .10 : .92),
              shape: BoxShape.circle,
              border: Border.all(
                color: const Color(
                  0xFFB8E9DE,
                ).withValues(alpha: dark ? .38 : .78),
              ),
            ),
            child: Icon(
              Icons.shield_outlined,
              size: 21,
              color: dark ? AminaTheme.teal400 : const Color(0xFF0B735F),
            ),
          ),
          const SizedBox(height: 6),
          Text(
            label,
            textAlign: TextAlign.center,
            style: TextStyle(fontSize: 11.5, height: 1.34, color: foreground),
          ),
        ],
      ),
    );
  }
}
