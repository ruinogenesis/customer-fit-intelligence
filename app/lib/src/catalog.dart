import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'accounts.dart';
import 'events.dart' show apiBase, sendTimeout;

/// One dish on a restaurant's menu (T602).
class Dish {
  const Dish({
    required this.id,
    required this.name,
    required this.description,
    required this.price,
  });

  factory Dish.fromJson(Map<String, dynamic> json) => Dish(
        id: json['dish_id'] as String,
        name: json['name'] as String,
        description: json['description'] as String,
        price: json['price'] as int,
      );

  final String id;
  final String name;
  final String description;

  /// In satang, as all money.
  final int price;
}

/// A restaurant the app shows, with its menu.
class Restaurant {
  const Restaurant({
    required this.id,
    required this.name,
    required this.cuisine,
    required this.deliveryFee,
    required this.deliveryMinutes,
    required this.dishes,
  });

  factory Restaurant.fromJson(Map<String, dynamic> json) => Restaurant(
        id: json['restaurant_id'] as String,
        name: json['name'] as String,
        cuisine: json['cuisine'] as String,
        deliveryFee: json['delivery_fee'] as int,
        deliveryMinutes: json['delivery_minutes'] as int,
        dishes: [
          for (final dish in json['dishes'] as List<dynamic>)
            Dish.fromJson(dish as Map<String, dynamic>),
        ],
      );

  final String id;
  final String name;
  final String cuisine;

  /// In satang.
  final int deliveryFee;
  final int deliveryMinutes;
  final List<Dish> dishes;

  /// What the lists say under its name.
  String get summary {
    final fee = deliveryFee == 0 ? 'free delivery' : '${baht(deliveryFee)} delivery';
    return '$cuisine, $fee, about $deliveryMinutes min';
  }
}

/// The small-order fee (T603): added when the food comes to less than
/// under, as POST /orders charges it. GET /catalog says what it is.
class SmallOrder {
  const SmallOrder({required this.fee, required this.under});

  factory SmallOrder.fromJson(Map<String, dynamic> json) =>
      SmallOrder(fee: json['fee'] as int, under: json['under'] as int);

  /// In satang, as all money.
  final int fee;
  final int under;

  /// The fee for food worth this much.
  int feeFor(int food) => food < under ? fee : 0;
}

/// What GET /catalog answers: the open restaurants and the small-order fee.
class Catalog {
  const Catalog({required this.restaurants, required this.smallOrder});

  final List<Restaurant> restaurants;
  final SmallOrder smallOrder;
}

/// A dish that search found, with the restaurant it comes from.
class Found {
  const Found(this.restaurant, this.dish);

  final Restaurant restaurant;
  final Dish dish;
}

/// Money for people: whole baht when it is whole, else with satang.
String baht(int satang) => satang % 100 == 0
    ? '฿${satang ~/ 100}'
    : '฿${(satang / 100).toStringAsFixed(2)}';

/// The dishes that match every word of query in their own name, their
/// description, their restaurant's name or its cuisine, ignoring case.
/// Dishes whose own name matches come first; otherwise the catalog's order:
/// restaurants by name, then each menu's order.
List<Found> search(List<Restaurant> restaurants, String query) {
  final words = query
      .toLowerCase()
      .split(RegExp(r'\s+'))
      .where((word) => word.isNotEmpty)
      .toList();
  if (words.isEmpty) return const [];
  final named = <Found>[];
  final others = <Found>[];
  for (final restaurant in restaurants) {
    final place = '${restaurant.name} ${restaurant.cuisine}'.toLowerCase();
    for (final dish in restaurant.dishes) {
      final name = dish.name.toLowerCase();
      final about = '$name ${dish.description.toLowerCase()} $place';
      if (words.every(name.contains)) {
        named.add(Found(restaurant, dish));
      } else if (words.every(about.contains)) {
        others.add(Found(restaurant, dish));
      }
    }
  }
  return [...named, ...others];
}

/// Where the app gets the catalog, so tests can stand in for the API.
abstract class CatalogSource {
  /// Every open restaurant, by name, with its menu, and the small-order fee.
  Future<Catalog> load();
}

/// The API answered with something other than 200.
class CatalogRefused implements Exception {
  const CatalogRefused(this.status, this.body);

  final int status;
  final String body;

  @override
  String toString() => 'The API refused the catalog ($status): $body';
}

/// Reads GET /api/v1/catalog with the customer's own ID token, once per
/// visit: about 40 restaurants and 300 dishes, searched in the app.
class ApiCatalog implements CatalogSource {
  ApiCatalog(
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
  Future<Catalog> load() => _load().timeout(_timeout);

  Future<Catalog> _load() async {
    final response = await _client.get(
      Uri.parse('$_base/api/v1/catalog'),
      headers: {'Authorization': 'Bearer ${await _accounts.idToken()}'},
    );
    if (response.statusCode != 200) {
      throw CatalogRefused(response.statusCode, response.body);
    }
    final body = jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return Catalog(
      restaurants: [
        for (final restaurant in body['restaurants'] as List<dynamic>)
          Restaurant.fromJson(restaurant as Map<String, dynamic>),
      ],
      smallOrder: SmallOrder.fromJson(body['small_order'] as Map<String, dynamic>),
    );
  }
}
