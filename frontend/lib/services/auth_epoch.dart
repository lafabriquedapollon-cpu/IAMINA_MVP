import 'package:flutter/foundation.dart';

class AuthEpoch {
  AuthEpoch._();

  static final ValueNotifier<int> _value = ValueNotifier<int>(0);

  static int get value => _value.value;

  /// Observe retirement synchronously; this is not an admission authority.
  static ValueListenable<int> get changes => _value;

  static void advance() {
    _value.value++;
  }
}
