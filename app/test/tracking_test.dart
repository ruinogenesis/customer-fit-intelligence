import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ordering/src/addresses.dart';
import 'package:ordering/src/checkout.dart';
import 'package:ordering/src/deliveries.dart';
import 'package:ordering/src/tracking.dart';

import 'fakes.dart';
import 'helpers.dart';

/// Signed in at home with an address saved, on a tall screen.
Future<void> home(WidgetTester tester, FakeDeliveries deliveries, {FakeOrders? orders}) async {
  tester.view.physicalSize = const Size(800, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await open(
    tester,
    FakeAccounts(signedIn: true),
    FakeEvents(),
    null,
    FakeAddresses(saved: const DeliveryAddress(address: '1 Silom Road, Bangkok 10500')),
    orders,
    deliveries,
  );
}

void main() {
  testWidgets('home shows an order on its way, and a tap follows it', (tester) async {
    final deliveries = FakeDeliveries([kruaOrder]);
    await home(tester, deliveries);
    expect(find.text('Krua Khun Mae: preparing'), findsOneWidget);
    expect(find.text(howItGoes(kruaOrder)), findsOneWidget);
    await tester.tap(find.text('Krua Khun Mae: preparing'));
    await tester.pumpAndSettle();
    expect(find.text('Your order'), findsOneWidget);
    expect(
      find.text(
        'Promised by ${clock(kruaOrder.promisedEta)}, ordered at ${clock(kruaOrder.placedAt)}',
      ),
      findsOneWidget,
    );
    for (final stage in ['Preparing', 'On the way', 'Delivered']) {
      expect(find.text(stage), findsOneWidget);
    }
  });

  testWidgets('tracking asks again every 15 seconds until it is delivered',
      (tester) async {
    final deliveries = FakeDeliveries([kruaOrder]);
    await home(tester, deliveries);
    await tester.tap(find.text('Krua Khun Mae: preparing'));
    await tester.pumpAndSettle();
    final first = deliveries.checks;
    final arrived = placedAt.add(const Duration(minutes: 32));
    deliveries.move('order-1', Stage.onTheWay, kruaOrder.eta);
    await tester.pump(followEvery);
    await tester.pumpAndSettle();
    expect(deliveries.checks, first + 1);
    deliveries.move('order-1', Stage.delivered, arrived);
    await tester.pump(followEvery);
    await tester.pumpAndSettle();
    expect(find.text('Delivered at ${clock(arrived)}, 2 min late'), findsOneWidget);
    // Delivered: no more asking.
    final last = deliveries.checks;
    await tester.pump(followEvery * 3);
    expect(deliveries.checks, last);
    // And home's card for it asks how it was instead (T605).
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.textContaining('Krua Khun Mae:'), findsNothing);
    expect(find.text('How was Krua Khun Mae?'), findsOneWidget);
  });

  testWidgets('home moves an order along while it is on its way', (tester) async {
    final deliveries = FakeDeliveries([kruaOrder]);
    await home(tester, deliveries);
    deliveries.move('order-1', Stage.onTheWay, kruaOrder.eta);
    await tester.pump(followEvery);
    await tester.pumpAndSettle();
    expect(find.text('Krua Khun Mae: on the way'), findsOneWidget);
  });

  testWidgets('a paid order can be followed from its receipt, and shows on home',
      (tester) async {
    final deliveries = FakeDeliveries();
    final orders = FakeOrders(courier: deliveries);
    await home(tester, deliveries, orders: orders);
    expect(find.textContaining('Krua Khun Mae:'), findsNothing);
    await tapText(tester, 'Krua Khun Mae');
    await tapText(tester, 'Pad thai with shrimp');
    await tapText(tester, 'Add to cart');
    await tapText(tester, 'View cart: 1 item, ฿80');
    await tapText(tester, 'Pay ฿115');
    // The courier has it as soon as it is paid for, by the order's own id.
    final paid = deliveries.orders.single;
    expect(paid.orderId, orders.placed.single.orderId);
    await tapText(tester, 'Follow your order');
    expect(find.text('Your order'), findsOneWidget);
    expect(find.text(howItGoes(paid)), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Krua Khun Mae: preparing'), findsOneWidget);
  });

  testWidgets("an order that won't load says so, and an old one is gone",
      (tester) async {
    final deliveries = FakeDeliveries([kruaOrder]);
    await home(tester, deliveries);
    deliveries.failing = true;
    await tester.tap(find.text('Krua Khun Mae: preparing'));
    await tester.pumpAndSettle();
    expect(find.text("Your order didn't load. Check your connection."), findsOneWidget);
    deliveries
      ..failing = false
      ..orders.clear();
    await tapText(tester, 'Try again');
    expect(find.text('This order is no longer here.'), findsOneWidget);
  });
}
