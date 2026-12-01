import 'package:amina/services/auth_epoch.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('epoch remains monotone and retirement is observable synchronously', () {
    final initial = AuthEpoch.value;
    final observed = <int>[];
    void observe() => observed.add(AuthEpoch.value);
    AuthEpoch.changes.addListener(observe);
    try {
      AuthEpoch.advance();
      expect(AuthEpoch.value, initial + 1);
      expect(observed, [initial + 1]);
      expect(AuthEpoch.changes.value, AuthEpoch.value);
      AuthEpoch.advance();
      expect(observed, [initial + 1, initial + 2]);
    } finally {
      AuthEpoch.changes.removeListener(observe);
    }
    AuthEpoch.advance();
    expect(AuthEpoch.value, initial + 3);
    expect(observed, [initial + 1, initial + 2]);
  });
}
