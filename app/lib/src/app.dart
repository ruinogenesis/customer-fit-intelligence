import 'package:material_ui/material_ui.dart';

import 'accounts.dart';
import 'addresses.dart';
import 'browse.dart';
import 'catalog.dart';
import 'deliveries.dart';
import 'events.dart';
import 'orders.dart';
import 'screens.dart';

/// The ordering app (T601): sign in with Google; on sign-up, the privacy
/// notice and the marketing question; then restaurants and their menus
/// (T602), the profile with the delivery address (T614), the cart and
/// checkout (T603), and following orders to the door (T604).
class OrderingApp extends StatelessWidget {
  const OrderingApp({
    super.key,
    required this.accounts,
    required this.events,
    required this.catalog,
    required this.addresses,
    required this.orders,
    required this.deliveries,
  });

  final Accounts accounts;
  final Events events;
  final CatalogSource catalog;
  final Addresses addresses;
  final Orders orders;
  final Deliveries deliveries;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Ordering',
      theme: ThemeData(colorSchemeSeed: const Color(0xFF2A7749)),
      home: Gate(
        accounts: accounts,
        events: events,
        catalog: catalog,
        addresses: addresses,
        orders: orders,
        deliveries: deliveries,
      ),
    );
  }
}

/// Shows the screen for where the customer is: signed out, just signed up,
/// or in.
class Gate extends StatefulWidget {
  const Gate({
    super.key,
    required this.accounts,
    required this.events,
    required this.catalog,
    required this.addresses,
    required this.orders,
    required this.deliveries,
  });

  final Accounts accounts;
  final Events events;
  final CatalogSource catalog;
  final Addresses addresses;
  final Orders orders;
  final Deliveries deliveries;

  @override
  State<Gate> createState() => _GateState();
}

class _GateState extends State<Gate> {
  late final Stream<Customer?> _changes = widget.accounts.changes;
  bool _signingIn = false;

  /// Only a new account is asked, once: a customer who leaves without
  /// answering counts as never asked, which means no marketing (T610).
  bool _askConsent = false;
  String? _problem;

  Future<void> _signIn() async {
    setState(() {
      _signingIn = true;
      _problem = null;
    });
    try {
      final isNew = await widget.accounts.signInWithGoogle();
      if (!mounted) return;
      setState(() {
        _signingIn = false;
        _askConsent = isNew;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _signingIn = false;
        _problem = "Google sign-in didn't finish. Try again.";
      });
    }
  }

  Future<void> _signOut() async {
    setState(() => _askConsent = false);
    await widget.accounts.signOut();
  }

  @override
  Widget build(BuildContext context) {
    return StreamBuilder<Customer?>(
      stream: _changes,
      initialData: widget.accounts.current,
      builder: (context, snapshot) {
        final customer = snapshot.data;
        if (customer == null || _signingIn) {
          return SignInScreen(
            busy: _signingIn,
            problem: _problem,
            onSignIn: _signIn,
          );
        }
        if (_askConsent) {
          return ConsentScreen(
            events: widget.events,
            onAnswered: () => setState(() => _askConsent = false),
          );
        }
        return HomeScreen(
          customer: customer,
          catalog: widget.catalog,
          addresses: widget.addresses,
          orders: widget.orders,
          deliveries: widget.deliveries,
          onSignOut: _signOut,
        );
      },
    );
  }
}
