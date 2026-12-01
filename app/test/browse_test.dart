import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'fakes.dart';
import 'helpers.dart';

void main() {
  testWidgets('home lists the restaurants by name, with what they cook',
      (tester) async {
    await open(tester, FakeAccounts(signedIn: true), FakeEvents());
    expect(find.text('Hello, Ann'), findsOneWidget);
    expect(find.text('Krua Khun Mae'), findsOneWidget);
    expect(find.text('Thai street food, ฿15 delivery, about 30 min'), findsOneWidget);
    expect(find.text('Som Tam Nua'), findsOneWidget);
    expect(find.text('Isan, free delivery, about 25 min'), findsOneWidget);
  });

  testWidgets('a dish is two taps away: its restaurant, then the dish',
      (tester) async {
    await open(tester, FakeAccounts(signedIn: true), FakeEvents());
    await tapText(tester, 'Krua Khun Mae'); // tap 1
    expect(find.text('Pad thai with shrimp'), findsOneWidget);
    expect(find.text('฿80'), findsOneWidget);
    expect(find.text('Green curry with chicken'), findsOneWidget);
    await tapText(tester, 'Pad thai with shrimp'); // tap 2
    expect(find.byType(BottomSheet), findsOneWidget);
    expect(find.text('Krua Khun Mae, ฿80'), findsOneWidget);
    expect(find.text('Ordering comes soon.'), findsOneWidget);
  });

  testWidgets('a dish sheet spans a phone screen', (tester) async {
    tester.view.physicalSize = const Size(1170, 2532); // 390 by 844
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await open(tester, FakeAccounts(signedIn: true), FakeEvents());
    await tapText(tester, 'Krua Khun Mae');
    await tapText(tester, 'Pad thai with shrimp');
    expect(tester.getSize(find.byType(BottomSheet)).width, 390);
  });

  testWidgets('or two taps by search: the field, then a dish it found',
      (tester) async {
    await open(tester, FakeAccounts(signedIn: true), FakeEvents());
    await tester.tap(find.byType(TextField)); // tap 1
    await tester.enterText(find.byType(TextField), 'PAD thai');
    await tester.pumpAndSettle();
    expect(find.text('Pad thai with shrimp'), findsOneWidget);
    expect(find.text('Krua Khun Mae, ฿80'), findsOneWidget);
    expect(find.text('Som Tam Nua'), findsNothing);
    await tapText(tester, 'Pad thai with shrimp'); // tap 2
    expect(find.byType(BottomSheet), findsOneWidget);
    expect(find.text('Rice noodles with egg, tofu and peanuts'), findsOneWidget);
  });

  testWidgets('search says when nothing matches, and clearing it lists again',
      (tester) async {
    await open(tester, FakeAccounts(signedIn: true), FakeEvents());
    await tester.enterText(find.byType(TextField), 'sushi');
    await tester.pumpAndSettle();
    expect(find.text('Nothing matches “sushi”.'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '  ');
    await tester.pumpAndSettle();
    expect(find.text('Krua Khun Mae'), findsOneWidget);
  });

  testWidgets('a catalog that did not load can be tried again', (tester) async {
    final catalog = FakeCatalog(failures: 1);
    await open(tester, FakeAccounts(signedIn: true), FakeEvents(), catalog);
    expect(
      find.text("The restaurants didn't load. Check your connection."),
      findsOneWidget,
    );
    await tapText(tester, 'Try again');
    expect(find.text('Krua Khun Mae'), findsOneWidget);
    expect(catalog.loads, 2);
  });

  testWidgets('no open restaurants says so', (tester) async {
    final catalog = FakeCatalog(restaurants: const []);
    await open(tester, FakeAccounts(signedIn: true), FakeEvents(), catalog);
    expect(find.text('No restaurants are open right now.'), findsOneWidget);
  });
}
