import 'package:firebase_core/firebase_core.dart';
import 'package:material_ui/material_ui.dart';

import 'firebase_options.dart';
import 'src/accounts.dart';
import 'src/addresses.dart';
import 'src/app.dart';
import 'src/catalog.dart';
import 'src/deliveries.dart';
import 'src/events.dart';
import 'src/orders.dart';

/// The customer ordering app (T601). lib/firebase_options.dart is made on
/// each machine by flutterfire configure and kept out of git: it holds the
/// Web API key.
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final options = DefaultFirebaseOptions.currentPlatform;
  await Firebase.initializeApp(options: options);
  final accounts = FirebaseAccounts(iosClientId: options.iosClientId);
  runApp(
    OrderingApp(
      accounts: accounts,
      events: ApiEvents(accounts),
      catalog: ApiCatalog(accounts),
      addresses: ApiAddresses(accounts),
      orders: ApiOrders(accounts),
      deliveries: ApiDeliveries(accounts),
    ),
  );
}
