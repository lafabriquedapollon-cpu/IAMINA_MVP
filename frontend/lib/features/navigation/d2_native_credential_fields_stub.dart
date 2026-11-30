import 'package:flutter/material.dart';

/// Native DOM candidate is not supported outside Web.
class D2NativeCredentialFields extends StatefulWidget {
  const D2NativeCredentialFields({
    super.key, required this.email, required this.password,
    required this.emailLabel, required this.passwordLabel,
    required this.enabled, required this.register, required this.onSubmit,
    required this.beforeFocus, required this.afterFocus,
  });
  final TextEditingController email, password;
  final String emailLabel, passwordLabel;
  final bool enabled, register;
  final VoidCallback onSubmit;
  final FocusNode beforeFocus, afterFocus;
  @override
  D2NativeCredentialFieldsState createState() => D2NativeCredentialFieldsState();
}

class D2NativeCredentialFieldsState extends State<D2NativeCredentialFields> {
  bool syncBeforeSubmit() => false;
  @override
  Widget build(BuildContext context) => const SizedBox.shrink();
}
