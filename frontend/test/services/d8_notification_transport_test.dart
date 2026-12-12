import 'dart:async';
import 'dart:convert';
import 'package:amina/services/api_client.dart';
import 'package:amina/services/auth_epoch.dart';
import 'package:amina/services/auth_service.dart';
import 'package:amina/services/d2_notification_gateway.dart';
import 'package:chopper/chopper.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mocktail/mocktail.dart';

class _Api extends Mock implements ApiClient {}
class _Auth extends Mock implements AuthService {}

Map<String, dynamic> envelope({String locale = 'fr', bool altered = false}) {
  const texts = {
    'fr': 'IAMINA peut proposer au maximum deux informations non medicales en sept jours, et une par jour. Desactivez cette option a tout moment. Aucun rappel de traitement ni notification push.',
    'en': 'IAMINA may offer at most two non-medical updates in seven days, and one per day. You can turn this off at any time. No treatment reminders or push notifications.',
    'ar': 'يمكن لإيامينا اقتراح إشعارين غير طبيين كحد أقصى خلال سبعة أيام، وإشعار واحد في اليوم. يمكنك إيقاف ذلك في أي وقت. دون تذكيرات علاجية أو إشعارات فورية.',
  };
  final text = texts[locale]!;
  return {
    'purpose': 'd2_in_app_notifications',
    'in_app_enabled': true,
    'browser_push_enabled': false,
    'proactive_opt_in': false,
    'unread_count': 0,
    'items': [],
    'csrf_token': 'synthetic-csrf',
    'consent': {
      'locale': locale,
      'notice_version': 'd2.inapp.proactivity.2026-11-08.v1',
      'notice_text': altered ? 'Synthetic altered consent copy' : text,
      'notice_digest': sha256.convert(utf8.encode(text)).toString(),
    },
  };
}

http.Response response(Map<String, dynamic> data) => http.Response(
  jsonEncode(data), 200, headers: {'content-type': 'application/json; charset=utf-8'});

D2ApiNotificationGateway fixture(
  Future<http.Response> Function(http.Request) respond, {
  bool Function()? unlocked,
}) {
  final auth = _Auth();
  when(() => auth.getIdToken()).thenAnswer((_) async => 'synthetic-token');
  final chopper = ChopperClient(
    baseUrl: Uri.parse('https://d8-test.invalid'),
    client: MockClient(respond),
    converter: const JsonConverter(),
    interceptors: [
      AuthInterceptor(auth, canUsePatientSyncTransport: unlocked ?? () => true,
        canUseClinicalTransport: () => false),
    ],
  );
  addTearDown(chopper.dispose);
  final api = _Api();
  when(() => api.client).thenReturn(chopper);
  return D2ApiNotificationGateway(api);
}

void main() {
  test('D8 real gateway forwards consent only after explicit action', () async {
    final requests = <http.Request>[];
    final gateway = fixture((req) async {
      requests.add(req);
      return response(envelope());
    });
    final state = await gateway.inbox('fr');
    expect(requests.single.method, 'GET');
    expect(requests.single.url.queryParameters['locale'], 'fr');
    expect(state.proactivityEnabled, isFalse);
    await gateway.enable(state);
    expect(requests.map((r) => r.method), ['GET', 'PUT', 'GET']);
    final write = requests[1];
    expect(write.url.path, '/api/v1/account/notifications/proactivity');
    expect(write.headers['x-csrftoken'], 'synthetic-csrf');
    expect(jsonDecode(write.body), {
      'locale': 'fr',
      'notice_version': state.noticeVersion,
      'notice_digest': state.noticeDigest,
      'acknowledgment': 'ENABLE_D2_IN_APP_PROACTIVITY',
    });
  });
  test('D8 notification transport is blocked while locked', () async {
    var calls = 0;
    final gateway = fixture((req) async {
      calls++;
      return response(envelope());
    }, unlocked: () => false);
    await expectLater(gateway.inbox('fr'), throwsStateError);
    expect(calls, 0);
  });
  test('D8 stale network response cannot return after epoch retirement', () async {
    final entered = Completer<void>();
    final pending = Completer<http.Response>();
    final gateway = fixture((req) {
      entered.complete();
      return pending.future;
    });
    final result = gateway.inbox('fr');
    final assertion = expectLater(result, throwsStateError);
    await entered.future;
    AuthEpoch.advance();
    pending.complete(response(envelope()));
    await assertion;
  });
  test('D8 stale mutation cannot start a fresh read after epoch retirement', () async {
    final entered = Completer<void>();
    final pending = Completer<http.Response>();
    final requests = <String>[];
    final gateway = fixture((req) async {
      requests.add(req.method);
      if (req.method == 'PUT') {
        entered.complete();
        return pending.future;
      }
      return response(envelope());
    });
    final state = await gateway.inbox('fr');
    final result = gateway.enable(state);
    final assertion = expectLater(result, throwsStateError);
    await entered.future;
    AuthEpoch.advance();
    pending.complete(response(envelope()));
    await assertion;
    expect(requests, ['GET','PUT']);
  });
  for (final locale in ['fr', 'en', 'ar']) {
    test('D8 exact server consent text and UTF8 digest $locale', () async {
      final gateway = fixture((req) async => response(envelope(locale: locale)));
      final state = await gateway.inbox(locale);
      expect(state.locale, locale);
      expect(state.noticeText, (envelope(locale: locale)['consent'] as Map)['notice_text']);
      expect(state.noticeDigest, sha256.convert(utf8.encode(state.noticeText)).toString());
    });
  }
  test('D8 consent response must match requested locale', () async {
    final gateway = fixture((req) async => response(envelope(locale: 'ar')));
    await expectLater(gateway.inbox('fr'), throwsStateError);
  });
  test('D8 consent digest must match the displayed UTF8 text', () async {
    final gateway = fixture((req) async => response(envelope(altered: true)));
    await expectLater(gateway.inbox('fr'), throwsStateError);
  });
}
