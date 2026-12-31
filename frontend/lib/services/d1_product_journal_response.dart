import 'dart:convert';

import 'app_lock_authenticator.dart';
import 'd1_journal_runtime_contract.dart';

/// Strict result envelope from the already-admitted product lease. This
/// translates a result; it does not confer storage authority.
Object? decodeD1ProductJournalResponse(String wire) {
  final data = jsonDecode(wire);
  if (data is! Map<String, dynamic> || data.length != 2) {
    throw const AppLockException('vault_prf_possession_refused');
  }
  if (data['ok'] == true && data.containsKey('result')) {
    return data['result'];
  }
  if (data['ok'] == false && data['retirementUnconfirmed'] is bool) {
    if (data['retirementUnconfirmed'] == true) {
      throw const D1JournalRetirementUnconfirmed();
    }
    throw const AppLockException('vault_prf_possession_refused');
  }
  throw const AppLockException('vault_prf_possession_refused');
}
