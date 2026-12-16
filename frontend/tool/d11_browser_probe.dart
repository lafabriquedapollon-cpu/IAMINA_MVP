// Test-only entrypoint. Real import screen and ApiClient, synthetic bearer and
// loopback backend only. Never part of the production entrypoint.
import 'dart:convert';
import 'dart:js_interop';

import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/features/documents/document_import_premium_screen.dart';
import 'package:amina/features/documents/document_import_screen.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/auth_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

@JS('d11Mount')
external set mountJs(JSFunction value);
@JS('d11Ui')
external set uiJs(JSFunction value);

class SyntheticAuth extends AuthService {
  SyntheticAuth(this.bearer);
  final String bearer;
  @override
  Future<String?> getIdToken() async => bearer;
  @override
  Future<String?> refreshToken() async => null;
}

final errors = <String>[];

Map<String, Object?> snapshot() {
  final out = <String, Object?>{'errors': List<String>.of(errors)};
  final texts = <String>[];
  out['texts'] = texts;
  void visit(Element e) {
    final w = e.widget;
    final k = w.key;
    if (w is DocumentImportScreen) out['direction'] = Directionality.of(e).name;
    if (w is Text && w.data != null) texts.add(w.data!);
    if (k is ValueKey<String> &&
        (k.value.startsWith('d11-') || k.value == 'choose-document-button')) {
      final box = e.findRenderObject();
      if (box is RenderBox && box.attached && box.hasSize) {
        final pos = box.localToGlobal(Offset.zero);
        if (pos.dx.isFinite && pos.dy.isFinite) {
          out[k.value] = {
            'x': pos.dx, 'y': pos.dy, 'w': box.size.width, 'h': box.size.height,
            if (w is ButtonStyleButton) 'enabled': w.onPressed != null,
            if (w is CheckboxListTile) 'enabled': w.onChanged != null,
            if (w is CheckboxListTile) 'checked': w.value,
            if (w is Text) 'text': w.data,
          };
        }
      }
    }
    e.visitChildren(visit);
  }
  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  return out;
}

void mount(String locale, String token, String backend) {
  final uri = Uri.parse(backend);
  if (uri.scheme != 'http' || uri.host != '127.0.0.1' ||
      Uri.base.host != '127.0.0.1' || !token.startsWith('iamina.')) {
    throw StateError('D11 synthetic loopback only');
  }
  final api = ApiClient(baseUrl: backend, authService: SyntheticAuth(token),
    allowClinicalTransportForSyntheticTests: () => true,
    canUsePatientSyncTransport: () => true);
  final theme = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = locale == 'ar' ? 'NotoSansArabic' : 'Inter';
  final router = GoRouter(initialLocation: '/document-import', routes: [
    GoRoute(path: '/document-import', builder: (_, _) =>
      Provider<ApiClient>.value(value: api, child: const DocumentImportPremiumScreen())),
    GoRoute(path: '/dashboard', builder: (_, _) =>
      const Scaffold(body: Center(child: Text('Synthetic dashboard')))),
  ]);
  runApp(MaterialApp.router(
    routerConfig: router,
    debugShowCheckedModeBanner: false,
    theme: theme.copyWith(
      textTheme: theme.textTheme.apply(fontFamily: family, fontFamilyFallback: kOfflineFontFallbacks),
      primaryTextTheme: theme.primaryTextTheme.apply(fontFamily: family, fontFamilyFallback: kOfflineFontFallbacks),
    ),
    locale: Locale(locale),
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
  ));
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors.add(details.exceptionAsString());
    FlutterError.presentError(details);
  };
  mountJs = ((JSString lang, JSString token, JSString backend) {
    mount(lang.toDart, token.toDart, backend.toDart);
  }).toJS;
  uiJs = (() => jsonEncode(snapshot()).toJS).toJS;
}
