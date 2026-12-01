import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'accounts.dart';
import 'addresses.dart';
import 'cart.dart';
import 'catalog.dart';
import 'deliveries.dart';
import 'orders.dart';
import 'profile.dart';
import 'tracking.dart';

/// What ordering needs on every screen after sign-in (T603): who is
/// ordering, the cart, and where the catalog, the address, orders and their
/// tracking (T604) come from. Home makes one, and passes it on.
class Shop {
  Shop({
    required this.customer,
    required this.catalog,
    required this.addresses,
    required this.orders,
    required this.deliveries,
    Cart? cart,
  }) : cart = cart ?? Cart();

  final Customer customer;
  final CatalogSource catalog;
  final Addresses addresses;
  final Orders orders;
  final Deliveries deliveries;
  final Cart cart;

  /// Goes up when an order is paid for or arrives, so home's cards for
  /// orders on their way catch up (T604).
  final ordersChanged = ValueNotifier<int>(0);

  /// The small-order fee from the catalog last loaded. Nothing can be in
  /// the cart before the catalog has loaded.
  late SmallOrder smallOrder;
}

/// Adds one of dish to the cart, asking first when the cart holds another
/// restaurant's dishes; answers whether it was added.
Future<bool> addToCart(
  BuildContext context,
  Cart cart,
  Restaurant restaurant,
  Dish dish,
) async {
  final other = cart.restaurant;
  if (other != null && !cart.takes(restaurant)) {
    final fresh = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Start a new cart?'),
        content: Text(
          'Your cart has dishes from ${other.name}. Adding this one empties it first.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Start a new cart'),
          ),
        ],
      ),
    );
    if (fresh != true) return false;
  }
  cart.add(restaurant, dish);
  return true;
}

/// At the bottom of home and of each menu while the cart holds something:
/// how much, and the way to the cart.
class CartBar extends StatelessWidget {
  const CartBar({super.key, required this.shop});

  final Shop shop;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: shop.cart,
      builder: (context, _) {
        final cart = shop.cart;
        if (cart.isEmpty) return const SizedBox.shrink();
        final items = cart.count == 1 ? '1 item' : '${cart.count} items';
        final food = cart.bill(shop.smallOrder).food;
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
            child: FilledButton(
              onPressed: () => Navigator.of(context).push(
                MaterialPageRoute<void>(builder: (_) => CartScreen(shop: shop)),
              ),
              child: Text('View cart: $items, ${baht(food)}'),
            ),
          ),
        );
      },
    );
  }
}

/// The cart and checkout (T603): every fee before Pay, where it goes, and
/// the sandbox's test card.
class CartScreen extends StatefulWidget {
  const CartScreen({super.key, required this.shop});

  final Shop shop;

  @override
  State<CartScreen> createState() => _CartScreenState();
}

class _CartScreenState extends State<CartScreen> {
  DeliveryAddress? _deliverTo;
  bool _addressLoaded = false;
  bool _addressFailed = false;
  String _card = sandboxCard;
  bool _paying = false;
  String? _problem;

  Shop get _shop => widget.shop;
  Cart get _cart => widget.shop.cart;

  @override
  void initState() {
    super.initState();
    unawaited(_loadAddress());
  }

  Future<void> _loadAddress() async {
    try {
      final saved = await _shop.addresses.load();
      if (!mounted) return;
      setState(() {
        _deliverTo = saved;
        _addressLoaded = true;
        _addressFailed = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _addressFailed = true;
      });
    }
  }

  void _retryAddress() {
    setState(() {
      _addressFailed = false;
      _addressLoaded = false;
    });
    unawaited(_loadAddress());
  }

  Future<void> _changeAddress() async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => ProfileScreen(customer: _shop.customer, addresses: _shop.addresses),
      ),
    );
    if (!mounted) return;
    _retryAddress();
  }

  Future<void> _pay(Restaurant restaurant, Bill bill) async {
    setState(() {
      _paying = true;
      _problem = null;
    });
    try {
      final receipt = await _shop.orders.place(
        Order(
          orderId: _cart.orderId,
          customerId: _shop.customer.id,
          restaurantId: restaurant.id,
          lines: [for (final line in _cart.lines) (line.dish.id, line.quantity)],
          card: _card,
          total: bill.total,
        ),
      );
      if (!mounted) return;
      _cart.clear();
      _shop.ordersChanged.value += 1;
      unawaited(
        Navigator.of(context).pushReplacement(
          MaterialPageRoute<void>(
            builder: (_) => ReceiptScreen(shop: _shop, receipt: receipt),
          ),
        ),
      );
    } on OrderRefused catch (refused) {
      // Nothing was charged. A 409 means the menu, a fee or the address
      // changed: show the cart as it is now, and the API's reason.
      if (refused.status == 409) await _catchUp();
      if (!mounted) return;
      setState(() {
        _paying = false;
        _problem = refused.message;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _paying = false;
        _problem = unsent;
      });
    }
  }

  Future<void> _catchUp() async {
    try {
      final catalog = await _shop.catalog.load();
      _shop.smallOrder = catalog.smallOrder;
      _cart.refresh(catalog.restaurants);
    } catch (_) {
      // The cart stays as it was; the API's reason still shows.
    }
    if (mounted) _retryAddress();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Your cart')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListenableBuilder(
              listenable: _cart,
              builder: (context, _) => _contents(context),
            ),
          ),
        ),
      ),
    );
  }

  Widget _contents(BuildContext context) {
    final theme = Theme.of(context);
    final muted = TextStyle(color: theme.colorScheme.onSurfaceVariant);
    final restaurant = _cart.restaurant;
    final problem = [
      if (_problem != null) ...[
        const SizedBox(height: 16),
        Text(_problem!, style: TextStyle(color: theme.colorScheme.error)),
      ],
    ];
    if (restaurant == null) {
      return ListView(
        padding: const EdgeInsets.all(24),
        children: [const Text('Your cart is empty.'), ...problem],
      );
    }
    final bill = _cart.bill(_shop.smallOrder);
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        Text(restaurant.name, style: theme.textTheme.titleLarge),
        const SizedBox(height: 8),
        for (final line in _cart.lines)
          _LineRow(
            line: line,
            enabled: !_paying,
            onLess: () => _cart.remove(line.dish),
            onMore: () => _cart.add(restaurant, line.dish),
          ),
        const Divider(height: 32),
        ..._bill(
          theme,
          food: bill.food,
          deliveryFee: bill.deliveryFee,
          smallOrderFee: bill.smallOrderFee,
          total: bill.total,
        ),
        if (bill.toSkipSmallOrderFee > 0)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              'Add ${baht(bill.toSkipSmallOrderFee)} more to skip the small-order fee.',
              style: muted,
            ),
          ),
        const SizedBox(height: 24),
        Text('Deliver to', style: theme.textTheme.titleMedium),
        const SizedBox(height: 8),
        ..._deliverySection(),
        const SizedBox(height: 24),
        Text('Pay with', style: theme.textTheme.titleMedium),
        const SizedBox(height: 4),
        Text('A sandbox test card: no money is taken.', style: muted),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            ChoiceChip(
              label: const Text('Test card that pays'),
              selected: _card == sandboxCard,
              onSelected: _paying ? null : (_) => setState(() { _card = sandboxCard; }),
            ),
            ChoiceChip(
              label: const Text('Test card that is declined'),
              selected: _card == declinedCard,
              onSelected: _paying ? null : (_) => setState(() { _card = declinedCard; }),
            ),
          ],
        ),
        const SizedBox(height: 24),
        FilledButton(
          onPressed: _paying || _deliverTo == null ? null : () => _pay(restaurant, bill),
          child: Text('Pay ${baht(bill.total)}'),
        ),
        ...problem,
      ],
    );
  }

  List<Widget> _deliverySection() {
    if (_addressFailed) {
      return [
        const Text("Your address didn't load. Check your connection."),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton(onPressed: _retryAddress, child: const Text('Try again')),
        ),
      ];
    }
    if (!_addressLoaded) {
      return const [Center(child: CircularProgressIndicator())];
    }
    final deliverTo = _deliverTo;
    if (deliverTo == null) {
      return [
        const Text('Add a delivery address before you pay.'),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: FilledButton.tonal(
            onPressed: _paying ? null : _changeAddress,
            child: const Text('Add an address'),
          ),
        ),
      ];
    }
    return [
      Text(deliverTo.address),
      if (deliverTo.courierNote.isNotEmpty) Text('Note: ${deliverTo.courierNote}'),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton(
          onPressed: _paying ? null : _changeAddress,
          child: const Text('Change address'),
        ),
      ),
    ];
  }
}

class _LineRow extends StatelessWidget {
  const _LineRow({
    required this.line,
    required this.enabled,
    required this.onLess,
    required this.onMore,
  });

  final CartLine line;
  final bool enabled;
  final VoidCallback onLess;
  final VoidCallback onMore;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(line.dish.name),
              Text(
                '${baht(line.dish.price)} each',
                style: TextStyle(color: theme.colorScheme.onSurfaceVariant),
              ),
            ],
          ),
        ),
        IconButton(
          tooltip: 'One less',
          icon: const Icon(Icons.remove_circle_outline),
          onPressed: enabled ? onLess : null,
        ),
        Text('${line.quantity}'),
        IconButton(
          tooltip: 'One more',
          icon: const Icon(Icons.add_circle_outline),
          onPressed: enabled && line.quantity < mostOfADish ? onMore : null,
        ),
      ],
    );
  }
}

/// The bill's rows: the food, the delivery fee, the small-order fee when
/// there is one, and the total.
List<Widget> _bill(
  ThemeData theme, {
  required int food,
  required int deliveryFee,
  required int smallOrderFee,
  required int total,
}) {
  Widget row(String label, String amount, {bool strong = false}) {
    final style = strong ? theme.textTheme.titleMedium : null;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        children: [
          Expanded(child: Text(label, style: style)),
          Text(amount, style: style),
        ],
      ),
    );
  }

  return [
    row('Food', baht(food)),
    row('Delivery fee', deliveryFee == 0 ? 'Free' : baht(deliveryFee)),
    if (smallOrderFee > 0) row('Small-order fee', baht(smallOrderFee)),
    row('Total', baht(total), strong: true),
  ];
}

/// A time on the phone's own clock, as 24-hour HH:MM.
String clock(DateTime time) {
  final local = time.toLocal();
  String two(int value) => value.toString().padLeft(2, '0');
  return '${two(local.hour)}:${two(local.minute)}';
}

/// After paying (T603): what was bought, what it cost, and when it should
/// arrive; and the way to follow it (T604).
class ReceiptScreen extends StatelessWidget {
  const ReceiptScreen({super.key, required this.shop, required this.receipt});

  final Shop shop;
  final Receipt receipt;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Order placed')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: [
                Text(
                  '${receipt.restaurantName} has your order.',
                  style: theme.textTheme.titleLarge,
                ),
                const SizedBox(height: 8),
                Text('It should arrive around ${clock(receipt.promisedEta)}.'),
                const SizedBox(height: 24),
                for (final line in receipt.lines)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 2),
                    child: Row(
                      children: [
                        Expanded(child: Text('${line.quantity} × ${line.name}')),
                        Text(baht(line.price * line.quantity)),
                      ],
                    ),
                  ),
                const Divider(height: 32),
                ..._bill(
                  theme,
                  food: receipt.food,
                  deliveryFee: receipt.deliveryFee,
                  smallOrderFee: receipt.smallOrderFee,
                  total: receipt.total,
                ),
                const SizedBox(height: 16),
                Text(
                  'Paid with a sandbox test card: no money was taken.',
                  style: TextStyle(color: theme.colorScheme.onSurfaceVariant),
                ),
                const SizedBox(height: 24),
                Wrap(
                  spacing: 12,
                  runSpacing: 12,
                  children: [
                    FilledButton(
                      onPressed: () => Navigator.of(context).pushReplacement(
                        MaterialPageRoute<void>(
                          builder: (_) =>
                              TrackingScreen(shop: shop, orderId: receipt.orderId),
                        ),
                      ),
                      child: const Text('Follow your order'),
                    ),
                    TextButton(
                      onPressed: () =>
                          Navigator.of(context).popUntil((route) => route.isFirst),
                      child: const Text('Back to restaurants'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
