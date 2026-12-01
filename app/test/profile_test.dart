import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ordering/src/addresses.dart';
import 'package:ordering/src/profile.dart';
import 'package:ordering/src/screens.dart';

import 'fakes.dart';
import 'helpers.dart';

const silom = DeliveryAddress(
  address: '1 Silom Road, Bangkok 10500',
  courierNote: 'Gate 2',
);

Finder field(String label) => find.widgetWithText(TextField, label);

/// Signed in, at home, then the profile: one tap.
Future<void> openProfile(WidgetTester tester, FakeAddresses addresses) async {
  await open(tester, FakeAccounts(signedIn: true), FakeEvents(), null, addresses);
  await tester.tap(find.byTooltip('Profile'));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the profile is a tap from home, and saves an address and a note',
      (tester) async {
    final addresses = FakeAddresses();
    await openProfile(tester, addresses);
    expect(find.text('Ann'), findsOneWidget);
    expect(find.text('ann@example.com'), findsOneWidget);
    expect(find.text(addressNotice), findsOneWidget);
    expect(find.text('Delete address'), findsNothing);
    // Save waits for an address.
    final save = find.widgetWithText(FilledButton, 'Save address');
    expect(tester.widget<FilledButton>(save).onPressed, isNull);
    await tester.enterText(field('Address'), '  99/1 Soi Sukhumvit 31, Bangkok 10110 ');
    await tester.enterText(
      field('Note for the courier (optional)'),
      'Leave it at the guard house',
    );
    await tester.pump();
    await tapText(tester, 'Save address');
    expect(addresses.saved!.address, '99/1 Soi Sukhumvit 31, Bangkok 10110');
    expect(addresses.saved!.courierNote, 'Leave it at the guard house');
    expect(find.text('Address saved.'), findsOneWidget);
    expect(find.text('Delete address'), findsOneWidget);
  });

  testWidgets('a saved address shows, and can be deleted', (tester) async {
    final addresses = FakeAddresses(saved: silom);
    await openProfile(tester, addresses);
    expect(find.text('1 Silom Road, Bangkok 10500'), findsOneWidget);
    expect(find.text('Gate 2'), findsOneWidget);
    await tapText(tester, 'Delete address');
    expect(addresses.saved, isNull);
    expect(find.text('Address deleted.'), findsOneWidget);
    expect(find.text('1 Silom Road, Bangkok 10500'), findsNothing);
    expect(find.text('Delete address'), findsNothing);
  });

  testWidgets("an address that doesn't load can be tried again", (tester) async {
    await openProfile(tester, FakeAddresses(saved: silom, failures: 1));
    expect(
      find.text("Your address didn't load. Check your connection."),
      findsOneWidget,
    );
    await tapText(tester, 'Try again');
    expect(find.text('1 Silom Road, Bangkok 10500'), findsOneWidget);
  });

  testWidgets("an address that isn't saved says so, and can be saved again",
      (tester) async {
    final addresses = FakeAddresses();
    await openProfile(tester, addresses);
    await tester.enterText(field('Address'), '1 Silom Road, Bangkok 10500');
    await tester.pump();
    addresses.failures = 1;
    await tapText(tester, 'Save address');
    const problem = "Your address wasn't saved. Check your connection and try again.";
    expect(find.text(problem, skipOffstage: false), findsOneWidget);
    expect(addresses.saved, isNull);
    await tapText(tester, 'Save address');
    expect(addresses.saved!.address, '1 Silom Road, Bangkok 10500');
  });

  testWidgets('the full privacy notice is a tap away', (tester) async {
    await openProfile(tester, FakeAddresses());
    await tapText(tester, 'Read the privacy notice');
    expect(find.text('How we use your information'), findsOneWidget);
    expect(find.text('How long we keep it', skipOffstage: false), findsOneWidget);
  });

  test('the privacy notice says what happens to the address', () {
    final notice = [for (final (_, text) in privacyNotice) text].join(' ');
    expect(notice, contains('delivery address'));
    expect(notice, contains('courier on each order'));
    expect(notice, contains('30 days'));
  });
}
