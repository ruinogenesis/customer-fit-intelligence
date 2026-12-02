# app

This is the customer ordering app that produces every signal the model needs
(Phase 6). Flutter (D4), for web, iOS and Android, as `th.co.cfi.ordering`.

So far (T601): customers sign in with Google through Firebase Auth. A new
account sees the privacy notice and is asked about offers once; the answer
goes to the API as a `consent_changed` event (source `sign_up`), sent with the
customer's own ID token, which the API accepts for events about that customer
only. Then home (T602): the restaurants by name, each one's menu, and a
search over every dish, from `GET /api/v1/catalog`, read once per visit.
A dish is two taps away: its restaurant, then the dish; or the search
field, then a dish it found.

Ordering (T603): a dish's sheet adds it to the cart, which holds one
restaurant's dishes at a time (another restaurant's dish asks before
starting a new cart). The cart shows every fee before Pay: the food, the
restaurant's delivery fee, and the small-order fee under ฿100 of food, with
what to add to skip it; `GET /api/v1/catalog` says what that fee is, and
`POST /api/v1/orders` charges the same. It delivers to the profile's
address, so checkout asks for one first. Payment is the sandbox's: a test
card that pays and one that is declined, and no money is taken. A paid
order shows its receipt and when it should arrive. The cart's order id stays
the same until the cart changes, so paying again after no answer is charged
once.

Following an order (T604): the receipt's Follow your order opens its
tracking, and home shows a card for each order not yet delivered. Tracking
says preparing, on the way or delivered, when it arrives (or did) against
when it was promised, and asks `/api/v1/profiles/{customer_id}/deliveries`
again every 15 seconds while it is open, until the API's sandbox courier
has delivered it.

Rating (T605): a delivered order's tracking offers Rate your order, and for
24 hours home's card asks How was it? until it is rated. One screen takes
food, courier and accuracy, 1 to 5 stars each; any one is enough, and
tapping a chosen star again clears it. It goes to
`POST /api/v1/profiles/{customer_id}/deliveries/{order_id}/rating`, once
per order.

The profile (T614), from the person icon on home: the customer's one
delivery address and an optional note for the courier, saved, changed and
deleted through `/api/v1/profiles/{customer_id}/address`. The form says in
one line what the address is for, with the full privacy notice a tap away;
the notice now covers the address and how long it is kept.

## Set up

1. Flutter, stable: <https://docs.flutter.dev/install>. Web needs Chrome; iOS
   needs Xcode and CocoaPods; Android needs Android Studio.
2. The FlutterFire tool: `dart pub global activate flutterfire_cli`, with
   `$HOME/.pub-cache/bin` on your PATH, and the Firebase CLI signed in.
3. Google sign-in on in the Firebase project (Authentication, Sign-in method).
4. From `app/`: `flutterfire configure --project cfi-dev-th26`. It registers
   the apps and writes `lib/firebase_options.dart`, the platform files and
   `firebase.json`. They hold the Web API key, so they stay out of git
   (the repo's `.gitignore`): each machine makes its own.
5. iOS: FlutterFire's iOS step needs Ruby's `xcodeproj`. With Homebrew's
   Ruby, which CocoaPods brings, and no `sudo`:
   `export PATH="/opt/homebrew/opt/ruby/bin:$PATH" && gem install xcodeproj`,
   then `flutterfire configure` in that terminal. `ios/Runner/Info.plist`
   carries dev's reversed iOS client id as a URL scheme, so Google sign-in
   can return to the app; for another Firebase project, put that project's
   `REVERSED_CLIENT_ID` (from its `GoogleService-Info.plist`) there instead.
6. Android: Android Studio with its SDK Command-line Tools, and an emulator
   whose system image has Google Play (Google sign-in needs Play services).
   Google sign-in also needs each machine's debug key in the Firebase
   Android app. The first `flutter run` on Android makes the key; then get
   its fingerprints with
   `"/Applications/Android Studio.app/Contents/jbr/Contents/Home/bin/keytool" -list -v -keystore ~/.android/debug.keystore -alias androiddebugkey -storepass android -keypass android | grep SHA`
   and add both: `firebase apps:android:sha:create APP_ID FINGERPRINT
   --project cfi-dev-th26` (APP_ID from `firebase apps:list --project
   cfi-dev-th26`). Fingerprints aren't secret.

## Run and test

    flutter run -d chrome --web-port 5050
    xcrun simctl boot "iPhone 18 Pro" && open -a DeviceHub   # then:
    flutter run -d "iPhone 18 Pro"
    flutter run -d emulator-5554                              # Android
    flutter analyze
    flutter test

Port 5050 is the origin dev's API answers (`CFI_APP_ORIGINS`); the app sends
to dev's API unless built with `--dart-define=CFI_API=https://...`. The
tests stand in for Firebase and the API, so they need neither. CI runs
`flutter analyze` and `flutter test` with a stand-in `firebase_options.dart`.
