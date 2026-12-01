import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ordering/src/events.dart';

import 'fakes.dart';

final uuid = RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$');

ApiEvents sender(FakeAccounts accounts, MockClient client) => ApiEvents(
      accounts,
      client: client,
      now: () => DateTime.utc(2026, 11, 30, 15),
      random: Random(1),
      base: 'https://api.example',
    );

void main() {
  test('a consent answer goes to POST /events as the customer, in schema v1', () async {
    final sent = <http.Request>[];
    final client = MockClient((request) async {
      sent.add(request);
      return http.Response('{}', 201);
    });
    await sender(FakeAccounts(signedIn: true), client)
        .consentChanged(marketing: true, source: 'sign_up');
    expect(sent, hasLength(1));
    final request = sent.single;
    expect(request.method, 'POST');
    expect(request.url.toString(), 'https://api.example/api/v1/events');
    expect(request.headers['Authorization'], 'Bearer token-1');
    expect(request.headers['Content-Type'], startsWith('application/json'));
    final event = jsonDecode(request.body) as Map<String, dynamic>;
    expect(event.keys, unorderedEquals([
      'event_id',
      'type',
      'customer_id',
      'occurred_at',
      'schema_version',
      'payload',
    ]));
    expect(event['event_id'], matches(uuid));
    expect(event['type'], 'consent_changed');
    expect(event['customer_id'], 'cust-1');
    expect(event['occurred_at'], '2026-11-30T15:00:00.000Z');
    expect(event['schema_version'], 1);
    expect(event['payload'], {'marketing': true, 'source': 'sign_up'});
  });

  test('a refusal is an error, with what the API said', () async {
    final client = MockClient((request) async => http.Response('{"code": "forbidden"}', 403));
    final events = sender(FakeAccounts(signedIn: true), client);
    await expectLater(
      events.consentChanged(marketing: false, source: 'sign_up'),
      throwsA(isA<EventRefused>().having((e) => e.status, 'status', 403)),
    );
  });

  test('nothing is sent when nobody is signed in', () async {
    var calls = 0;
    final client = MockClient((request) async {
      calls += 1;
      return http.Response('{}', 201);
    });
    await expectLater(
      sender(FakeAccounts(), client).consentChanged(marketing: true, source: 'sign_up'),
      throwsStateError,
    );
    expect(calls, 0);
  });

  test('a send that never answers fails, so it can be tried again', () async {
    final never = Completer<http.Response>();
    final client = MockClient((request) => never.future);
    final events = ApiEvents(
      FakeAccounts(signedIn: true),
      client: client,
      base: 'https://api.example',
      timeout: const Duration(milliseconds: 10),
    );
    await expectLater(
      events.consentChanged(marketing: true, source: 'sign_up'),
      throwsA(isA<TimeoutException>()),
    );
  });

  test('every event id is a new version 4 UUID', () {
    final random = Random(7);
    final ids = {for (var i = 0; i < 1000; i++) uuid4(random)};
    expect(ids, hasLength(1000));
    expect(ids.every(uuid.hasMatch), isTrue);
  });
}
