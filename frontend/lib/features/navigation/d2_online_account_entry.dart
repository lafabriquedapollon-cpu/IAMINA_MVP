// Candidate composition only. Not wired into main or any transport gate.
import 'dart:async';

import 'package:flutter/material.dart';

import '../../services/auth_service.dart';
import 'd2_guest_entry.dart';

/// Connects the existing form to an initialized, account-only AuthService.
/// The enclosing qualification host owns the service and its lifecycle.
/// No patient provider, vault, protected route or registration is composed.
class D2OnlineAccountEntry extends StatelessWidget {
  final AuthService auth;
  const D2OnlineAccountEntry({super.key, required this.auth});

  Future<bool> _authenticate(String email, String password, bool register) async {
    if (!auth.onlineAccountOnly || !auth.isInitialized || register) return false;
    await auth.signInWithEmail(email, password);
    return auth.isAuthenticated &&
        auth.isRemoteCredentialVerified &&
        auth.boundNativeAccountId != null;
  }

  void _endSession() {
    // AuthService retires the memory identity synchronously before awaiting
    // optional remote revocation. Do not keep the guest UI behind that await.
    unawaited(auth.signOut().catchError((Object _) {}));
  }

  @override
  Widget build(BuildContext context) {
    if (!auth.onlineAccountOnly || !auth.isInitialized) {
      return const D2GuestEntry();
    }
    return D2GuestEntry(
      key: ObjectKey(auth),
      authenticate: _authenticate,
      onEndSession: _endSession,
    );
  }
}
