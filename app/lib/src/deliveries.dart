import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'accounts.dart';
import 'events.dart' show apiBase, sendTimeout;

/// Where an order is (T604), as the API's sandbox courier has it.
enum Stage { preparing, onTheWay, delivered }

const _stages = {
  'preparing': Stage.preparing,
  'on_the_way': Stage.onTheWay,
  'delivered': Stage.delivered,
};

/// One order on its way, or delivered: what the tracking screen shows.
class Tracking {
  const Tracking({
    required this.orderId,
    required this.restaurantName,
    required this.stage,
    required this.placedAt,
    required this.promisedEta,
    required this.eta,
  });

  factory Tracking.fromJson(Map<String, dynamic> json) => Tracking(
        orderId: json['order_id'] as String,
        restaurantName: json['restaurant_name'] as String,
        stage: _stages[json['status'] as String]!,
        placedAt: DateTime.parse(json['placed_at'] as String),
        promisedEta: DateTime.parse(json['promised_eta'] as String),
        eta: DateTime.parse(json['eta'] as String),
      );

  final String orderId;
  final String restaurantName;
  final Stage stage;
  final DateTime placedAt;

  /// When it was promised, at payment.
  final DateTime promisedEta;

  /// When it arrives, as the courier goes; or when it did.
  final DateTime eta;

  bool get delivered => stage == Stage.delivered;

  /// Minutes after the promise it arrives (or did), to the nearest one;
  /// below 0 is early.
  int get minutesLate => (eta.difference(promisedEta).inSeconds / 60).round();
}

/// The order is not there: not the customer's, or over 30 days old.
class OrderGone implements Exception {
  const OrderGone(this.orderId);

  final String orderId;

  @override
  String toString() => 'No such order: $orderId';
}

/// Where the app follows orders, so tests can stand in for the API.
abstract class Deliveries {
  /// The customer's orders not yet delivered, soonest first.
  Future<List<Tracking>> onTheirWay();

  /// Where one order is. Throws OrderGone when it is not there.
  Future<Tracking> track(String orderId);
}

/// /api/v1/profiles/{their id}/deliveries, with the customer's own ID token.
class ApiDeliveries implements Deliveries {
  ApiDeliveries(
    this._accounts, {
    http.Client? client,
    this._base = apiBase,
    this._timeout = sendTimeout,
  }) : _client = client ?? http.Client();

  final Accounts _accounts;
  final http.Client _client;
  final String _base;
  final Duration _timeout;

  String get _deliveries {
    final customer = _accounts.current;
    if (customer == null) throw StateError('Nobody is signed in.');
    return '$_base/api/v1/profiles/${Uri.encodeComponent(customer.id)}/deliveries';
  }

  Future<http.Response> _get(String url) async => _client.get(
        Uri.parse(url),
        headers: {'Authorization': 'Bearer ${await _accounts.idToken()}'},
      );

  static Map<String, dynamic> _json(http.Response response) =>
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;

  @override
  Future<List<Tracking>> onTheirWay() => _onTheirWay().timeout(_timeout);

  Future<List<Tracking>> _onTheirWay() async {
    final response = await _get(_deliveries);
    if (response.statusCode != 200) {
      throw http.ClientException('Deliveries answered ${response.statusCode}');
    }
    return [
      for (final each in _json(response)['deliveries'] as List<dynamic>)
        Tracking.fromJson(each as Map<String, dynamic>),
    ];
  }

  @override
  Future<Tracking> track(String orderId) => _track(orderId).timeout(_timeout);

  Future<Tracking> _track(String orderId) async {
    final response = await _get('$_deliveries/${Uri.encodeComponent(orderId)}');
    if (response.statusCode == 404) throw OrderGone(orderId);
    if (response.statusCode != 200) {
      throw http.ClientException('Tracking answered ${response.statusCode}');
    }
    return Tracking.fromJson(_json(response));
  }
}
