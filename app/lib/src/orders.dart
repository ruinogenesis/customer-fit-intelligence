import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'accounts.dart';
import 'events.dart' show apiBase, sendTimeout;

/// The sandbox's test cards (T603): no money is taken. One pays, one is
/// declined, so both can be tried on any device.
const sandboxCard = 'sandbox_card';
const declinedCard = 'sandbox_declined_card';

/// An order as the app sends it: what is in the cart, the test card, and
/// the total the customer saw before paying.
class Order {
  const Order({
    required this.orderId,
    required this.customerId,
    required this.restaurantId,
    required this.lines,
    required this.card,
    required this.total,
  });

  final String orderId;
  final String customerId;
  final String restaurantId;

  /// Each dish's id and how many, in the cart's order.
  final List<(String, int)> lines;
  final String card;

  /// In satang.
  final int total;

  Map<String, Object?> toJson() => {
        'order_id': orderId,
        'customer_id': customerId,
        'restaurant_id': restaurantId,
        'lines': [
          for (final (dishId, quantity) in lines)
            {'dish_id': dishId, 'quantity': quantity},
        ],
        'card': card,
        'total': total,
      };
}

/// One line of a receipt, at the price it was paid.
class ReceiptLine {
  const ReceiptLine({required this.name, required this.price, required this.quantity});

  final String name;
  final int price;
  final int quantity;
}

/// What the API kept for a paid order (receipts/{order_id}).
class Receipt {
  const Receipt({
    required this.orderId,
    required this.restaurantName,
    required this.lines,
    required this.food,
    required this.deliveryFee,
    required this.smallOrderFee,
    required this.total,
    required this.promisedEta,
  });

  factory Receipt.fromJson(Map<String, dynamic> json) => Receipt(
        orderId: json['order_id'] as String,
        restaurantName: json['restaurant_name'] as String,
        lines: [
          for (final line in json['lines'] as List<dynamic>)
            ReceiptLine(
              name: (line as Map<String, dynamic>)['name'] as String,
              price: line['price'] as int,
              quantity: line['quantity'] as int,
            ),
        ],
        food: json['food'] as int,
        deliveryFee: json['delivery_fee'] as int,
        smallOrderFee: json['small_order_fee'] as int,
        total: json['total'] as int,
        promisedEta: DateTime.parse(json['promised_eta'] as String),
      );

  final String orderId;
  final String restaurantName;
  final List<ReceiptLine> lines;
  final int food;
  final int deliveryFee;
  final int smallOrderFee;
  final int total;
  final DateTime promisedEta;
}

/// The API refused the order, and nothing was charged: a declined card
/// (402), or a closed restaurant, a dish gone, a total that changed or no
/// delivery address (409). message is the API's, for the customer.
class OrderRefused implements Exception {
  const OrderRefused(this.status, this.message);

  final int status;
  final String message;

  @override
  String toString() => 'The API refused the order ($status): $message';
}

/// What the app says when an order may not have reached the API: the same
/// order can be sent again, and is charged once (POST /orders).
const unsent = "Your order didn't go through. Pay again: you won't be charged twice.";

/// Where orders go, so tests can stand in for the API.
abstract class Orders {
  /// Places order and answers with its receipt. Sending the same order
  /// again answers with the same receipt, charged once.
  Future<Receipt> place(Order order);
}

/// Sends each order to POST /api/v1/orders with the customer's own ID token.
class ApiOrders implements Orders {
  ApiOrders(
    this._accounts, {
    http.Client? client,
    this._base = apiBase,
    this._timeout = sendTimeout,
  }) : _client = client ?? http.Client();

  final Accounts _accounts;
  final http.Client _client;
  final String _base;
  final Duration _timeout;

  @override
  Future<Receipt> place(Order order) => _place(order).timeout(_timeout);

  Future<Receipt> _place(Order order) async {
    final response = await _client.post(
      Uri.parse('$_base/api/v1/orders'),
      headers: {
        'Authorization': 'Bearer ${await _accounts.idToken()}',
        'Content-Type': 'application/json',
      },
      body: jsonEncode(order.toJson()),
    );
    final text = utf8.decode(response.bodyBytes);
    if (response.statusCode == 200 || response.statusCode == 201) {
      return Receipt.fromJson(jsonDecode(text) as Map<String, dynamic>);
    }
    throw OrderRefused(response.statusCode, _message(text));
  }

  /// The API's message, or a plain one when the answer has none.
  static String _message(String text) {
    Object? body;
    try {
      body = jsonDecode(text);
    } on FormatException {
      body = null;
    }
    if (body is Map<String, dynamic>) {
      final message = body['message'];
      if (message is String && message.isNotEmpty) return message;
    }
    return unsent;
  }
}
