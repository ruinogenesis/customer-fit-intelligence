import 'dart:async';

import 'package:ordering/src/accounts.dart';
import 'package:ordering/src/addresses.dart';
import 'package:ordering/src/catalog.dart';
import 'package:ordering/src/events.dart';
import 'package:ordering/src/orders.dart';

const ann = Customer(id: 'cust-1', name: 'Ann', email: 'ann@example.com');

/// Sign-in without Firebase: Google says yes at once, or throws.
class FakeAccounts implements Accounts {
  FakeAccounts({this.isNew = true, bool signedIn = false})
      : _current = signedIn ? ann : null;

  final _changes = StreamController<Customer?>.broadcast();
  Customer? _current;
  bool isNew;
  Object? failSignIn;

  @override
  Stream<Customer?> get changes => _changes.stream;

  @override
  Customer? get current => _current;

  @override
  Future<bool> signInWithGoogle() async {
    final failure = failSignIn;
    if (failure != null) throw failure;
    _current = ann;
    _changes.add(ann);
    return isNew;
  }

  @override
  Future<String> idToken() async => 'token-1';

  @override
  Future<void> signOut() async {
    _current = null;
    _changes.add(null);
  }
}

/// Records the answers; fails as many times as asked first.
class FakeEvents implements Events {
  final answers = <(bool, String)>[];
  int failures = 0;

  @override
  Future<void> consentChanged({required bool marketing, required String source}) async {
    if (failures > 0) {
      failures -= 1;
      throw Exception('offline');
    }
    answers.add((marketing, source));
  }
}

const padThai = Dish(
  id: 'rest-00-01',
  name: 'Pad thai with shrimp',
  description: 'Rice noodles with egg, tofu and peanuts',
  price: 8000,
);
const greenCurry = Dish(
  id: 'rest-00-06',
  name: 'Green curry with chicken',
  description: 'Coconut green curry with Thai eggplant and basil',
  price: 9500,
);
const somTam = Dish(
  id: 'rest-01-01',
  name: 'Som tam Thai',
  description: 'Green papaya salad with peanuts, dried shrimp and lime',
  price: 6000,
);
const gaiYang = Dish(
  id: 'rest-01-04',
  name: 'Gai yang',
  description: 'Half a grilled marinated chicken',
  price: 14050,
);
const kruaKhunMae = Restaurant(
  id: 'rest-00',
  name: 'Krua Khun Mae',
  cuisine: 'Thai street food',
  deliveryFee: 1500,
  deliveryMinutes: 30,
  dishes: [padThai, greenCurry],
);
const somTamNua = Restaurant(
  id: 'rest-01',
  name: 'Som Tam Nua',
  cuisine: 'Isan',
  deliveryFee: 0,
  deliveryMinutes: 25,
  dishes: [somTam, gaiYang],
);

/// Two restaurants, by name, as GET /catalog lists them.
const sample = [kruaKhunMae, somTamNua];

/// The API's small-order fee: ฿20 under ฿100 of food.
const smallOrder = SmallOrder(fee: 2000, under: 10000);

/// The catalog without the API: it loads at once, or fails as many times as
/// asked first. Change restaurants to change what the next load says.
class FakeCatalog implements CatalogSource {
  FakeCatalog({this.restaurants = sample, this.failures = 0});

  List<Restaurant> restaurants;
  int failures;
  int loads = 0;

  @override
  Future<Catalog> load() async {
    loads += 1;
    if (failures > 0) {
      failures -= 1;
      throw Exception('offline');
    }
    return Catalog(restaurants: restaurants, smallOrder: smallOrder);
  }
}

/// When every fake order should arrive: shown as the phone's own time.
final eta = DateTime.utc(2026, 12, 2, 6, 30);

/// Orders without the API: priced from the sample as the API prices them,
/// declined for the declined card, or refused or lost once when asked.
class FakeOrders implements Orders {
  /// Every order sent, kept or not.
  final attempts = <Order>[];

  /// The orders kept: paid for.
  final placed = <Order>[];

  /// Refuses the next order this way, once.
  OrderRefused? refuse;

  /// Loses the next order, as a dropped connection would, once.
  bool lose = false;

  @override
  Future<Receipt> place(Order order) async {
    attempts.add(order);
    final refusal = refuse;
    if (refusal != null) {
      refuse = null;
      throw refusal;
    }
    if (lose) {
      lose = false;
      throw TimeoutException('no answer');
    }
    if (order.card == declinedCard) {
      throw const OrderRefused(402, 'The card was declined, so nothing was charged.');
    }
    placed.add(order);
    final restaurant = sample.firstWhere((each) => each.id == order.restaurantId);
    final menu = {for (final dish in restaurant.dishes) dish.id: dish};
    final lines = [
      for (final (dishId, quantity) in order.lines)
        ReceiptLine(
          name: menu[dishId]!.name,
          price: menu[dishId]!.price,
          quantity: quantity,
        ),
    ];
    final food = lines.fold(0, (sum, line) => sum + line.price * line.quantity);
    final smallOrderFee = smallOrder.feeFor(food);
    return Receipt(
      orderId: order.orderId,
      restaurantName: restaurant.name,
      lines: lines,
      food: food,
      deliveryFee: restaurant.deliveryFee,
      smallOrderFee: smallOrderFee,
      total: food + restaurant.deliveryFee + smallOrderFee,
      promisedEta: eta,
    );
  }
}

/// The customer's address without the API: kept here, trimmed as the API
/// trims it; each call fails while failures lasts.
class FakeAddresses implements Addresses {
  FakeAddresses({this.saved, this.failures = 0});

  DeliveryAddress? saved;
  int failures;

  void _maybeFail() {
    if (failures > 0) {
      failures -= 1;
      throw Exception('offline');
    }
  }

  @override
  Future<DeliveryAddress?> load() async {
    _maybeFail();
    return saved;
  }

  @override
  Future<DeliveryAddress> save(DeliveryAddress address) async {
    _maybeFail();
    final kept = DeliveryAddress(
      address: address.address.trim(),
      courierNote: address.courierNote.trim(),
    );
    saved = kept;
    return kept;
  }

  @override
  Future<void> delete() async {
    _maybeFail();
    saved = null;
  }
}
