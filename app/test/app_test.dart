import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ordering/src/app.dart';

import 'fakes.dart';

Future<void> open(WidgetTester tester, FakeAccounts accounts, FakeEvents events) async {
  await tester.pumpWidget(OrderingApp(accounts: accounts, events: events));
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

void main() {
  testWidgets('a new customer reads the notice and answers once, then sees home',
      (tester) async {
    final events = FakeEvents();
    await open(tester, FakeAccounts(), events);
    expect(find.text('Continue with Google'), findsOneWidget);
    await tapText(tester, 'Continue with Google');
    expect(find.text('How we use your information'), findsOneWidget);
    expect(find.text('Who sees it'), findsOneWidget);
    expect(events.answers, isEmpty);
    await tapText(tester, 'Yes, send me offers');
    expect(events.answers, [(true, 'sign_up')]);
    expect(find.text('Hello, Ann'), findsOneWidget);
  });

  testWidgets('no is as easy as yes, and is sent too', (tester) async {
    final events = FakeEvents();
    await open(tester, FakeAccounts(), events);
    await tapText(tester, 'Continue with Google');
    await tapText(tester, 'No, thanks');
    expect(events.answers, [(false, 'sign_up')]);
    expect(find.text('Hello, Ann'), findsOneWidget);
  });

  testWidgets('a returning customer is not asked again', (tester) async {
    final events = FakeEvents();
    await open(tester, FakeAccounts(isNew: false), events);
    await tapText(tester, 'Continue with Google');
    expect(find.text('How we use your information'), findsNothing);
    expect(find.text('Hello, Ann'), findsOneWidget);
    expect(events.answers, isEmpty);
  });

  testWidgets('an answer that is not saved can be given again', (tester) async {
    final events = FakeEvents()..failures = 1;
    await open(tester, FakeAccounts(), events);
    await tapText(tester, 'Continue with Google');
    await tapText(tester, 'Yes, send me offers');
    const problem = "Your answer wasn't saved. Check your connection and choose again.";
    // It appears under the buttons, which may be at the screen's edge.
    expect(find.text(problem, skipOffstage: false), findsOneWidget);
    expect(find.text('Hello, Ann'), findsNothing);
    await tapText(tester, 'No, thanks');
    expect(events.answers, [(false, 'sign_up')]);
    expect(find.text('Hello, Ann'), findsOneWidget);
  });

  testWidgets('a sign-in that fails says so and can be tried again', (tester) async {
    final accounts = FakeAccounts()..failSignIn = Exception('popup closed');
    await open(tester, accounts, FakeEvents());
    await tapText(tester, 'Continue with Google');
    expect(find.text("Google sign-in didn't finish. Try again."), findsOneWidget);
    accounts.failSignIn = null;
    await tapText(tester, 'Continue with Google');
    expect(find.text("Google sign-in didn't finish. Try again."), findsNothing);
    expect(find.text('How we use your information'), findsOneWidget);
  });

  testWidgets('someone already signed in goes straight home, and can sign out',
      (tester) async {
    await open(tester, FakeAccounts(signedIn: true), FakeEvents());
    expect(find.text('Hello, Ann'), findsOneWidget);
    await tapText(tester, 'Sign out');
    expect(find.text('Continue with Google'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
  });
}
