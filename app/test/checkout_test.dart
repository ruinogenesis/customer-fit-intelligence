import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ordering/src/addresses.dart';
import 'package:ordering/src/catalog.dart';
import 'package:ordering/src/checkout.dart';
import 'package:ordering/src/orders.dart';

import 'fakes.dart';
import 'helpers.dart';

const silom = DeliveryAddress(
  address: '1 Silom Road, Bangkok 10500',
  courierNote: 'Gate 2',
);

/// Signed in at home, on a screen tall enough to show a whole cart.
Future<void> shop(
  WidgetTester tester, {
  FakeCatalog? catalog,
  FakeAddresses? addresses,
  FakeOrders? orders,
}) async {
  tester.view.physicalSize = const Size(800, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await open(
    tester,
    FakeAccounts(signedIn: true),
    FakeEvents(),
    catalog,
    addresses ?? FakeAddresses(saved: silom),
    orders,
  );
}

/// From home: a restaurant, a dish, then Add to cart.
Future<void> add(WidgetTester tester, String restaurant, String dish) async {
  await tapText(tester, restaurant);
  await tapText(tester, dish);
  await tapText(tester, 'Add to cart');
}

bool enabled(WidgetTester tester, String label) =>
    tester.widget<FilledButton>(find.widgetWithText(FilledButton, label)).onPressed !=
    null;

void main() {
  testWidgets('an order goes from a dish to a receipt, every fee shown first',
      (tester) async {
    final orders = FakeOrders();
    await shop(tester, orders: orders);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tapText(tester, 'View cart: 1 item, ฿80');
    expect(find.text('Small-order fee'), findsOneWidget);
    expect(find.text('Add ฿20 more to skip the small-order fee.'), findsOneWidget);
    expect(find.text('฿115'), findsOneWidget);
    expect(find.text('1 Silom Road, Bangkok 10500'), findsOneWidget);
    expect(find.text('Note: Gate 2'), findsOneWidget);
    await tapText(tester, 'Pay ฿115');
    final order = orders.placed.single;
    expect(order.customerId, 'cust-1');
    expect(order.restaurantId, 'rest-00');
    expect(order.lines, [('rest-00-01', 1)]);
    expect(order.card, sandboxCard);
    expect(order.total, 11500);
    expect(find.text('Order placed'), findsOneWidget);
    expect(find.text('Krua Khun Mae has your order.'), findsOneWidget);
    expect(find.text('It should arrive around ${clock(eta)}.'), findsOneWidget);
    await tapText(tester, 'Back to restaurants');
    expect(find.text('Hello, Ann'), findsOneWidget);
    expect(find.textContaining('View cart'), findsNothing);
  });

  testWidgets('more food skips the small-order fee, and one less brings it back',
      (tester) async {
    await shop(tester);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tapText(tester, 'View cart: 1 item, ฿80');
    await tester.tap(find.byTooltip('One more'));
    await tester.pumpAndSettle();
    expect(find.text('Small-order fee'), findsNothing);
    expect(find.text('Pay ฿175'), findsOneWidget);
    await tester.tap(find.byTooltip('One less'));
    await tester.pumpAndSettle();
    expect(find.text('Pay ฿115'), findsOneWidget);
    await tester.tap(find.byTooltip('One less'));
    await tester.pumpAndSettle();
    expect(find.text('Your cart is empty.'), findsOneWidget);
  });

  testWidgets('checkout asks for an address first, then pays', (tester) async {
    final orders = FakeOrders();
    await shop(tester, addresses: FakeAddresses(), orders: orders);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tapText(tester, 'View cart: 1 item, ฿80');
    expect(find.text('Add a delivery address before you pay.'), findsOneWidget);
    expect(enabled(tester, 'Pay ฿115'), isFalse);
    await tapText(tester, 'Add an address');
    await tester.enterText(
      find.widgetWithText(TextField, 'Address'),
      '1 Silom Road, Bangkok 10500',
    );
    await tester.pump();
    await tapText(tester, 'Save address');
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('1 Silom Road, Bangkok 10500'), findsOneWidget);
    expect(enabled(tester, 'Pay ฿115'), isTrue);
    await tapText(tester, 'Pay ฿115');
    expect(orders.placed, hasLength(1));
  });

  testWidgets('a declined card says so and charges nothing; the other pays',
      (tester) async {
    final orders = FakeOrders();
    await shop(tester, orders: orders);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tapText(tester, 'View cart: 1 item, ฿80');
    await tapText(tester, 'Test card that is declined');
    await tapText(tester, 'Pay ฿115');
    expect(
      find.text('The card was declined, so nothing was charged.'),
      findsOneWidget,
    );
    expect(orders.placed, isEmpty);
    await tapText(tester, 'Test card that pays');
    await tapText(tester, 'Pay ฿115');
    expect(orders.placed.single.card, sandboxCard);
    expect(find.text('Order placed'), findsOneWidget);
  });

  testWidgets("another restaurant's dish asks before starting a new cart",
      (tester) async {
    await shop(tester);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tester.pageBack();
    await tester.pumpAndSettle();
    await add(tester, 'Som Tam Nua', 'Som tam Thai');
    expect(find.text('Start a new cart?'), findsOneWidget);
    await tapText(tester, 'Cancel');
    expect(find.text('View cart: 1 item, ฿80'), findsOneWidget);
    await tapText(tester, 'Add to cart');
    await tapText(tester, 'Start a new cart');
    expect(find.text('View cart: 1 item, ฿60'), findsOneWidget);
  });

  testWidgets('a total that changed is shown again before paying it',
      (tester) async {
    final catalog = FakeCatalog();
    final orders = FakeOrders()
      ..refuse = const OrderRefused(
        409,
        'The total has changed to ฿125. Check your cart and pay again.',
      );
    await shop(tester, catalog: catalog, orders: orders);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tapText(tester, 'View cart: 1 item, ฿80');
    // The delivery fee went up after home read the catalog.
    catalog.restaurants = const [
      Restaurant(
        id: 'rest-00',
        name: 'Krua Khun Mae',
        cuisine: 'Thai street food',
        deliveryFee: 2500,
        deliveryMinutes: 30,
        dishes: [padThai, greenCurry],
      ),
      somTamNua,
    ];
    await tapText(tester, 'Pay ฿115');
    expect(
      find.text('The total has changed to ฿125. Check your cart and pay again.'),
      findsOneWidget,
    );
    expect(orders.placed, isEmpty);
    await tapText(tester, 'Pay ฿125');
    expect(orders.placed.single.total, 12500);
  });

  testWidgets('a payment with no answer can be sent again, as the same order',
      (tester) async {
    final orders = FakeOrders()..lose = true;
    await shop(tester, orders: orders);
    await add(tester, 'Krua Khun Mae', 'Pad thai with shrimp');
    await tapText(tester, 'View cart: 1 item, ฿80');
    await tapText(tester, 'Pay ฿115');
    expect(find.text(unsent), findsOneWidget);
    await tapText(tester, 'Pay ฿115');
    expect(orders.attempts, hasLength(2));
    expect(orders.attempts.last.orderId, orders.attempts.first.orderId);
    expect(find.text('Order placed'), findsOneWidget);
  });
}
