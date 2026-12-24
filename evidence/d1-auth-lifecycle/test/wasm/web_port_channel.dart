import 'dart:js_interop';

import 'package:stream_channel/stream_channel.dart';
import 'package:web/web.dart' as web;

/// Small structured-clone channel for Drift's serialized remote protocol.
extension DriftProbePortChannel on web.MessagePort {
  static const disconnectMessage = '_d1_disconnect';

  StreamChannel<Object?> asDriftChannel() {
    final controller = StreamChannelController<Object?>();
    onmessage = (web.MessageEvent event) {
      final message = event.data.dartify();
      if (message == disconnectMessage) {
        controller.local.sink.close();
      } else {
        controller.local.sink.add(message);
      }
    }.toJS;
    controller.local.stream.listen(
      (message) => postMessage(message.jsify()),
      onDone: () {
        postMessage(disconnectMessage.toJS);
        close();
      },
    );
    return controller.foreign;
  }
}
