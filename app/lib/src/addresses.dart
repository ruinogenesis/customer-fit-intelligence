import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'accounts.dart';
import 'events.dart' show apiBase, sendTimeout;

/// How long an address and a note for the courier may be: the API's limits.
const longestAddress = 300;
const longestNote = 200;

/// Where a customer wants orders delivered (T614): one address, and a note
/// for the courier that may be empty.
class DeliveryAddress {
  const DeliveryAddress({required this.address, this.courierNote = ''});

  factory DeliveryAddress.fromJson(Map<String, dynamic> json) => DeliveryAddress(
        address: json['address'] as String,
        courierNote: json['courier_note'] as String,
      );

  final String address;
  final String courierNote;

  Map<String, Object?> toJson() => {'address': address, 'courier_note': courierNote};
}

/// Where the app keeps the customer's address, so tests can stand in for
/// the API.
abstract class Addresses {
  /// The saved address, or null when there is none.
  Future<DeliveryAddress?> load();

  /// Saves address over the one before; answers with it as kept, trimmed.
  Future<DeliveryAddress> save(DeliveryAddress address);

  /// Deletes the saved address; none saved is fine.
  Future<void> delete();
}

/// The API answered with something it should not have.
class AddressRefused implements Exception {
  const AddressRefused(this.status, this.body);

  final int status;
  final String body;

  @override
  String toString() => 'The API refused the address ($status): $body';
}

/// The customer's address at /api/v1/profiles/{their id}/address, with
/// their own ID token: the API lets each customer reach their own only.
class ApiAddresses implements Addresses {
  ApiAddresses(
    this._accounts, {
    http.Client? client,
    this._base = apiBase,
    this._timeout = sendTimeout,
  }) : _client = client ?? http.Client();

  final Accounts _accounts;
  final http.Client _client;
  final String _base;
  final Duration _timeout;

  Uri get _address {
    final customer = _accounts.current;
    if (customer == null) throw StateError('Nobody is signed in.');
    final id = Uri.encodeComponent(customer.id);
    return Uri.parse('$_base/api/v1/profiles/$id/address');
  }

  Future<Map<String, String>> _headers() async =>
      {'Authorization': 'Bearer ${await _accounts.idToken()}'};

  @override
  Future<DeliveryAddress?> load() => _load().timeout(_timeout);

  Future<DeliveryAddress?> _load() async {
    final response = await _client.get(_address, headers: await _headers());
    if (response.statusCode == 404) return null;
    return _kept(response);
  }

  @override
  Future<DeliveryAddress> save(DeliveryAddress address) =>
      _save(address).timeout(_timeout);

  Future<DeliveryAddress> _save(DeliveryAddress address) async {
    final response = await _client.put(
      _address,
      headers: {...await _headers(), 'Content-Type': 'application/json'},
      body: jsonEncode(address.toJson()),
    );
    return _kept(response);
  }

  @override
  Future<void> delete() => _delete().timeout(_timeout);

  Future<void> _delete() async {
    final response = await _client.delete(_address, headers: await _headers());
    if (response.statusCode != 204) {
      throw AddressRefused(response.statusCode, response.body);
    }
  }

  DeliveryAddress _kept(http.Response response) {
    if (response.statusCode != 200) {
      throw AddressRefused(response.statusCode, response.body);
    }
    final body = jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return DeliveryAddress.fromJson(body);
  }
}
