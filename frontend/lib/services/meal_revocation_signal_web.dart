import 'dart:js_interop';
import 'dart:convert';
import 'package:crypto/crypto.dart';

@JS('BroadcastChannel')
extension type _Channel._(JSObject _) implements JSObject {
  external _Channel(JSString name);
  external set onmessage(JSFunction? callback);
  external void postMessage(JSAny? message);
  external void close();
}

/// Best-effort delivery to live same-origin peers, not a persisted grant.
/// The host must independently gate resumption and clinical computation.
final class MealRevocationSignal {
  MealRevocationSignal(String namespace, void Function() onStop) {
    try {
      final digest = sha256.convert(utf8.encode(namespace));
      final channel = _Channel('iamina.d10.stop.v1.$digest'.toJS);
      channel.onmessage = ((JSObject event) { onStop(); }).toJS;
      _channel = channel;
    } catch (_) {
      _channel = null;
    }
  }

  _Channel? _channel;
  bool get available => _channel != null;

  void stop() {
    final channel = _channel;
    if (channel == null) throw StateError('Revocation channel unavailable');
    channel.postMessage('stop'.toJS);
  }

  void close() {
    final channel = _channel;
    _channel = null;
    channel?.close();
  }
}
