import 'package:material_ui/material_ui.dart';

import 'accounts.dart';
import 'addresses.dart';
import 'catalog.dart';
import 'checkout.dart';
import 'deliveries.dart';
import 'orders.dart';
import 'profile.dart';
import 'tracking.dart';

/// Home (T602): restaurants by name, and a search over every dish. A dish
/// is two taps away either way: a restaurant, then the dish; or the search
/// field, then a dish it found. The profile is in the top bar (T614), the
/// cart at the bottom once it holds something (T603), and orders on their
/// way at the top (T604).
class HomeScreen extends StatefulWidget {
  const HomeScreen({
    super.key,
    required this.customer,
    required this.catalog,
    required this.addresses,
    required this.orders,
    required this.deliveries,
    required this.onSignOut,
  });

  final Customer customer;
  final CatalogSource catalog;
  final Addresses addresses;
  final Orders orders;
  final Deliveries deliveries;
  final VoidCallback onSignOut;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  late final Shop _shop = Shop(
    customer: widget.customer,
    catalog: widget.catalog,
    addresses: widget.addresses,
    orders: widget.orders,
    deliveries: widget.deliveries,
  );
  late Future<Catalog> _loading = _load();
  String _query = '';

  Future<Catalog> _load() async {
    final catalog = await widget.catalog.load();
    _shop.smallOrder = catalog.smallOrder;
    return catalog;
  }

  void _retry() {
    // A block, not an arrow: setState's callback must not return the Future.
    setState(() {
      _loading = _load();
    });
  }

  @override
  void dispose() {
    _shop.cart.dispose();
    _shop.ordersChanged.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final customer = widget.customer;
    final name = customer.name ?? customer.email ?? 'there';
    return Scaffold(
      appBar: AppBar(
        title: const Text('Order'),
        actions: [
          IconButton(
            tooltip: 'Profile',
            icon: const Icon(Icons.account_circle_outlined),
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => ProfileScreen(
                  customer: widget.customer,
                  addresses: widget.addresses,
                ),
              ),
            ),
          ),
          TextButton(onPressed: widget.onSignOut, child: const Text('Sign out')),
        ],
      ),
      bottomNavigationBar: CartBar(shop: _shop),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 640),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text('Hello, $name', style: theme.textTheme.headlineSmall),
                      const SizedBox(height: 12),
                      OnTheirWay(shop: _shop),
                      TextField(
                        onChanged: (text) => setState(() => _query = text),
                        textInputAction: TextInputAction.search,
                        decoration: const InputDecoration(
                          prefixIcon: Icon(Icons.search),
                          hintText: 'Search dishes or restaurants',
                          border: OutlineInputBorder(),
                        ),
                      ),
                    ],
                  ),
                ),
                Expanded(
                  child: FutureBuilder<Catalog>(
                    future: _loading,
                    builder: (context, snapshot) {
                      if (snapshot.connectionState != ConnectionState.done) {
                        return const Center(child: CircularProgressIndicator());
                      }
                      if (snapshot.hasError) return _Problem(onRetry: _retry);
                      final restaurants = snapshot.data!.restaurants;
                      if (_query.trim().isEmpty) {
                        return _Restaurants(shop: _shop, restaurants: restaurants);
                      }
                      return _Results(
                        shop: _shop,
                        query: _query.trim(),
                        found: search(restaurants, _query),
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Problem extends StatelessWidget {
  const _Problem({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text(
              "The restaurants didn't load. Check your connection.",
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 12),
            FilledButton.tonal(onPressed: onRetry, child: const Text('Try again')),
          ],
        ),
      ),
    );
  }
}

class _Restaurants extends StatelessWidget {
  const _Restaurants({required this.shop, required this.restaurants});

  final Shop shop;
  final List<Restaurant> restaurants;

  @override
  Widget build(BuildContext context) {
    if (restaurants.isEmpty) {
      return const Center(child: Text('No restaurants are open right now.'));
    }
    return ListView(
      children: [
        for (final restaurant in restaurants)
          ListTile(
            title: Text(restaurant.name),
            subtitle: Text(restaurant.summary),
            onTap: () => Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => RestaurantScreen(shop: shop, restaurant: restaurant),
              ),
            ),
          ),
      ],
    );
  }
}

class _Results extends StatelessWidget {
  const _Results({required this.shop, required this.query, required this.found});

  final Shop shop;
  final String query;
  final List<Found> found;

  @override
  Widget build(BuildContext context) {
    if (found.isEmpty) {
      return Center(child: Text('Nothing matches “$query”.'));
    }
    return ListView(
      children: [
        for (final hit in found)
          ListTile(
            title: Text(hit.dish.name),
            subtitle: Text('${hit.restaurant.name}, ${baht(hit.dish.price)}'),
            onTap: () => showDish(context, shop, hit.restaurant, hit.dish),
          ),
      ],
    );
  }
}

/// A restaurant's menu, in its own order, with the cart at the bottom.
class RestaurantScreen extends StatelessWidget {
  const RestaurantScreen({super.key, required this.shop, required this.restaurant});

  final Shop shop;
  final Restaurant restaurant;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(restaurant.name)),
      bottomNavigationBar: CartBar(shop: shop),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 640),
            child: ListView(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
                  child: Text(restaurant.summary),
                ),
                for (final dish in restaurant.dishes)
                  ListTile(
                    title: Text(dish.name),
                    subtitle: Text(dish.description),
                    trailing: Text(baht(dish.price)),
                    onTap: () => showDish(context, shop, restaurant, dish),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// A dish, from its restaurant, and the way to add it to the cart (T603).
Future<void> showDish(
  BuildContext context,
  Shop shop,
  Restaurant restaurant,
  Dish dish,
) {
  return showModalBottomSheet<void>(
    context: context,
    showDragHandle: true,
    builder: (context) {
      final theme = Theme.of(context);
      return SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            // Stretch, so the sheet spans the screen: it is only as wide as
            // what it holds.
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(dish.name, style: theme.textTheme.titleLarge),
              const SizedBox(height: 4),
              Text('${restaurant.name}, ${baht(dish.price)}'),
              const SizedBox(height: 12),
              Text(dish.description),
              const SizedBox(height: 24),
              FilledButton(
                onPressed: () async {
                  final added = await addToCart(context, shop.cart, restaurant, dish);
                  if (added && context.mounted) Navigator.of(context).pop();
                },
                child: const Text('Add to cart'),
              ),
            ],
          ),
        ),
      );
    },
  );
}
