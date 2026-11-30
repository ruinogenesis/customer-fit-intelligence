import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:google_sign_in/google_sign_in.dart';

/// A signed-in customer. Their Firebase user id is the customer_id of every
/// event they send (T601).
class Customer {
  const Customer({required this.id, this.name, this.email});

  final String id;
  final String? name;
  final String? email;
}

/// What the screens need from sign-in, so tests can stand in for Firebase.
abstract class Accounts {
  /// The signed-in customer, then each change: null when signed out.
  Stream<Customer?> get changes;

  /// The customer signed in now, or null.
  Customer? get current;

  /// Signs in with Google; true when the account was created just now.
  Future<bool> signInWithGoogle();

  /// A Firebase ID token for the API, which proves who is signed in.
  Future<String> idToken();

  Future<void> signOut();
}

/// Google sign-in through Firebase Auth. On the web, Firebase opens Google's
/// popup itself; on iOS and Android, the google_sign_in plugin signs in and
/// hands Firebase the Google ID token.
class FirebaseAccounts implements Accounts {
  FirebaseAccounts({FirebaseAuth? auth, this._iosClientId})
      : _auth = auth ?? FirebaseAuth.instance;

  final FirebaseAuth _auth;

  /// iOS's OAuth client, from firebase_options.dart; null elsewhere.
  final String? _iosClientId;

  /// google_sign_in must be initialized exactly once, before signing in.
  Future<void>? _google;

  @override
  Stream<Customer?> get changes => _auth.authStateChanges().map(_customer);

  @override
  Customer? get current => _customer(_auth.currentUser);

  static Customer? _customer(User? user) => user == null
      ? null
      : Customer(id: user.uid, name: user.displayName, email: user.email);

  @override
  Future<bool> signInWithGoogle() async {
    final UserCredential signedIn;
    if (kIsWeb) {
      signedIn = await _auth.signInWithPopup(GoogleAuthProvider());
    } else {
      _google ??= GoogleSignIn.instance.initialize(clientId: _iosClientId);
      await _google;
      final account = await GoogleSignIn.instance.authenticate();
      final credential = GoogleAuthProvider.credential(
        idToken: account.authentication.idToken,
      );
      signedIn = await _auth.signInWithCredential(credential);
    }
    return signedIn.additionalUserInfo?.isNewUser ?? false;
  }

  @override
  Future<String> idToken() async {
    final user = _auth.currentUser;
    if (user == null) throw StateError('Nobody is signed in.');
    final token = await user.getIdToken();
    if (token == null) throw StateError('Firebase gave no ID token.');
    return token;
  }

  @override
  Future<void> signOut() async {
    if (_google != null) await GoogleSignIn.instance.signOut();
    await _auth.signOut();
  }
}
