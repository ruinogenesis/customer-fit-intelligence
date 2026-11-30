# app

This is the customer ordering app that produces every signal the model needs
(Phase 6). Flutter (D4), for web, iOS and Android, as `th.co.cfi.ordering`.

So far (T601): customers sign in with Google through Firebase Auth. A new
account sees the privacy notice and is asked about offers once; the answer
goes to the API as a `consent_changed` event (source `sign_up`), sent with the
customer's own ID token, which the API accepts for events about that customer
only. Then a home screen. Restaurants come with T602.

## Set up

1. Flutter, stable: <https://docs.flutter.dev/install>. Web needs Chrome; iOS
   needs Xcode and CocoaPods; Android needs Android Studio.
2. The FlutterFire tool: `dart pub global activate flutterfire_cli`, with
   `$HOME/.pub-cache/bin` on your PATH, and the Firebase CLI signed in.
3. Google sign-in on in the Firebase project (Authentication, Sign-in method).
4. From `app/`: `flutterfire configure --project cfi-dev-th26`. It registers
   the apps and writes `lib/firebase_options.dart`, the platform files and
   `firebase.json`. They hold the Web API key, so they stay out of git
   (the repo's `.gitignore`): each machine makes its own. Android's Google
   sign-in also needs the machine's debug SHA-1 in the Firebase Android app.

## Run and test

    flutter run -d chrome --web-port 5050
    flutter analyze
    flutter test

Port 5050 is the origin dev's API answers (`CFI_APP_ORIGINS`); the app sends
to dev's API unless built with `--dart-define=CFI_API=https://...`. The
tests stand in for Firebase and the API, so they need neither. CI runs
`flutter analyze` and `flutter test` with a stand-in `firebase_options.dart`.
