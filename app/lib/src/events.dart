import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:http/http.dart' as http;

import 'accounts.dart';

/// The CFI API the app sends events to; dev's unless built with
/// --dart-define=CFI_API=https://...
const apiBase = String.fromEnvironment(
  'CFI_API',
  defaultValue: 'https://cfi-api-502930568433.asia-southeast3.run.app',
);

/// The events schema the API takes (fitcore.schemas).
const schemaVersion = 1;

/// How long sending an event may take, from asking for the ID token to the
/// API's answer, before it fails and can be tried again. The API's first
/// answer after a quiet spell takes a few seconds: it starts from zero.
const sendTimeout = Duration(seconds: 20);

/// What the app tells the API about the signed-in customer.
abstract class Events {
  /// The customer gave (true) or refused marketing consent; source is where
  /// they answered: sign_up, settings or support (T610).
  Future<void> consentChanged({required bool marketing, required String source});
}

/// The API answered with something other than 200 or 201.
class EventRefused implements Exception {
  const EventRefused(this.status, this.body);

  final int status;
  final String body;

  @override
  String toString() => 'The API refused the event ($status): $body';
}

/// Sends each event to POST /api/v1/events with the customer's own ID token,
/// which the API accepts for events about that customer only.
class ApiEvents implements Events {
  ApiEvents(
    this._accounts, {
    http.Client? client,
    DateTime Function()? now,
    Random? random,
    this._base = apiBase,
    this._timeout = sendTimeout,
  })  : _client = client ?? http.Client(),
        _now = now ?? DateTime.now,
        _random = random ?? Random.secure();

  final Accounts _accounts;
  final http.Client _client;
  final DateTime Function() _now;
  final Random _random;
  final String _base;
  final Duration _timeout;

  @override
  Future<void> consentChanged({required bool marketing, required String source}) =>
      _send('consent_changed', {'marketing': marketing, 'source': source})
          .timeout(_timeout);

  Future<void> _send(String type, Map<String, Object?> payload) async {
    final customer = _accounts.current;
    if (customer == null) throw StateError('Nobody is signed in.');
    final event = {
      'event_id': uuid4(_random),
      'type': type,
      'customer_id': customer.id,
      'occurred_at': _now().toUtc().toIso8601String(),
      'schema_version': schemaVersion,
      'payload': payload,
    };
    final response = await _client.post(
      Uri.parse('$_base/api/v1/events'),
      headers: {
        'Authorization': 'Bearer ${await _accounts.idToken()}',
        'Content-Type': 'application/json',
      },
      body: jsonEncode(event),
    );
    if (response.statusCode != 200 && response.statusCode != 201) {
      throw EventRefused(response.statusCode, response.body);
    }
  }
}

/// A random (version 4) UUID, as every event_id is.
String uuid4(Random random) {
  final bytes = List<int>.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-'
      '${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}
