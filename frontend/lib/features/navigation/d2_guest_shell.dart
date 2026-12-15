import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import '../../core/theme/amina_visual_language.dart';

/// D2 guest-only UI. No patient providers, database, API, storage, or AI calls.
/// These are genuine empty states, not a simulated patient or an audit profile.
/// Integration must mount this before any patient vault is constructed.
enum D2GuestSection { home, measurements, reports, profile }

String _copy(BuildContext context, String fr, String ar, String en) =>
    switch (Localizations.localeOf(context).languageCode) {
      'ar' => ar,
      'en' => en,
      _ => fr,
    };

class D2GuestShell extends StatefulWidget {
  final ValueChanged<String> onRequireIdentity;
  final D2GuestSection initialSection;
  final ValueChanged<Locale>? onLocaleChanged;

  const D2GuestShell({
    super.key,
    required this.onRequireIdentity,
    this.initialSection = D2GuestSection.home,
    this.onLocaleChanged,
  });

  @override
  State<D2GuestShell> createState() => _D2GuestShellState();
}

class _D2GuestShellState extends State<D2GuestShell> {
  late D2GuestSection _section = widget.initialSection;

  @override
  Widget build(BuildContext context) {
    final labels = [
      _copy(context, 'Accueil', 'الرئيسية', 'Home'),
      _copy(context, 'Mesures', 'القياسات', 'Measurements'),
      _copy(context, 'Rapports', 'التقارير', 'Reports'),
      _copy(context, 'Profil', 'الملف الشخصي', 'Profile'),
    ];
    const icons = [Icons.home_outlined, Icons.show_chart, Icons.description_outlined, Icons.person_outline];
    final actions = switch (_section) {
      D2GuestSection.home => [
        ('/ajouter', _copy(context, 'Ajouter une mesure', 'إضافة قياس', 'Add a measurement')),
        ('/companion', _copy(context, 'Compagnon IA', 'المساعد الذكي', 'AI companion')),
        ('/notifications', _copy(context, 'Notifications', 'الإشعارات', 'Notifications')),
        ('/reminders', _copy(context, 'Rappels', 'التذكيرات', 'Reminders')),
      ],
      D2GuestSection.measurements => [
        ('/ajouter', _copy(context, 'Ajouter une mesure', 'إضافة قياس', 'Add a measurement')),
        ('/medications', _copy(context, 'Traitements', 'الأدوية', 'Medication')),
        ('/cgm', _copy(context, 'Capteurs', 'أجهزة الاستشعار', 'Sensors')),
      ],
      D2GuestSection.reports => [
        ('/summary', _copy(context, 'Voir mes rapports', 'عرض تقاريري', 'View my reports')),
        ('/importer', _copy(context, 'Importer un document', 'استيراد مستند', 'Import a document')),
      ],
      D2GuestSection.profile => [
        ('/profile', _copy(context, 'Accéder à mon profil', 'الوصول إلى ملفي', 'Access my profile')),
      ],
    };
    final selected = _section.index;
    void select(int index) => setState(() => _section = D2GuestSection.values[index]);
    final wide = MediaQuery.sizeOf(context).width >= 700;
    final expandedRail = MediaQuery.sizeOf(context).width >= 1100;
    final sectionList = ListView(
      padding: EdgeInsets.all(wide ? 32 : 20),
      children: [
          _GuestHero(label: labels[selected]),
          const SizedBox(height: 16),
          if (_section == D2GuestSection.profile && widget.onLocaleChanged != null) ...[
            Text(_copy(context, 'Langue de l’interface', 'لغة الواجهة', 'Interface language'),
                style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final option in const [('fr', 'Français'), ('ar', 'العربية'), ('en', 'English')])
                  ChoiceChip(
                    key: ValueKey('d2-guest-language:${option.$1}'),
                    label: Text(option.$2, textDirection: option.$1 == 'ar' ? TextDirection.rtl : TextDirection.ltr),
                    selected: Localizations.localeOf(context).languageCode == option.$1,
                    onSelected: (selected) {
                      if (selected) widget.onLocaleChanged!(Locale(option.$1));
                    },
                  ),
              ],
            ),
            const SizedBox(height: 8),
            Text(_copy(context, 'Ce choix est temporaire, sans compte.', 'هذا الاختيار مؤقت، دون حساب.', 'This choice is temporary, without an account.')),
            const SizedBox(height: 24),
          ],
          if (_section == D2GuestSection.home) ...[
            Card(
              margin: EdgeInsets.zero,
              clipBehavior: Clip.antiAlias,
              child: ExpansionTile(
                key: const Key('d2-guest-guide'),
                leading: const Icon(Icons.explore_outlined),
                title: Text(_copy(context, 'Découvrir IAMINA', 'اكتشف IAMINA', 'Discover IAMINA')),
                subtitle: Text(_copy(context, 'Visite sans compte', 'جولة دون حساب', 'Tour without an account')),
                children: [
                  Padding(
                    padding: const EdgeInsetsDirectional.fromSTEB(16, 0, 16, 12),
                    child: Text(
                      _copy(context,
                        'IAMINA est conçu pour vous aider à organiser vos observations sur le diabète et préparer vos échanges avec un professionnel de santé. Il ne remplace pas un médecin. Dans cette version de test, les espaces personnels ne sont pas disponibles.',
                        'صُمّم IAMINA لمساعدتك على تنظيم ملاحظاتك حول السكري والتحضير لنقاشاتك مع مختص صحي. وهو لا يحل محل الطبيب. المساحات الشخصية غير متاحة في هذه النسخة التجريبية.',
                        'IAMINA is designed to help you organize diabetes observations and prepare discussions with a healthcare professional. It does not replace a doctor. Personal spaces are unavailable in this test version.'),
                      key: const Key('d2-guest-guide-limits'),
                    ),
                  ),
                  for (final item in [
                    (D2GuestSection.measurements, Icons.show_chart,
                      _copy(context, 'Découvrir les mesures', 'اكتشف القياسات', 'Explore measurements'),
                      _copy(context, 'Espace prévu pour le suivi des observations.', 'مساحة مخصصة لمتابعة الملاحظات.', 'Space intended for tracking observations.')),
                    (D2GuestSection.reports, Icons.description_outlined,
                      _copy(context, 'Découvrir les rapports', 'اكتشف التقارير', 'Explore reports'),
                      _copy(context, 'Espace prévu pour retrouver des synthèses.', 'مساحة مخصصة للاطلاع على الملخصات.', 'Space intended for reviewing summaries.')),
                    (D2GuestSection.profile, Icons.person_outline,
                      _copy(context, 'Découvrir le profil', 'اكتشف الملف الشخصي', 'Explore profile'),
                      _copy(context, 'Choisissez la langue de cette visite.', 'اختر لغة هذه الجولة.', 'Choose the language of this tour.')),
                  ])
                    ListTile(
                      key: ValueKey('d2-guest-guide:${item.$1.name}'),
                      leading: Icon(item.$2),
                      title: Text(item.$3),
                      subtitle: Text(item.$4),
                      trailing: const Icon(Icons.arrow_forward),
                      onTap: () => select(item.$1.index),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 16),
          ],
          for (final action in actions)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: _GuestAction(
                action: action,
                onPressed: () => widget.onRequireIdentity(action.$1),
              ),
            ),
      ],
    );
    // The phone already has a bounded viewport. Keep the original lightweight
    // scroll layout there; constrain only wide screens.
    final content = SafeArea(
      child: wide
          ? Align(
              alignment: Alignment.topCenter,
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 1120),
                child: sectionList,
              ),
            )
          : sectionList,
    );
    // A stable widget order keeps all destinations reachable when section
    // content changes, including RTL and the wide navigation rail.
    return FocusTraversalGroup(
      policy: WidgetOrderTraversalPolicy(),
      child: Scaffold(
        backgroundColor: Theme.of(context).brightness == Brightness.dark
            ? Theme.of(context).scaffoldBackgroundColor
            : AminaVisualLanguage.mintSurface.withValues(alpha: .42),
        appBar: AppBar(
          surfaceTintColor: Colors.transparent,
          title: const _GuestBrand(),
          actions: [
            TextButton(
              key: const Key('d2-guest-sign-in'),
              onPressed: () => widget.onRequireIdentity('/login'),
              child: Text(_copy(context, 'Se connecter', 'تسجيل الدخول', 'Sign in')),
            ),
          ],
        ),
        body: wide
            ? Row(children: [
                NavigationRail(
                  selectedIndex: selected,
                  onDestinationSelected: select,
                  extended: expandedRail,
                  minExtendedWidth: 260,
                  labelType: expandedRail
                      ? NavigationRailLabelType.none
                      : NavigationRailLabelType.all,
                  indicatorColor: AminaVisualLanguage.mintSurface,
                  selectedIconTheme: const IconThemeData(
                    color: AminaVisualLanguage.forest,
                  ),
                  destinations: [
                    for (var i = 0; i < labels.length; i++)
                      NavigationRailDestination(
                        icon: Icon(icons[i], key: ValueKey('d2-guest-nav-$i')),
                        label: Text(labels[i]),
                      ),
                  ],
                ),
                Expanded(child: content),
              ])
            : content,
        bottomNavigationBar: wide ? null : NavigationBar(
          // Instant section feedback; avoid decorative transition frames.
          animationDuration: Duration.zero,
          indicatorColor: AminaVisualLanguage.mintSurface,
          selectedIndex: selected,
          onDestinationSelected: select,
          destinations: [
            for (var i = 0; i < labels.length; i++)
              NavigationDestination(
                icon: Icon(icons[i], key: ValueKey('d2-guest-nav-$i')),
                label: labels[i],
              ),
          ],
        ),
      ),
    );
  }
}

/// Presentation only. Reuses the dashboard's actual local logo and gradient,
/// without constructing a patient session, data source, chart or AI service.
class _GuestBrand extends StatelessWidget {
  const _GuestBrand();

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Theme.of(context).brightness == Brightness.dark
            ? Colors.white
            : Colors.transparent,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Padding(
        padding: const EdgeInsets.all(4),
        // Match the established enrollment logo's native Web image path.
        // The URL is a relative, bundled static asset; no patient state,
        // credentials, third-party origin or blob permission is introduced.
        child: kIsWeb
            ? Image.network(
                'assets/assets/images/iamina_logo_horizontal.png',
                key: const Key('d2-guest-brand'),
                semanticLabel: 'IAMINA',
                width: 156,
                height: 32,
                fit: BoxFit.contain,
                webHtmlElementStrategy: WebHtmlElementStrategy.prefer,
                errorBuilder: (_, __, ___) => const Text('IAMINA'),
              )
            : Image.asset(
                'assets/images/iamina_logo_horizontal.png',
                key: const Key('d2-guest-brand'),
                semanticLabel: 'IAMINA',
                width: 156,
                height: 32,
                fit: BoxFit.contain,
                filterQuality: FilterQuality.low,
              ),
      ),
    );
  }
}

class _GuestHero extends StatelessWidget {
  const _GuestHero({required this.label});
  final String label;

  @override
  Widget build(BuildContext context) {
    final title = Theme.of(context).textTheme.headlineSmall;
    return DecoratedBox(
      key: const Key('d2-guest-hero'),
      decoration: BoxDecoration(
        gradient: AminaVisualLanguage.primaryGradient,
        borderRadius: BorderRadius.circular(AminaVisualLanguage.cardRadius),
      ),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              key: const Key('d2-guest-section'),
              style: title?.copyWith(
                color: Colors.white,
                fontWeight: FontWeight.w700,
                fontFamily: Localizations.localeOf(context).languageCode == 'ar'
                    ? null : 'Georgia',
              ),
            ),
            const SizedBox(height: 12),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.shield_outlined, color: Colors.white, size: 20),
                const SizedBox(width: 8),
                Expanded(
                  child: Semantics(
                    container: true,
                    child: Text(
                      _copy(context, 'Aucune donnée personnelle affichée.',
                          'لا تُعرض أي بيانات شخصية.', 'No personal data displayed.'),
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        color: Colors.white,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _GuestAction extends StatelessWidget {
  const _GuestAction({required this.action, required this.onPressed});
  final (String, String) action;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final primary = action.$1 == '/ajouter';
    final icon = switch (action.$1) {
      '/ajouter' => Icons.add,
      '/companion' => Icons.chat_bubble_outline,
      '/notifications' => Icons.notifications_outlined,
      '/reminders' => Icons.alarm_outlined,
      '/medications' => Icons.medication_outlined,
      '/cgm' => Icons.sensors,
      '/summary' => Icons.description_outlined,
      '/importer' => Icons.file_upload_outlined,
      _ => Icons.person_outline,
    };
    final child = Row(
      children: [
        Icon(icon, size: 20),
        const SizedBox(width: 12),
        Expanded(child: Text(action.$2)),
        const Icon(Icons.arrow_forward, size: 18),
      ],
    );
    final shape = RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(AminaVisualLanguage.controlRadius),
    );
    final key = ValueKey('d2-guest-action:${action.$1}');
    if (primary) {
      return FilledButton(
        key: key,
        onPressed: onPressed,
        style: FilledButton.styleFrom(
          minimumSize: const Size(48, 48),
          backgroundColor: AminaVisualLanguage.forestDeep,
          foregroundColor: Colors.white,
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          shape: shape,
        ),
        child: child,
      );
    }
    return OutlinedButton(
      key: key,
      onPressed: onPressed,
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(48, 48),
        backgroundColor: AminaVisualLanguage.controlSurface(context),
        foregroundColor: AminaVisualLanguage.primaryText(context),
        side: BorderSide(color: AminaVisualLanguage.controlBorder(context)),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        shape: shape,
      ),
      child: child,
    );
  }
}
