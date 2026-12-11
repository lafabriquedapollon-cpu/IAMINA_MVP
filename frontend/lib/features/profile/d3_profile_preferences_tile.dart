import 'package:flutter/material.dart';
import '../../services/d3_preferences_access.dart';
import 'd3_feature_intents_screen.dart';

class D3ProfilePreferencesTile extends StatelessWidget {
  const D3ProfilePreferencesTile({super.key, required this.access});
  final D3PreferencesAccess access;

  String _t(BuildContext context, String fr, String ar, String en) =>
      switch (Localizations.localeOf(context).languageCode) {
        'ar' => ar, 'en' => en, _ => fr,
      };

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: access,
    builder: (context, _) => ListTile(
      key: const Key('d3-profile-preferences'),
      leading: const Icon(Icons.tune),
      title: Text(_t(context, 'Préférences IA', 'تفضيلات الذكاء الاصطناعي', 'AI preferences')),
      subtitle: Text(access.available
          ? _t(context, 'Photo, habitudes et compagnon. Aucun envoi IA.',
              'الصور والعادات والمساعد. لا إرسال للذكاء الاصطناعي.',
              'Photo, habits and companion. No AI data transfer.')
          : _t(context, 'Indisponibles dans cette session.',
              'غير متاحة في هذه الجلسة.', 'Unavailable in this session.')),
      trailing: const Icon(Icons.chevron_right),
      enabled: access.available,
      onTap: !access.available ? null : () {
        if (!access.available) return;
        Navigator.of(context).push<void>(MaterialPageRoute(
          builder: (_) => D3FeatureIntentsScreen(
            read: access.read, write: access.write, scopeEpoch: access.scopeEpoch,
          ),
        ));
      },
    ),
  );
}
