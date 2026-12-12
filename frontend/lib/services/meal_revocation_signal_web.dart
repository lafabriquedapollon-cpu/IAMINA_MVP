import 'dart:convert';
import 'dart:js_interop';

import 'package:crypto/crypto.dart';

@JS('BroadcastChannel')
extension type _Channel._(JSObject _) implements JSObject {
  external _Channel(JSString name);
  external set onmessage(JSFunction? callback);
  external void postMessage(JSAny? message);
  external void close();
}

@JS('navigator.locks')
external _Locks? get _browserLocks;

extension type _Locks._(JSObject _) implements JSObject {
  external JSPromise<JSAny?> request(JSString name, JSFunction callback);
}

/// Best-effort stop signal plus Web Locks for durable generation mutations.
/// Absence of coordination denies opt-in. The lock is not a grant.
final class MealRevocationSignal {
  MealRevocationSignal(String namespace, void Function() onStop) {
    try {
      final digest = sha256.convert(utf8.encode(namespace));
      _lockName = 'iamina.d10.revocation.v1.$digest';
      _favoriteLockName = 'iamina.d10.favorites.v1.$digest';
      _locks = _browserLocks;
      final channel = _Channel('iamina.d10.stop.v1.$digest'.toJS);
      channel.onmessage = ((JSObject event) { onStop(); }).toJS;
      _channel = channel;
    } catch (_) {
      _channel = null;
    }
  }

  _Channel? _channel;
  _Locks? _locks;
  String? _lockName;
  String? _favoriteLockName;
  bool get available => _channel != null && _locks != null;

  Future<T> exclusive<T>(Future<T> Function() work) => _exclusive(_lockName, work);

  Future<T> exclusiveFavorites<T>(Future<T> Function() work) =>
      _exclusive(_favoriteLockName, work);

  Future<T> _exclusive<T>(String? name, Future<T> Function() work) async {
    final locks = _locks;
    if (locks == null || name == null) {
      throw StateError('Cross-tab lock unavailable');
    }
    late T result;
    Future<JSAny?> run(JSObject lock) async {
      result = await work();
      return null;
    }
    await locks.request(name.toJS, ((JSObject lock) => run(lock).toJS).toJS).toDart;
    return result;
  }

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
