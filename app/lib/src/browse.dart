import 'package:material_ui/material_ui.dart';

import 'accounts.dart';
import 'addresses.dart';
import 'catalog.dart';
import 'profile.dart';

/// Home (T602): restaurants by name, and a search over every dish. A dish
/// is two taps away either way: a restaurant, then the dish; or the search
/// field, then a dish it found. The profile is in the top bar (T614).
class HomeScreen extends StatefulWidget {
  const HomeScreen({
    super.key,
    required this.customer,
    required this.catalog,
    required this.addresses,
    required this.onSignOut,
  });

  final Customer customer;
  final CatalogSource catalog;
  final Addresses addresses;
  final VoidCallback onSignOut;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  late Future<List<Restaurant>> _loading = widget.catalog.load();
  String _query = '';

  void _retry() {
    // A block, not an arrow: setState's callback must not return the Future.
    setState(() {
      _loading = widget.catalog.load();
    });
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
                  child: FutureBuilder<List<Restaurant>>(
                    future: _loading,
                    builder: (context, snapshot) {
                      if (snapshot.connectionState != ConnectionState.done) {
                        return const Center(child: CircularProgressIndicator());
                      }
                      if (snapshot.hasError) return _Problem(onRetry: _retry);
                      final restaurants = snapshot.data!;
                      if (_query.trim().isEmpty) {
                        return _Restaurants(restaurants: restaurants);
                      }
                      return _Results(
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
  const _Restaurants({required this.restaurants});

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
                builder: (_) => RestaurantScreen(restaurant: restaurant),
              ),
            ),
          ),
      ],
    );
  }
}

class _Results extends StatelessWidget {
  const _Results({required this.query, required this.found});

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
            onTap: () => showDish(context, hit.restaurant, hit.dish),
          ),
      ],
    );
  }
}

/// A restaurant's menu, in its own order.
class RestaurantScreen extends StatelessWidget {
  const RestaurantScreen({super.key, required this.restaurant});

  final Restaurant restaurant;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(restaurant.name)),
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
                    onTap: () => showDish(context, restaurant, dish),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// A dish, from its restaurant. Adding it to a cart comes with T603.
Future<void> showDish(BuildContext context, Restaurant restaurant, Dish dish) {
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
              Text(
                'Ordering comes soon.',
                style: TextStyle(color: theme.colorScheme.onSurfaceVariant),
              ),
            ],
          ),
        ),
      );
    },
  );
}
