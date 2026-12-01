import 'package:material_ui/material_ui.dart';

import 'events.dart';

/// Signing in, with Google only for now (T601).
class SignInScreen extends StatelessWidget {
  const SignInScreen({
    super.key,
    required this.busy,
    required this.problem,
    required this.onSignIn,
  });

  final bool busy;
  final String? problem;
  final VoidCallback onSignIn;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 360),
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text('Welcome', style: theme.textTheme.headlineMedium),
                  const SizedBox(height: 8),
                  const Text('Sign in with your Google account to order.'),
                  const SizedBox(height: 24),
                  FilledButton(
                    onPressed: busy ? null : onSignIn,
                    child: busy
                        ? const SizedBox.square(
                            dimension: 20,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Text('Continue with Google'),
                  ),
                  if (problem != null) ...[
                    const SizedBox(height: 16),
                    Text(
                      problem!,
                      style: TextStyle(color: theme.colorScheme.error),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// What the privacy notice says, section by section. A draft in plain
/// language under Thailand's PDPA, to be reviewed before launch. The
/// delivery address joined it in T614.
const privacyNotice = [
  (
    'What we collect',
    'Your Google account name and email, the delivery address and note for '
        'the courier you save, your orders, deliveries, ratings and any '
        'problems you report, and how you use this app.',
  ),
  (
    'Why',
    'To take and deliver your orders, to put things right when they go '
        'wrong, and to learn how well each restaurant and courier serves you, '
        'so we can serve you better. We need your delivery address to deliver '
        'what you order, and use it for nothing else.',
  ),
  (
    'Who sees it',
    'The restaurants and couriers who handle your orders, and our staff. '
        'Your delivery address goes to the courier on each order. We do not '
        'sell any of it.',
  ),
  (
    'How long we keep it',
    'Your delivery address until you change or delete it in your profile. '
        'Each order keeps a copy of where it went for 30 days, then the copy '
        'is deleted.',
  ),
  (
    'Your rights',
    'You can ask to see, correct or delete your data, and change your '
        'answer about offers. How to reach us about your data will be '
        'added before launch.',
  ),
];

/// The privacy notice on its own, from the profile (T614).
class PrivacyNoticeScreen extends StatelessWidget {
  const PrivacyNoticeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Privacy notice')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: [
                Text('How we use your information', style: theme.textTheme.titleLarge),
                for (final (heading, text) in privacyNotice) ...[
                  const SizedBox(height: 16),
                  Text(heading, style: theme.textTheme.titleSmall),
                  const SizedBox(height: 4),
                  Text(text),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// The privacy notice and the marketing question, shown once, on sign-up.
/// Both answers are equally easy: saying no changes nothing about ordering.
class ConsentScreen extends StatefulWidget {
  const ConsentScreen({super.key, required this.events, required this.onAnswered});

  final Events events;
  final VoidCallback onAnswered;

  @override
  State<ConsentScreen> createState() => _ConsentScreenState();
}

class _ConsentScreenState extends State<ConsentScreen> {
  bool _sending = false;
  String? _problem;

  Future<void> _answer(bool marketing) async {
    setState(() {
      _sending = true;
      _problem = null;
    });
    try {
      await widget.events.consentChanged(marketing: marketing, source: 'sign_up');
      if (!mounted) return;
      widget.onAnswered();
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _sending = false;
        _problem = "Your answer wasn't saved. Check your connection and choose again.";
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Before you order')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: [
                Text('How we use your information', style: theme.textTheme.titleLarge),
                for (final (heading, text) in privacyNotice) ...[
                  const SizedBox(height: 16),
                  Text(heading, style: theme.textTheme.titleSmall),
                  const SizedBox(height: 4),
                  Text(text),
                ],
                const SizedBox(height: 32),
                Text('Offers and tips', style: theme.textTheme.titleLarge),
                const SizedBox(height: 8),
                const Text(
                  'May we send you offers and tips about restaurants you might '
                  'like? Saying no changes nothing about your orders.',
                ),
                const SizedBox(height: 16),
                Wrap(
                  spacing: 12,
                  runSpacing: 12,
                  children: [
                    FilledButton.tonal(
                      onPressed: _sending ? null : () => _answer(true),
                      child: const Text('Yes, send me offers'),
                    ),
                    FilledButton.tonal(
                      onPressed: _sending ? null : () => _answer(false),
                      child: const Text('No, thanks'),
                    ),
                  ],
                ),
                if (_problem != null) ...[
                  const SizedBox(height: 16),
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
