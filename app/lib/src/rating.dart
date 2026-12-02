import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'checkout.dart' show Shop, clock;
import 'deliveries.dart';

/// Opens the rating screen for a delivered order; answers whether it was
/// rated. Home's cards catch up when it was.
Future<bool> rateOrder(BuildContext context, Shop shop, Tracking order) async {
  final rated = await Navigator.of(context).push<bool>(
    MaterialPageRoute<bool>(builder: (_) => RatingScreen(shop: shop, order: order)),
  );
  if (rated != true) return false;
  shop.ordersChanged.value += 1;
  return true;
}

/// One screen to rate a delivered order (T605): food, courier and
/// accuracy, 1 to 5 stars each. Any one is enough; tapping a chosen star
/// again clears that row. Sent once, it closes.
class RatingScreen extends StatefulWidget {
  const RatingScreen({super.key, required this.shop, required this.order});

  final Shop shop;
  final Tracking order;

  @override
  State<RatingScreen> createState() => _RatingScreenState();
}

class _RatingScreenState extends State<RatingScreen> {
  int? _food;
  int? _courier;
  int? _accuracy;
  bool _sending = false;
  String? _problem;

  Rating get _rating => Rating(food: _food, courier: _courier, accuracy: _accuracy);

  Future<void> _send() async {
    setState(() {
      _sending = true;
      _problem = null;
    });
    try {
      await widget.shop.deliveries.rate(widget.order.orderId, _rating);
      if (!mounted) return;
      Navigator.of(context).pop(true);
    } on RatingRefused catch (refused) {
      if (!mounted) return;
      setState(() {
        _sending = false;
        _problem = refused.message;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _sending = false;
        _problem = unrated;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = TextStyle(color: theme.colorScheme.onSurfaceVariant);
    final order = widget.order;
    return Scaffold(
      appBar: AppBar(title: const Text('Rate your order')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: [
                Text(order.restaurantName, style: theme.textTheme.titleLarge),
                const SizedBox(height: 4),
                Text('Delivered at ${clock(order.eta)}', style: muted),
                const SizedBox(height: 24),
                _Stars(
                  label: 'Food',
                  stars: _food,
                  onChanged: (stars) => setState(() {
                    _food = stars;
                  }),
                ),
                _Stars(
                  label: 'Courier',
                  stars: _courier,
                  onChanged: (stars) => setState(() {
                    _courier = stars;
                  }),
                ),
                _Stars(
                  label: 'Accuracy',
                  hint: 'What came is what you ordered',
                  stars: _accuracy,
                  onChanged: (stars) => setState(() {
                    _accuracy = stars;
                  }),
                ),
                const SizedBox(height: 8),
                Text('Rate any of the three. Tap a star again to clear it.', style: muted),
                const SizedBox(height: 24),
                FilledButton(
                  onPressed: _rating.isEmpty || _sending ? null : () => unawaited(_send()),
                  child: Text(_sending ? 'Sending…' : 'Send rating'),
                ),
                if (_problem != null) ...[
                  const SizedBox(height: 12),
                  Text(_problem!, style: TextStyle(color: theme.colorScheme.error)),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// One row of five stars. Tapping the star already chosen clears the row.
class _Stars extends StatelessWidget {
  const _Stars({
    required this.label,
    required this.stars,
    required this.onChanged,
    this.hint,
  });

  final String label;
  final String? hint;
  final int? stars;
  final ValueChanged<int?> onChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final chosen = stars ?? 0;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: theme.textTheme.titleSmall),
          if (hint != null)
            Text(
              hint!,
              style: theme.textTheme.bodySmall
                  ?.copyWith(color: theme.colorScheme.onSurfaceVariant),
            ),
          Row(
            children: [
              for (var n = 1; n <= 5; n += 1)
                IconButton(
                  tooltip: '$label, $n ${n == 1 ? 'star' : 'stars'}',
                  isSelected: n <= chosen,
                  icon: Icon(Icons.star_border, color: theme.colorScheme.outline),
                  selectedIcon: Icon(Icons.star, color: theme.colorScheme.primary),
                  onPressed: () => onChanged(n == stars ? null : n),
                ),
            ],
          ),
        ],
      ),
    );
  }
}
