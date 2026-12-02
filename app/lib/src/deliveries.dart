import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'accounts.dart';
import 'events.dart' show apiBase, sendTimeout;

/// Where an order is (T604), as the API's sandbox courier has it, and the
/// customer's rating of it once it is delivered (T605).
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
    this.rated = false,
  });

  factory Tracking.fromJson(Map<String, dynamic> json) => Tracking(
        orderId: json['order_id'] as String,
        restaurantName: json['restaurant_name'] as String,
        stage: _stages[json['status'] as String]!,
        placedAt: DateTime.parse(json['placed_at'] as String),
        promisedEta: DateTime.parse(json['promised_eta'] as String),
        eta: DateTime.parse(json['eta'] as String),
        rated: json['rated'] as bool,
      );

  final String orderId;
  final String restaurantName;
  final Stage stage;
  final DateTime placedAt;

  /// When it was promised, at payment.
  final DateTime promisedEta;

  /// When it arrives, as the courier goes; or when it did.
  final DateTime eta;

  /// Whether the customer has rated it (T605).
  final bool rated;

  bool get delivered => stage == Stage.delivered;

  /// Delivered and not rated yet: home asks how it was.
  bool get toRate => delivered && !rated;

  /// Minutes after the promise it arrives (or did), to the nearest one;
  /// below 0 is early.
  int get minutesLate => (eta.difference(promisedEta).inSeconds / 60).round();
}

/// A customer's stars for a delivered order, 1 to 5 each (T605). Any of the
/// three may be left out, but not all of them.
class Rating {
  const Rating({this.food, this.courier, this.accuracy});

  final int? food;
  final int? courier;
  final int? accuracy;

  bool get isEmpty => food == null && courier == null && accuracy == null;

  /// What POST .../rating takes: the stars given, and nothing for the rest.
  Map<String, int> toJson() => {
        'food': ?food,
        'courier': ?courier,
        'accuracy': ?accuracy,
      };
}

/// The API did not take the rating: message is its own, for the customer,
/// or [unrated] when it gave none.
class RatingRefused implements Exception {
  const RatingRefused(this.status, this.message);

  final int status;
  final String message;

  @override
  String toString() => 'The API refused the rating ($status): $message';
}

/// What the app says when a rating may not have reached the API: the same
/// stars can be sent again, and count once.
const unrated = "Your rating didn't go through. Send it again.";

/// The order is not there: not the customer's, or over 30 days old.
class OrderGone implements Exception {
  const OrderGone(this.orderId);

  final String orderId;

  @override
  String toString() => 'No such order: $orderId';
}

/// Where the app follows orders, so tests can stand in for the API.
abstract class Deliveries {
  /// The customer's orders not yet delivered, and those delivered in the
  /// last 24 hours still to be rated; soonest first.
  Future<List<Tracking>> onTheirWay();

  /// Where one order is. Throws OrderGone when it is not there.
  Future<Tracking> track(String orderId);

  /// Rates a delivered order, once. Throws RatingRefused when the API does
  /// not take it.
  Future<void> rate(String orderId, Rating rating);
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

  /// The API's message, or [unrated] when the answer has none.
  static String _message(http.Response response) {
    Object? body;
    try {
      body = jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      body = null;
    }
    if (body is Map<String, dynamic>) {
      final message = body['message'];
      if (message is String && message.isNotEmpty) return message;
    }
    return unrated;
  }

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

  @override
  Future<void> rate(String orderId, Rating rating) =>
      _rate(orderId, rating).timeout(_timeout);

  Future<void> _rate(String orderId, Rating rating) async {
    final response = await _client.post(
      Uri.parse('$_deliveries/${Uri.encodeComponent(orderId)}/rating'),
      headers: {
        'Authorization': 'Bearer ${await _accounts.idToken()}',
        'Content-Type': 'application/json',
      },
      body: jsonEncode(rating.toJson()),
    );
    if (response.statusCode == 200 || response.statusCode == 201) return;
    throw RatingRefused(response.statusCode, _message(response));
  }
}
