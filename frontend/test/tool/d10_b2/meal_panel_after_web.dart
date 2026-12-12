// AFTER product-component capture. Synthetic local records only.
// Never initialize production auth, Firebase, API or patient data.
import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'dart:ui' show PlatformDispatcher;

import 'package:amina/core/theme/app_theme.dart';
import 'package:amina/data/drift/database.dart';
import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/features/journal/widgets/meal_capture_panel.dart';
import 'package:amina/features/journal/widgets/meal_habits_card.dart';
import 'package:amina/l10n/app_localizations.dart';
import 'package:amina/services/patient_meal_session.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:drift/drift.dart' show Value;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:provider/provider.dart';

@JS('d10PanelRead')
external set read(JSFunction value);
@JS('d10PanelAdmission')
external set admissionCommand(JSFunction value);
@JS('d10PanelStartupError')
external set startupError(JSString value);

@JS('d10AfterFault')
external set faultCommand(JSFunction value);
@JS('d10AfterPeerRevoke')
external set peerRevoke(JSFunction value);

int errors = 0;

// Test-only fault adapter. Normal operations use the exact real secure
// storage implementation; no synthetic consent or UI state is injected.
final class _FaultStorage implements LocalMealPreferenceStorage {
  final LocalMealPreferenceStorage _delegate = const SecureLocalMealPreferenceStorage();
  Completer<bool>? _gate;
  bool _failRead = false;
  int writeHits = 0;
  int readHits = 0;
  bool waiting = false;

  bool _generation(String key) =>
      key.startsWith('iamina.local_meal_habits.revocation.v1.');

  bool command(String op) {
    switch (op) {
      case 'hold-write':
        if (_gate != null || waiting) return false;
        _gate = Completer<bool>();
        return true;
      case 'release-fail':
      case 'release-pass':
        final gate = _gate;
        if (gate == null || !waiting || gate.isCompleted) return false;
        gate.complete(op == 'release-pass');
        return true;
      case 'fail-read':
        if (_failRead) return false;
        _failRead = true;
        return true;
      default:
        return false;
    }
  }

  @override
  Future<String?> read(String key) async {
    if (_generation(key) && _failRead) {
      _failRead = false;
      readHits++;
      throw StateError('Synthetic generation read failure');
    }
    return _delegate.read(key);
  }

  @override
  Future<void> write(String key, String value) async {
    final gate = _gate;
    if (_generation(key) && gate != null) {
      writeHits++;
      waiting = true;
      bool allowed;
      try {
        allowed = await gate.future;
      } finally {
        _gate = null;
        waiting = false;
      }
      if (!allowed) throw StateError('Synthetic generation write failure');
    }
    await _delegate.write(key, value);
  }
}

Future<JSBoolean> _revokePeer(LocalMealPersonalizationStore store) async {
  try {
    await store.revoke();
    return true.toJS;
  } catch (_) {
    return false.toJS;
  }
}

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
    if (q['peer'] == '1') {
      // A second real same-origin tab using the same scoped storage/lock.
      // No patient panel or history in the peer, and no direct UI mutation.
      final peer = LocalMealPersonalizationStore(
        scope: scope,
        admissionChanges: allowed,
        canUseVault: () => allowed.value,
      );
      peerRevoke = (() => _revokePeer(peer).toJS).toJS;
      runApp(const MaterialApp(home: Scaffold(body: Text('Synthetic peer'))));
      return;
    }
    final storage = _FaultStorage();
    faultCommand = ((JSString op) => storage.command(op.toDart).toJS).toJS;
    final db = AppDatabase.forPatientVault(scope);
    final meals = PatientMealSession(
      scope: scope,
      admissionChanges: allowed,
      canUseVault: () => allowed.value,
      storage: storage,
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
        home: _Panel(allowed: allowed, meals: meals, seeded: seeded, storage: storage),
      ),
    ));
  } catch (error, stack) {
    errors++;
    startupError = error.runtimeType.toString().toJS;
    FlutterError.reportError(FlutterErrorDetails(exception: error, stack: stack));
  }
}

class _Panel extends StatefulWidget {
  const _Panel({required this.allowed, required this.meals, required this.seeded, required this.storage});
  final ValueNotifier<bool> allowed;
  final PatientMealSession meals;
  final bool seeded;
  final _FaultStorage storage;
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
    String? phase;
    bool? controllerVisible;
    final cardTexts = <Map<String, Object?>>[];
    RenderParagraph? paragraph(RenderObject? r) {
      if (r is RenderParagraph) return r;
      RenderParagraph? found;
      r?.visitChildren((child) {
        found ??= paragraph(child);
      });
      return found;
    }
    void visit(Element e, {bool inCard = false}) {
      final w = e.widget;
      final inside = inCard || w is MealHabitsCard;
      if (inside && w is Text) {
        final r = e.findRenderObject();
        if (r is RenderParagraph && r.attached && r.hasSize) {
          final p = r.localToGlobal(Offset.zero);
          if (p.dx.isFinite && p.dy.isFinite &&
              r.size.width.isFinite && r.size.height.isFinite) {
            cardTexts.add({
              'text': w.data, 'x': p.dx, 'y': p.dy,
              'w': r.size.width, 'h': r.size.height,
              'exceeded': r.didExceedMaxLines,
            });
          }
        }
      }
      if (w is MealHabitsCard) {
        phase = w.controller.phase.name;
        controllerVisible = w.controller.visible;
      }
      final k = w.key;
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
              if (item is OutlinedButton) 'enabled': item.onPressed != null,
              if (item is Text) ...{
                'text': item.data,
                'semanticsLabel': item.semanticsLabel,
                'exceeded': paragraph(render)?.didExceedMaxLines,
              },
            });
          }
        }
      }
      e.visitChildren((child) => visit(child, inCard: inside));
    }
    (context as Element).visitChildren((child) => visit(child));
    return {
      'errors': errors,
      'phase': phase,
      'cardTexts': cardTexts,
      'controllerVisible': controllerVisible,
      'lifecycle': WidgetsBinding.instance.lifecycleState?.name,
      'withdrawalUnconfirmed': widget.meals.current?.withdrawalUnconfirmed ?? false,
      'writeHits': widget.storage.writeHits,
      'readHits': widget.storage.readHits,
      'writeWaiting': widget.storage.waiting,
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
