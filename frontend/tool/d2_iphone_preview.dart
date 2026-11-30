// D2 physical QA only. No service graph, account API, patient data or persistence.
import 'package:flutter/material.dart';
import 'package:amina/features/navigation/d2_guest_entry.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/core/theme/amina_visual_language.dart';
import 'package:amina/core/theme/app_theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final arabic = Uri.base.queryParameters['lang'] == 'ar';
  final base = AminaVisualLanguage.harmonize(AminaTheme.light);
  final family = arabic ? 'NotoSansArabic' : 'Inter';
  String? fixture;
  runApp(MaterialApp(
    debugShowCheckedModeBanner: false,
    theme: base.copyWith(
      textTheme: base.textTheme.apply(fontFamily: family, fontFamilyFallback: kOfflineFontFallbacks),
      primaryTextTheme: base.primaryTextTheme.apply(fontFamily: family, fontFamilyFallback: kOfflineFontFallbacks),
    ),
    locale: Locale(arabic ? 'ar' : 'fr'),
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    home: StatefulBuilder(builder: (context, setState) {
      if (fixture != null) {
        return Scaffold(body: Center(child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('D2 fixture $fixture'),
            TextButton(onPressed: () => setState(() => fixture = null),
              child: const Text('D2 fixture logout')),
          ],
        )));
      }
      return D2GuestEntry(nativeWebFields: true, authenticate: (email, password, register) async {
        if (register || password != 'synthetic' ||
            !{'a@example.invalid','b@example.invalid'}.contains(email)) return false;
        setState(() => fixture = email.substring(0,1));
        return true;
      });
    }),
  ));
}
