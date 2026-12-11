// CI-only control: same Flutter SDK, generated plugin registrant, browser,
// and static transport, without AuthService or application imports.
import 'dart:js_interop';
import 'package:flutter/widgets.dart';

@JS('d1FlutterControl')
external set _control(JSString value);

void main() {
  _control = 'entered'.toJS;
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const SizedBox.shrink());
  _control = 'ready'.toJS;
}
