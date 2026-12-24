// ignore_for_file: experimental_member_use
import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';

import 'package:drift/remote.dart';
import 'package:drift/wasm.dart';
import 'package:sqlite3/wasm.dart';
import 'package:web/web.dart' as web;

import 'web_port_channel.dart';

@JS('self')
external web.DedicatedWorkerGlobalScope get _self;

void main() {
  web.EventStreamProviders.messageEvent.forTarget(_self).listen(_handleOpen);
}

Future<void> _handleOpen(web.Event event) async {
  final message = event as web.MessageEvent;
  final data = message.data.dartify() as Map;
  final databaseName = data['databaseName'] as String;
  var key = data['key'] as String;
  final ports = message.ports.toDart;
  final driftPort = ports[0];
  final controlPort = ports[1];
  driftPort.start();
  controlPort.start();
  final fileSystem = await IndexedDbFileSystem.open(
    dbName: databaseName,
    vfsName: databaseName,
  );
  try {
    final sqlite = await WasmSqlite3.loadFromUrl(
      Uri.base.resolve('sqlite3mc.wasm'),
    );
    sqlite.registerVirtualFileSystem(fileSystem);
    final rawDatabase = sqlite.open(
      '/vault.db',
      vfs: 'multipleciphers-${fileSystem.name}',
    );
    final database = WasmDatabase.opened(
      rawDatabase,
      enableMigrations: true,
      setup: (db) {
        db.execute("PRAGMA key = '${_sqlQuote(key)}'");
        key = '';
      },
    );

    final server = DriftServer(database);
    await server.serve(driftPort.asDriftChannel(), serialize: true);
    await server.shutdown();
    await fileSystem.flush();
    await fileSystem.close();
    controlPort.postMessage(jsonEncode({'state': 'closed'}).toJS);
  } on Object catch (error, stack) {
    try {
      await fileSystem.flush();
      await fileSystem.close();
    } catch (_) {}
    controlPort.postMessage(
      jsonEncode({'state': 'error', 'error': '$error', 'stack': '$stack'}).toJS,
    );
  } finally {
    controlPort.close();
  }
}

String _sqlQuote(String value) => value.replaceAll("'", "''");
