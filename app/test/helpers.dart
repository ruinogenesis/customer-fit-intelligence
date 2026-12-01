import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ordering/src/app.dart';

import 'fakes.dart';

Future<void> open(
  WidgetTester tester,
  FakeAccounts accounts,
  FakeEvents events, [
  FakeCatalog? catalog,
  FakeAddresses? addresses,
  FakeOrders? orders,
  FakeDeliveries? deliveries,
]) async {
  await tester.pumpWidget(
    OrderingApp(
      accounts: accounts,
      events: events,
      catalog: catalog ?? FakeCatalog(),
      addresses: addresses ?? FakeAddresses(),
      orders: orders ?? FakeOrders(),
      deliveries: deliveries ?? FakeDeliveries(),
    ),
  );
  await tester.pumpAndSettle();
}

/// Taps a text, scrolling to it first if a list hasn't built it yet: a
/// list builds only what is on screen or near it.
Future<void> tapText(WidgetTester tester, String text) async {
  final target = find.text(text);
  final lists = find.byType(Scrollable);
  if (target.evaluate().isEmpty && lists.evaluate().isNotEmpty) {
    await tester.scrollUntilVisible(target, 100, scrollable: lists.first);
  }
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}
