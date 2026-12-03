// Explicit account-only Web candidate; server authorization remains independent.
import 'dart:async';

import 'package:flutter/material.dart';

import '../../services/auth_service.dart';
import 'd2_guest_entry.dart';

/// Connects the existing form to an initialized, account-only AuthService.
/// The enclosing qualification host owns the service and its lifecycle.
/// Registration requires both explicit client flags and server authorization.
/// No patient provider, vault or protected route is composed.
class D2OnlineAccountEntry extends StatefulWidget {
  final AuthService auth;
  final bool registrationAvailable;
  const D2OnlineAccountEntry({super.key, required this.auth,
      this.registrationAvailable = false});

  @override
  State<D2OnlineAccountEntry> createState() => _D2OnlineAccountEntryState();
}

class _D2OnlineAccountEntryState extends State<D2OnlineAccountEntry> {
  late bool _wasVerified;
  int _presentationGeneration = 0;

  bool get _verified => widget.auth.onlineAccountOnly &&
      widget.auth.isInitialized && widget.auth.isAuthenticated &&
      widget.auth.isRemoteCredentialVerified &&
      widget.auth.boundNativeAccountId != null;

  @override
  void initState() {
    super.initState();
    _wasVerified = _verified;
    widget.auth.addListener(_authChanged);
  }

  @override
  void didUpdateWidget(covariant D2OnlineAccountEntry oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.auth, widget.auth)) {
      oldWidget.auth.removeListener(_authChanged);
      _wasVerified = _verified;
      _presentationGeneration++;
      widget.auth.addListener(_authChanged);
    }
  }

  void _authChanged() {
    final verified = _verified;
    final retired = _wasVerified && !verified;
    _wasVerified = verified;
    if (retired && mounted) {
      // Retire the entire transient form, including any pending intent and
      // in-flight UI completion. The next frame is the public guest shell.
      setState(() => _presentationGeneration++);
    }
  }

  bool get _canRegister =>
      widget.registrationAvailable && kRemoteAccountEnrollmentEnabled;

  Future<bool> _authenticate(String email, String password, bool register) async {
    final auth = widget.auth;
    if (!auth.onlineAccountOnly || !auth.isInitialized) return false;
    if (register) {
      if (!_canRegister) return false;
      await auth.registerWithEmail(email, password);
    } else {
      await auth.signInWithEmail(email, password);
    }
    return mounted && identical(auth, widget.auth) && _verified;
  }

  void _endSession() {
    // AuthService retires the memory identity synchronously before awaiting
    // optional remote revocation. Do not keep the guest UI behind that await.
    unawaited(widget.auth.signOut().catchError((Object _) {}));
  }

  @override
  void dispose() {
    widget.auth.removeListener(_authChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.auth.onlineAccountOnly || !widget.auth.isInitialized) {
      return const D2GuestEntry();
    }
    return D2GuestEntry(
      key: ValueKey((widget.auth, _presentationGeneration)),
      authenticate: _authenticate,
      registrationAvailable: _canRegister,
      onEndSession: _endSession,
    );
  }
}
