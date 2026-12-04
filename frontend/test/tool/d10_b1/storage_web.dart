// Standalone synthetic fixture. Never included in the product entrypoint.
import 'dart:convert';
import 'dart:js_interop';

import 'package:amina/data/drift/patient_vault_scope.dart';
import 'package:amina/services/auth_epoch.dart';
import 'package:amina/services/local_meal_personalization_store.dart';
import 'package:flutter/material.dart';

@JS('d10StorageCommand')
external set command(JSFunction value);

final admission = ValueNotifier<bool>(false);
final status = ValueNotifier<String>('Synthetic QA — no admitted owner');
const storage = SecureLocalMealPreferenceStorage();
LocalMealPersonalizationStore? current;
String? owner;
const legacyKey = 'iamina.meal_food_favorites.v1';

void retire() {
  admission.value = false;
  AuthEpoch.advance();
  current?.dispose();
  current = null;
  owner = null;
}

LocalMealPersonalizationStore requireStore() =>
    current ?? (throw StateError('No admitted owner'));

Future<JSString> execute(JSString input) async {
  try {
    final request = jsonDecode(input.toDart) as Map<String, dynamic>;
    final op = request['op'];
    Object? value;
    switch (op) {
      case 'open':
        retire();
        final next = request['owner'];
        if (next != 'A' && next != 'B') {
          throw ArgumentError('Synthetic owner only');
        }
        admission.value = true;
        final epoch = AuthEpoch.value;
        current = LocalMealPersonalizationStore(
          scope: PatientVaultScope.nativeDjango(next == 'A' ? 734 : 812),
          admissionChanges: admission,
          canUseVault: () => admission.value && AuthEpoch.value == epoch,
        );
        owner = next as String;
      case 'lock':
        admission.value = false;
      case 'retire':
        retire();
      case 'load':
        value = (await requireStore().load()).toList()..sort();
      case 'add':
        await requireStore().addFavorite(request['id'] as String);
      case 'remove':
        await requireStore().removeFavorite(request['id'] as String);
      case 'enable':
        await requireStore().enableForSession();
      case 'revoke':
        await requireStore().revoke();
      case 'seedLegacy':
        await storage.write(legacyKey, '["harira"]');
      case 'checkLegacy':
        value = await storage.read(legacyKey) == '["harira"]';
      case 'status':
        break;
      default:
        throw ArgumentError('Unknown synthetic operation');
    }
    final cachedBeforeCheck = current?.hasLocalOptIn ?? false;
    final enabled = await current?.verifyHabitsEnabled() ?? false;
    status.value = 'Synthetic QA — owner ${owner ?? "none"} — habits ${enabled ? "ON" : "OFF"}';
    return jsonEncode({
      'ok': true, 'owner': owner, 'enabled': enabled, 'value': value,
      'cachedBeforeCheck': cachedBeforeCheck,
    }).toJS;
  } catch (error) {
    return jsonEncode({
      'ok': false, 'type': error.runtimeType.toString(),
      'enabled': false,
    }).toJS;
  }
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  command = ((JSString input) => execute(input).toJS).toJS;
  runApp(MaterialApp(
    debugShowCheckedModeBanner: false,
    theme: ThemeData(fontFamily: 'Inter'),
    home: Scaffold(
      body: Center(
        child: ValueListenableBuilder<String>(
          valueListenable: status,
          builder: (_, value, _) => Text(value),
        ),
      ),
    ),
  ));
}
