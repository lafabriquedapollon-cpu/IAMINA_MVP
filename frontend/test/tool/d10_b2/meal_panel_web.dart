// Isolated product-component capture. Synthetic local records only.
// Never initialize production auth, Firebase, API or patient data.
import 'dart:convert';
import 'dart:js_interop';
import 'dart:ui' show PlatformDispatcher;

import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:drift/drift.dart' show Value;
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

@JS('d10PanelRead')
external set read(JSFunction value);
@JS('d10PanelAdmission')
external set admissionCommand(JSFunction value);
@JS('d10PanelStartupError')
external set startupError(JSString value);

int errors = 0;

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterError.onError = (details) {
    errors++;
    FlutterError.presentError(details);
  };
  PlatformDispatcher.instance.onError = (error, stack) {
    errors++;
    startupError = error.runtimeType.toString().toJS;
    return true;
  };
  try {
    final q = Uri.base.queryParameters;
    final locale = Locale(q['lang'] == 'ar' ? 'ar' : q['lang'] == 'en' ? 'en' : 'fr');
    final scale = q['scale'] == '2' ? 2.0 : 1.0;
    final dark = q['theme'] == 'dark';
    final seeded = q['scenario'] != 'empty';
    final scope = PatientVaultScope.nativeDjango(734);
    final allowed = ValueNotifier<bool>(true);
    final db = AppDatabase.forPatientVault(scope);
    final meals = PatientMealSession(
      scope: scope,
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
    );
    await db.customSelect('SELECT 1').getSingle();
    if (seeded) {
      // Recurring rice is older than the most recent six unique foods.
      // This makes the future habits section observable without duplicating
      // a favorite or one of the displayed recent items.
      const foods = ['rice', 'rice', 'baghrir', 'msemen', 'egg',
        'whole_grain_bread', 'moroccan_bread', 'rfissa', 'harees'];
      for (var i = 0; i < foods.length; i++) {
        final stamp = DateTime.utc(2026, 11, 15, 8).add(Duration(hours: i));
        await db.into(db.logEntries).insert(LogEntriesCompanion.insert(
          createdAt: stamp,
          bloodSugar: 120,
          clientUuid: 'd10-b2-synthetic-$i',
          loggedAt: Value(stamp),
          mealItemsJson: Value(jsonEncode([foods[i]])),
        ));
      }
      await meals.current!.addFavorite('egg');
    }
    runApp(MultiProvider(
      providers: [
        Provider<AppDatabase>.value(value: db),
        ChangeNotifierProvider<PatientMealSession>.value(value: meals),
      ],
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        locale: locale,
        theme: AminaTheme.light,
        darkTheme: AminaTheme.dark,
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(scale)),
          child: child!,
        ),
        home: _Panel(allowed: allowed, meals: meals, seeded: seeded),
      ),
    ));
  } catch (error, stack) {
    errors++;
    startupError = error.runtimeType.toString().toJS;
    FlutterError.reportError(FlutterErrorDetails(exception: error, stack: stack));
  }
}

class _Panel extends StatefulWidget {
  const _Panel({required this.allowed, required this.meals, required this.seeded});
  final ValueNotifier<bool> allowed;
  final PatientMealSession meals;
  final bool seeded;
  @override
  State<_Panel> createState() => _PanelState();
}

class _PanelState extends State<_Panel> {
  final scroll = ScrollController();
  List<String> selected = [];
  @override
  void initState() {
    super.initState();
    read = (() => jsonEncode(observe()).toJS).toJS;
    admissionCommand = ((JSBoolean value) {
      widget.allowed.value = value.toDart;
      return true.toJS;
    }).toJS;
  }

  Map<String, Object?> observe() {
    final keys = <String, List<Map<String, Object?>>>{};
    void visit(Element e) {
      final k = e.widget.key;
      if (k is ValueKey<String> && k.value.startsWith('meal-')) {
        final render = e.findRenderObject();
        if (render is RenderBox && render.hasSize && render.attached) {
          final p = render.localToGlobal(Offset.zero);
          if (p.dx.isFinite && p.dy.isFinite &&
              render.size.width.isFinite && render.size.height.isFinite) {
            final item = e.widget;
            keys.putIfAbsent(k.value, () => []).add({
              'x': p.dx, 'y': p.dy, 'w': render.size.width, 'h': render.size.height,
              if (item is IconButton) 'enabled': item.onPressed != null,
            });
          }
        }
      }
      e.visitChildren(visit);
    }
    (context as Element).visitChildren(visit);
    return {
      'errors': errors,
      'admitted': widget.meals.current != null,
      'enabledHint': widget.meals.current?.hasLocalOptIn ?? false,
      'seeded': widget.seeded,
      'direction': Directionality.of(context).name,
      'scale': MediaQuery.textScalerOf(context).scale(1),
      'selected': selected,
      'scrollOffset': scroll.hasClients ? scroll.offset : 0,
      'keys': keys,
    };
  }

  @override
  void dispose() {
    scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: SingleChildScrollView(
        controller: scroll,
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 34),
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 1080),
            child: Container(
              width: double.infinity,
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: AminaTheme.subtleBg(context),
                borderRadius: BorderRadius.circular(18),
                border: Border.all(color: AminaTheme.divider(context)),
              ),
              child: MealCapturePanel(
                selectedIds: selected,
                onChanged: (ids) => setState(() => selected = ids),
                canUsePhotoRecognition: false,
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
