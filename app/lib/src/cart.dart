import 'dart:math';

import 'package:flutter/foundation.dart';

import 'catalog.dart';
import 'events.dart' show uuid4;

/// The most of one dish a cart may hold: the API's limit too.
const mostOfADish = 20;

/// One dish in the cart, and how many.
class CartLine {
  const CartLine(this.dish, this.quantity);

  final Dish dish;
  final int quantity;

  int get price => dish.price * quantity;
}

/// What an order costs, as POST /orders charges it (cfi_api.pricing).
class Bill {
  const Bill({
    required this.food,
    required this.deliveryFee,
    required this.smallOrderFee,
    required this.toSkipSmallOrderFee,
  });

  /// In satang, as all money.
  final int food;
  final int deliveryFee;
  final int smallOrderFee;

  /// How much more food would skip the small-order fee; 0 without one.
  final int toSkipSmallOrderFee;

  int get total => food + deliveryFee + smallOrderFee;
}

/// The cart (T603): dishes from one restaurant at a time, in the order they
/// were added. Screens listen to it, so each shows the same cart.
class Cart extends ChangeNotifier {
  Cart({Random? random}) : _random = random ?? Random.secure();

  final Random _random;
  Restaurant? _restaurant;
  final _lines = <CartLine>[];
  String? _orderId;

  Restaurant? get restaurant => _restaurant;
  List<CartLine> get lines => List.unmodifiable(_lines);
  bool get isEmpty => _lines.isEmpty;

  /// How many dishes, counting each one as many times as it is ordered.
  int get count => _lines.fold(0, (sum, line) => sum + line.quantity);

  /// This cart's order, made once and kept until the cart changes, so a
  /// payment sent again after a lost answer is charged once (POST /orders).
  String get orderId => _orderId ??= uuid4(_random);

  int quantityOf(Dish dish) {
    for (final line in _lines) {
      if (line.dish.id == dish.id) return line.quantity;
    }
    return 0;
  }

  /// Whether a dish from restaurant may join without emptying the cart.
  bool takes(Restaurant restaurant) =>
      _restaurant == null || _restaurant!.id == restaurant.id;

  /// Adds one of dish, from restaurant. A cart holding another restaurant's
  /// dishes is emptied first: ask before calling this (takes).
  void add(Restaurant restaurant, Dish dish) {
    if (!takes(restaurant)) _lines.clear();
    _restaurant = restaurant;
    final at = _lines.indexWhere((line) => line.dish.id == dish.id);
    if (at < 0) {
      _lines.add(CartLine(dish, 1));
    } else if (_lines[at].quantity < mostOfADish) {
      _lines[at] = CartLine(dish, _lines[at].quantity + 1);
    } else {
      return;
    }
    _changed();
  }

  /// Takes one of dish out; the last one leaves the cart.
  void remove(Dish dish) {
    final at = _lines.indexWhere((line) => line.dish.id == dish.id);
    if (at < 0) return;
    final quantity = _lines[at].quantity - 1;
    if (quantity == 0) {
      _lines.removeAt(at);
    } else {
      _lines[at] = CartLine(_lines[at].dish, quantity);
    }
    if (_lines.isEmpty) _restaurant = null;
    _changed();
  }

  void clear() {
    _lines.clear();
    _restaurant = null;
    _changed();
  }

  /// What it costs now, with the small-order fee the catalog gave.
  Bill bill(SmallOrder smallOrder) {
    final food = _lines.fold(0, (sum, line) => sum + line.price);
    final smallOrderFee = smallOrder.feeFor(food);
    return Bill(
      food: food,
      deliveryFee: _restaurant?.deliveryFee ?? 0,
      smallOrderFee: smallOrderFee,
      toSkipSmallOrderFee: smallOrderFee == 0 ? 0 : smallOrder.under - food,
    );
  }

  /// Takes the menu and prices from a newer catalog: a dish no longer on the
  /// menu leaves the cart, and a restaurant no longer open empties it.
  void refresh(List<Restaurant> restaurants) {
    final current = _restaurant;
    if (current == null) return;
    final now = restaurants.where((restaurant) => restaurant.id == current.id);
    if (now.isEmpty) {
      clear();
      return;
    }
    final menu = {for (final dish in now.first.dishes) dish.id: dish};
    final kept = [
      for (final line in _lines)
        if (menu[line.dish.id] != null) CartLine(menu[line.dish.id]!, line.quantity),
    ];
    _lines
      ..clear()
      ..addAll(kept);
    _restaurant = _lines.isEmpty ? null : now.first;
    _changed();
  }

  void _changed() {
    _orderId = null;
    notifyListeners();
  }
}
