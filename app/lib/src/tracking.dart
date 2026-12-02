import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'checkout.dart' show Shop, clock;
import 'deliveries.dart';
import 'rating.dart';

/// How often an open tracking screen, and home while an order is on its
/// way, ask the API again (T604). Push comes with T611.
const followEvery = Duration(seconds: 15);

String stageName(Stage stage) => switch (stage) {
      Stage.preparing => 'Preparing',
      Stage.onTheWay => 'On the way',
      Stage.delivered => 'Delivered',
    };

/// When it arrives (or did), against the promise, in one line.
String howItGoes(Tracking tracking) {
  final late = tracking.minutesLate;
  final against = late > 0
      ? '$late min late'
      : late < 0
          ? '${-late} min early'
          : 'on time';
  final at = clock(tracking.eta);
  return tracking.delivered
      ? 'Delivered at $at, $against'
      : 'Arriving around $at, $against';
}

/// One order, followed live (T604): preparing, on the way, delivered, and
/// when it arrives against when it was promised. Asks again every
/// followEvery while open, until it is delivered; then offers to rate it
/// (T605).
class TrackingScreen extends StatefulWidget {
  const TrackingScreen({super.key, required this.shop, required this.orderId});

  final Shop shop;
  final String orderId;

  @override
  State<TrackingScreen> createState() => _TrackingScreenState();
}

class _TrackingScreenState extends State<TrackingScreen> {
  Tracking? _tracking;
  bool _gone = false;
  bool _failed = false;
  Timer? _every;

  @override
  void initState() {
    super.initState();
    unawaited(_check());
    _every = Timer.periodic(followEvery, (_) => unawaited(_check()));
  }

  @override
  void dispose() {
    _every?.cancel();
    super.dispose();
  }

  Future<void> _check() async {
    try {
      final now = await widget.shop.deliveries.track(widget.orderId);
      if (!mounted) return;
      setState(() {
        _tracking = now;
        _failed = false;
      });
      if (now.delivered) {
        _every?.cancel();
        // Home's card for it can go.
        widget.shop.ordersChanged.value += 1;
      }
    } on OrderGone {
      if (!mounted) return;
      _every?.cancel();
      setState(() {
        _gone = true;
      });
    } catch (_) {
      // Shown below; the next check tries again.
      if (!mounted) return;
      setState(() {
        _failed = true;
      });
    }
  }

  Future<void> _rate(Tracking tracking) async {
    if (await rateOrder(context, widget.shop, tracking)) await _check();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Your order')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: _contents(context),
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _contents(BuildContext context) {
    final theme = Theme.of(context);
    final muted = TextStyle(color: theme.colorScheme.onSurfaceVariant);
    final tracking = _tracking;
    if (_gone) return const [Text('This order is no longer here.')];
    if (tracking == null) {
      if (!_failed) return const [Center(child: CircularProgressIndicator())];
      return [
        const Text("Your order didn't load. Check your connection."),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton(
            onPressed: () => unawaited(_check()),
            child: const Text('Try again'),
          ),
        ),
      ];
    }
    return [
      Text(tracking.restaurantName, style: theme.textTheme.titleLarge),
      const SizedBox(height: 8),
      Text(howItGoes(tracking), style: theme.textTheme.titleMedium),
      const SizedBox(height: 4),
      Text(
        'Promised by ${clock(tracking.promisedEta)}, ordered at ${clock(tracking.placedAt)}',
        style: muted,
      ),
      const SizedBox(height: 24),
      for (final stage in Stage.values)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Row(
            children: [
              Icon(
                stage.index <= tracking.stage.index
                    ? Icons.check_circle
                    : Icons.radio_button_unchecked,
                color: stage.index <= tracking.stage.index
                    ? theme.colorScheme.primary
                    : theme.colorScheme.outline,
              ),
              const SizedBox(width: 12),
              Text(
                stageName(stage),
                style: stage == tracking.stage
                    ? theme.textTheme.titleSmall
                    : theme.textTheme.bodyMedium,
              ),
            ],
          ),
        ),
      if (tracking.delivered) ...[
        const SizedBox(height: 24),
        if (tracking.rated)
          Text('Thanks for rating this order.', style: muted)
        else
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton(
              onPressed: () => unawaited(_rate(tracking)),
              child: const Text('Rate your order'),
            ),
          ),
      ],
      if (_failed) ...[
        const SizedBox(height: 16),
        Text("Couldn't check just now. Trying again.", style: muted),
      ],
    ];
  }
}

/// On home (T604): a card for each order not yet delivered, which opens its
/// tracking; and for each delivered in the last 24 hours and not yet rated,
/// one that asks how it was and opens its rating (T605). Loads with home,
/// after each payment, arrival or rating, and every followEvery while any
/// order is on its way.
class OnTheirWay extends StatefulWidget {
  const OnTheirWay({super.key, required this.shop});

  final Shop shop;

  @override
  State<OnTheirWay> createState() => _OnTheirWayState();
}

class _OnTheirWayState extends State<OnTheirWay> {
  List<Tracking> _orders = const [];
  Timer? _next;

  @override
  void initState() {
    super.initState();
    widget.shop.ordersChanged.addListener(_reload);
    _reload();
  }

  @override
  void dispose() {
    widget.shop.ordersChanged.removeListener(_reload);
    _next?.cancel();
    super.dispose();
  }

  void _reload() {
    unawaited(_load());
  }

  Future<void> _load() async {
    _next?.cancel();
    try {
      final orders = await widget.shop.deliveries.onTheirWay();
      if (!mounted) return;
      setState(() {
        _orders = orders;
      });
      if (orders.any((order) => !order.delivered)) _next = Timer(followEvery, _reload);
    } catch (_) {
      // Home stays as it was; the next payment or visit asks again.
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_orders.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final order in _orders)
          Card(
            child: order.toRate ? _howWasIt(context, order) : _onItsWay(context, order),
          ),
        const SizedBox(height: 12),
      ],
    );
  }

  Widget _howWasIt(BuildContext context, Tracking order) => ListTile(
        leading: const Icon(Icons.star_outline),
        title: Text('How was ${order.restaurantName}?'),
        subtitle: Text('Delivered at ${clock(order.eta)}. Tap to rate it.'),
        onTap: () => unawaited(rateOrder(context, widget.shop, order)),
      );

  Widget _onItsWay(BuildContext context, Tracking order) => ListTile(
        leading: const Icon(Icons.delivery_dining),
        title: Text('${order.restaurantName}: ${stageName(order.stage).toLowerCase()}'),
        subtitle: Text(howItGoes(order)),
        onTap: () => Navigator.of(context).push(
          MaterialPageRoute<void>(
            builder: (_) => TrackingScreen(shop: widget.shop, orderId: order.orderId),
          ),
        ),
      );
}
