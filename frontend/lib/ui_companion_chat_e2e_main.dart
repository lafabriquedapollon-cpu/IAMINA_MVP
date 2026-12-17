import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'core/theme/app_theme.dart';
import 'features/companion/companion_conversation_screen.dart';
import 'services/auth_service.dart';
import 'services/companion_service.dart';

class _E2EProxyAuthService extends AuthService {
  @override
  Future<String?> getIdToken() async => 'e2e-proxy';
}

/// Synthetic visual proof only. Never connected to real patient services.
class _SyntheticP1FallbackService extends CompanionService {
  final bool arabic;

  _SyntheticP1FallbackService({this.arabic = false});

  @override
  Future<CompanionChatReply?> sendChatMessage(
    String message, {
    int contextDays = 14,
  }) async => CompanionChatReply(
    reply: arabic ? 'رد محلي محدود.' : 'Réponse locale limitée.',
    conversationId: 'synthetic-p1-proof',
    replyLanguage: arabic ? 'ar' : 'fr',
    responseMode: 'governance_fallback',
  );
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final isP1Proof = Uri.base.queryParameters['p1-proof'] == '1';
  final arabic = isP1Proof && Uri.base.queryParameters['locale'] == 'ar';
  final service = CompanionService(
    authService: _E2EProxyAuthService(),
    baseUrl: companionApiBaseUrl,
  );

  runApp(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      locale: arabic ? const Locale('ar') : const Locale('fr'),
      supportedLocales: const [Locale('fr'), Locale('ar')],
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      theme: ThemeData(
        useMaterial3: true,
        fontFamily: 'Inter',
        fontFamilyFallback: arabic ? kOfflineFontFallbacks : null,
      ),
      home: CompanionConversationScreen(
        service: isP1Proof
            ? _SyntheticP1FallbackService(arabic: arabic)
            : service,
        latestLocalReading: isP1Proof ? () async => 128.0 : null,
      ),
    ),
  );
}
