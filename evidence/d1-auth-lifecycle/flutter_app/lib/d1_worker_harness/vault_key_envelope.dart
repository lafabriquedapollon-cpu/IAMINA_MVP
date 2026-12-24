import 'dart:convert';

import 'package:cryptography/cryptography.dart';

const _kdfMemoryKiB = 19 * 1024;
const _kdfIterations = 2;
const _kdfParallelism = 1;
const _kdfHashLength = 32;

final _argon2id = Argon2id(
  parallelism: _kdfParallelism,
  memory: _kdfMemoryKiB,
  iterations: _kdfIterations,
  hashLength: _kdfHashLength,
);
final _aesGcm = AesGcm.with256bits();

Future<Map<String, Object?>> wrapVaultKey({
  required String vaultId,
  required String purpose,
  required String secret,
  required List<int> vaultKey,
}) async {
  final salt = SecretKeyData.random(length: 16).bytes.toList();
  final nonce = _aesGcm.newNonce();
  final secretBytes = utf8.encode(secret);
  final passwordKey = SecretKeyData(secretBytes, overwriteWhenDestroyed: true);
  SecretKey? wrappingKey;
  try {
    wrappingKey = await _argon2id.deriveKey(
      secretKey: passwordKey,
      nonce: salt,
    );
    final box = await _aesGcm.encrypt(
      vaultKey,
      secretKey: wrappingKey,
      nonce: nonce,
      aad: _aad(vaultId, purpose),
    );
    return {
      'version': 1,
      'vaultId': vaultId,
      'purpose': purpose,
      'kdf': 'Argon2id',
      'kdfVersion': 19,
      'memoryKiB': _kdfMemoryKiB,
      'iterations': _kdfIterations,
      'parallelism': _kdfParallelism,
      'salt': base64Url.encode(salt),
      'cipher': 'AES-256-GCM',
      'nonce': base64Url.encode(box.nonce),
      'ciphertext': base64Url.encode(box.cipherText),
      'mac': base64Url.encode(box.mac.bytes),
    };
  } finally {
    passwordKey.destroy();
    passwordKey.destroy();
    if (wrappingKey is SecretKeyData) wrappingKey.destroy();
    secretBytes.fillRange(0, secretBytes.length, 0);
    salt.fillRange(0, salt.length, 0);
  }
}

Future<List<int>> unwrapVaultKey({
  required Map<String, Object?> envelope,
  required String expectedVaultId,
  required String expectedPurpose,
  required String secret,
}) async {
  if (envelope['version'] != 1 ||
      envelope['vaultId'] != expectedVaultId ||
      envelope['purpose'] != expectedPurpose ||
      envelope['kdf'] != 'Argon2id' ||
      envelope['kdfVersion'] != 19 ||
      envelope['memoryKiB'] != _kdfMemoryKiB ||
      envelope['iterations'] != _kdfIterations ||
      envelope['parallelism'] != _kdfParallelism ||
      envelope['cipher'] != 'AES-256-GCM') {
    throw const FormatException('Unsupported or mismatched key envelope');
  }
  final salt = base64Url.decode(envelope['salt'] as String);
  final secretBytes = utf8.encode(secret);
  final passwordKey = SecretKeyData(secretBytes, overwriteWhenDestroyed: true);
  SecretKey? wrappingKey;
  try {
    wrappingKey = await _argon2id.deriveKey(
      secretKey: passwordKey,
      nonce: salt,
    );
    final box = SecretBox(
      base64Url.decode(envelope['ciphertext'] as String),
      nonce: base64Url.decode(envelope['nonce'] as String),
      mac: Mac(base64Url.decode(envelope['mac'] as String)),
    );
    return await _aesGcm.decrypt(
      box,
      secretKey: wrappingKey,
      aad: _aad(expectedVaultId, expectedPurpose),
    );
  } finally {
    if (wrappingKey is SecretKeyData) wrappingKey.destroy();
    secretBytes.fillRange(0, secretBytes.length, 0);
    salt.fillRange(0, salt.length, 0);
  }
}

List<int> _aad(String vaultId, String purpose) =>
    utf8.encode('IAMINA-D1-WRAP-v1|$vaultId|$purpose');
