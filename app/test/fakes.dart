import 'dart:async';

import 'package:ordering/src/accounts.dart';
import 'package:ordering/src/events.dart';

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
