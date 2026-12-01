import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'accounts.dart';
import 'addresses.dart';
import 'screens.dart';

/// What the address form says about the address, where it is typed (T614):
/// the privacy notice in one line, with the full notice a tap away.
const addressNotice = 'We use this address only to deliver your orders, and '
    'the courier on each order sees it. You can change or delete it any time.';

/// The profile (T614): who is signed in, and the one delivery address that
/// checkout delivers to.
class ProfileScreen extends StatefulWidget {
  const ProfileScreen({super.key, required this.customer, required this.addresses});

  final Customer customer;
  final Addresses addresses;

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  final _address = TextEditingController();
  final _note = TextEditingController();

  /// Whether the address has loaded, and whether one is saved.
  bool _loaded = false;
  bool _saved = false;
  bool _busy = false;
  bool _loadFailed = false;
  String? _problem;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void dispose() {
    _address.dispose();
    _note.dispose();
    super.dispose();
  }

  void _retry() {
    setState(() {
      _loadFailed = false;
    });
    unawaited(_load());
  }

  Future<void> _load() async {
    try {
      final saved = await widget.addresses.load();
      if (!mounted) return;
      setState(() {
        _show(saved);
        _loaded = true;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _loadFailed = true;
      });
    }
  }

  void _show(DeliveryAddress? saved) {
    _address.text = saved?.address ?? '';
    _note.text = saved?.courierNote ?? '';
    _saved = saved != null;
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _problem = null;
    });
    try {
      final kept = await widget.addresses.save(
        DeliveryAddress(address: _address.text, courierNote: _note.text),
      );
      if (!mounted) return;
      setState(() {
        _show(kept);
        _busy = false;
      });
      _tell('Address saved.');
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _problem = "Your address wasn't saved. Check your connection and try again.";
      });
    }
  }

  Future<void> _delete() async {
    setState(() {
      _busy = true;
      _problem = null;
    });
    try {
      await widget.addresses.delete();
      if (!mounted) return;
      setState(() {
        _show(null);
        _busy = false;
      });
      _tell('Address deleted.');
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _problem = "Your address wasn't deleted. Check your connection and try again.";
      });
    }
  }

  void _tell(String message) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final customer = widget.customer;
    return Scaffold(
      appBar: AppBar(title: const Text('Profile')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: [
                if (customer.name != null)
                  Text(customer.name!, style: theme.textTheme.titleLarge),
                if (customer.email != null) Text(customer.email!),
                const SizedBox(height: 32),
                Text('Delivery address', style: theme.textTheme.titleMedium),
                const SizedBox(height: 12),
                if (_loadFailed) ...[
                  const Text("Your address didn't load. Check your connection."),
                  const SizedBox(height: 12),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: FilledButton.tonal(
                      onPressed: _retry,
                      child: const Text('Try again'),
                    ),
                  ),
                ] else if (!_loaded)
                  const Center(child: CircularProgressIndicator())
                else
                  ..._form(theme),
              ],
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _form(ThemeData theme) {
    return [
      TextField(
        controller: _address,
        enabled: !_busy,
        minLines: 2,
        maxLines: 4,
        maxLength: longestAddress,
        keyboardType: TextInputType.multiline,
        // Rebuild as it is typed: Save waits for an address.
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(
          labelText: 'Address',
          hintText: 'House number, soi, road, district, province, postcode',
          border: OutlineInputBorder(),
        ),
      ),
      const SizedBox(height: 12),
      TextField(
        controller: _note,
        enabled: !_busy,
        maxLength: longestNote,
        decoration: const InputDecoration(
          labelText: 'Note for the courier (optional)',
          hintText: 'Such as: leave it at the guard house',
          border: OutlineInputBorder(),
        ),
      ),
      const SizedBox(height: 8),
      Text(addressNotice, style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton(
          onPressed: () => Navigator.of(context).push(
            MaterialPageRoute<void>(builder: (_) => const PrivacyNoticeScreen()),
          ),
          child: const Text('Read the privacy notice'),
        ),
      ),
      const SizedBox(height: 16),
      Wrap(
        spacing: 12,
        runSpacing: 12,
        children: [
          FilledButton(
            onPressed: _busy || _address.text.trim().isEmpty ? null : _save,
            child: const Text('Save address'),
          ),
          if (_saved)
            TextButton(
              onPressed: _busy ? null : _delete,
              child: const Text('Delete address'),
            ),
        ],
      ),
      if (_problem != null) ...[
        const SizedBox(height: 16),
        Text(_problem!, style: TextStyle(color: theme.colorScheme.error)),
      ],
    ];
  }
}
