import 'dart:async';

import 'package:ordering/src/accounts.dart';
import 'package:ordering/src/addresses.dart';
import 'package:ordering/src/catalog.dart';
import 'package:ordering/src/deliveries.dart';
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
/// declined for the declined card, or refused or lost once when asked. With
/// a courier, each order paid for is handed to it, as the API's sandbox
/// courier gets each one (T604): preparing, 3 minutes later than promised.
class FakeOrders implements Orders {
  FakeOrders({this.courier});

  final FakeDeliveries? courier;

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
    courier?.orders.add(
      Tracking(
        orderId: order.orderId,
        restaurantName: restaurant.name,
        stage: Stage.preparing,
        placedAt: placedAt,
        promisedEta: eta,
        eta: eta.add(const Duration(minutes: 3)),
      ),
    );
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

/// Orders' tracking without the API: the customer's orders, delivered or
/// not, which a test moves along; or every check failing while failing.
class FakeDeliveries implements Deliveries {
  FakeDeliveries([List<Tracking>? orders]) : orders = orders ?? [];

  final List<Tracking> orders;
  bool failing = false;
  int checks = 0;
  int lists = 0;

  /// Each rating taken, by order id.
  final ratings = <String, Rating>{};

  /// When set, rate() is refused with it.
  RatingRefused? refusal;

  @override
  Future<List<Tracking>> onTheirWay() async {
    lists += 1;
    if (failing) throw Exception('offline');
    return [
      for (final order in orders)
        if (!order.delivered || !order.rated) order,
    ];
  }

  @override
  Future<void> rate(String orderId, Rating rating) async {
    if (failing) throw Exception('offline');
    final refused = refusal;
    if (refused != null) throw refused;
    final at = orders.indexWhere((order) => order.orderId == orderId);
    if (at < 0) throw OrderGone(orderId);
    ratings[orderId] = rating;
    orders[at] = _with(orders[at], rated: true);
  }

  @override
  Future<Tracking> track(String orderId) async {
    checks += 1;
    if (failing) throw Exception('offline');
    return orders.firstWhere(
      (order) => order.orderId == orderId,
      orElse: () => throw OrderGone(orderId),
    );
  }

  /// Moves an order to stage, arriving at eta.
  void move(String orderId, Stage stage, DateTime eta) {
    final at = orders.indexWhere((order) => order.orderId == orderId);
    orders[at] = _with(orders[at], stage: stage, eta: eta);
  }

  static Tracking _with(Tracking order, {Stage? stage, DateTime? eta, bool? rated}) =>
      Tracking(
        orderId: order.orderId,
        restaurantName: order.restaurantName,
        stage: stage ?? order.stage,
        placedAt: order.placedAt,
        promisedEta: order.promisedEta,
        eta: eta ?? order.eta,
        rated: rated ?? order.rated,
      );
}

/// An order from Krua Khun Mae at 06:00 UTC, promised for 06:30 and
/// arriving at 06:33: preparing.
final placedAt = DateTime.utc(2026, 12, 2, 6, 0);
final kruaOrder = Tracking(
  orderId: 'order-1',
  restaurantName: 'Krua Khun Mae',
  stage: Stage.preparing,
  placedAt: placedAt,
  promisedEta: placedAt.add(const Duration(minutes: 30)),
  eta: placedAt.add(const Duration(minutes: 33)),
);

/// The same order, delivered at 06:32 and not yet rated (T605).
final kruaDelivered = Tracking(
  orderId: 'order-1',
  restaurantName: 'Krua Khun Mae',
  stage: Stage.delivered,
  placedAt: placedAt,
  promisedEta: placedAt.add(const Duration(minutes: 30)),
  eta: placedAt.add(const Duration(minutes: 32)),
);
