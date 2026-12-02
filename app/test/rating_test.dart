import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ordering/src/addresses.dart';
import 'package:ordering/src/checkout.dart';
import 'package:ordering/src/deliveries.dart';
import 'package:ordering/src/tracking.dart';

import 'fakes.dart';
import 'helpers.dart';

/// Signed in at home with an address saved, on a tall screen.
Future<void> home(WidgetTester tester, FakeDeliveries deliveries) async {
  tester.view.physicalSize = const Size(800, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await open(
    tester,
    FakeAccounts(signedIn: true),
    FakeEvents(),
    null,
    FakeAddresses(saved: const DeliveryAddress(address: '1 Silom Road, Bangkok 10500')),
    null,
    deliveries,
  );
}

Future<void> star(WidgetTester tester, String label, int n) async {
  await tester.tap(find.byTooltip('$label, $n ${n == 1 ? 'star' : 'stars'}'));
  await tester.pumpAndSettle();
}

FilledButton sendButton(WidgetTester tester) =>
    tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Send rating'));

void main() {
  testWidgets('a delivered order is rated on one screen from its tracking',
      (tester) async {
    final deliveries = FakeDeliveries([kruaOrder]);
    await home(tester, deliveries);
    await tester.tap(find.text('Krua Khun Mae: preparing'));
    await tester.pumpAndSettle();
    // Not delivered yet: nothing to rate.
    expect(find.text('Rate your order'), findsNothing);
    deliveries.move('order-1', Stage.delivered, kruaDelivered.eta);
    await tester.pump(followEvery);
    await tester.pumpAndSettle();
    await tapText(tester, 'Rate your order');
    expect(find.text('Delivered at ${clock(kruaDelivered.eta)}'), findsOneWidget);
    for (final row in ['Food', 'Courier', 'Accuracy']) {
      expect(find.text(row), findsOneWidget);
    }
    // Send waits for a star.
    expect(sendButton(tester).onPressed, isNull);
    await star(tester, 'Food', 5);
    await star(tester, 'Courier', 4);
    expect(sendButton(tester).onPressed, isNotNull);
    await tapText(tester, 'Send rating');
    // Back on tracking, which says thanks; the stars reached the API.
    expect(find.text('Your order'), findsOneWidget);
    expect(find.text('Thanks for rating this order.'), findsOneWidget);
    expect(find.text('Rate your order'), findsNothing);
    expect(deliveries.ratings['order-1']!.toJson(), {'food': 5, 'courier': 4});
    // Rated: home has no card for it.
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.textContaining('Krua Khun Mae:'), findsNothing);
    expect(find.text('How was Krua Khun Mae?'), findsNothing);
  });

  testWidgets("home asks how a delivered order was, and its card opens the rating",
      (tester) async {
    final deliveries = FakeDeliveries([kruaDelivered]);
    await home(tester, deliveries);
    expect(find.text('How was Krua Khun Mae?'), findsOneWidget);
    expect(
      find.text('Delivered at ${clock(kruaDelivered.eta)}. Tap to rate it.'),
      findsOneWidget,
    );
    await tapText(tester, 'How was Krua Khun Mae?');
    expect(find.text('Rate your order'), findsOneWidget);
    await star(tester, 'Accuracy', 3);
    await tapText(tester, 'Send rating');
    expect(deliveries.ratings['order-1']!.toJson(), {'accuracy': 3});
    expect(find.text('How was Krua Khun Mae?'), findsNothing);
  });

  testWidgets('tapping the chosen star again clears its row', (tester) async {
    final deliveries = FakeDeliveries([kruaDelivered]);
    await home(tester, deliveries);
    await tapText(tester, 'How was Krua Khun Mae?');
    await star(tester, 'Food', 2);
    expect(sendButton(tester).onPressed, isNotNull);
    await star(tester, 'Food', 2);
    expect(sendButton(tester).onPressed, isNull);
    await star(tester, 'Food', 4);
    await star(tester, 'Food', 1);
    await tapText(tester, 'Send rating');
    expect(deliveries.ratings['order-1']!.toJson(), {'food': 1});
  });

  testWidgets('a rating that fails says so and can be sent again', (tester) async {
    final deliveries = FakeDeliveries([kruaDelivered]);
    await home(tester, deliveries);
    await tapText(tester, 'How was Krua Khun Mae?');
    await star(tester, 'Courier', 5);
    deliveries.failing = true;
    await tapText(tester, 'Send rating');
    expect(find.text(unrated), findsOneWidget);
    expect(find.text('Rate your order'), findsOneWidget);
    deliveries
      ..failing = false
      ..refusal = const RatingRefused(409, 'This order has been rated already.');
    await tapText(tester, 'Send rating');
    expect(find.text('This order has been rated already.'), findsOneWidget);
    deliveries.refusal = null;
    await tapText(tester, 'Send rating');
    expect(find.text('Rate your order'), findsNothing);
    expect(deliveries.ratings['order-1']!.toJson(), {'courier': 5});
  });

  testWidgets('home stops asking again once nothing is on its way', (tester) async {
    final deliveries = FakeDeliveries([kruaDelivered]);
    await home(tester, deliveries);
    final first = deliveries.lists;
    await tester.pump(followEvery * 3);
    expect(deliveries.lists, first);
  });
}
