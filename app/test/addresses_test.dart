import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ordering/src/addresses.dart';

import 'fakes.dart';

/// What the API keeps and answers with for an address (T614).
const kept = {
  'customer_id': 'cust-1',
  'address': '99/1 Soi Sukhumvit 31, Bangkok 10110',
  'courier_note': 'Leave it at the guard house',
  'updated_at': '2026-12-01T16:00:00+00:00',
};

http.Response answer(Object body, int status) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status);

ApiAddresses api(MockClientHandler handler, {FakeAccounts? accounts}) => ApiAddresses(
      accounts ?? FakeAccounts(signedIn: true),
      client: MockClient(handler),
      base: 'https://api.example',
    );

void main() {
  test("the address is read, saved and deleted at the customer's own path",
      () async {
    final asked = <http.Request>[];
    final addresses = api((request) async {
      asked.add(request);
      return request.method == 'DELETE'
          ? http.Response('', 204)
          : answer(kept, 200);
    });
    final loaded = await addresses.load();
    expect(loaded!.address, '99/1 Soi Sukhumvit 31, Bangkok 10110');
    expect(loaded.courierNote, 'Leave it at the guard house');
    final saved = await addresses.save(
      const DeliveryAddress(
        address: ' 99/1 Soi Sukhumvit 31, Bangkok 10110 ',
        courierNote: 'Leave it at the guard house',
      ),
    );
    expect(saved.address, '99/1 Soi Sukhumvit 31, Bangkok 10110');
    await addresses.delete();
    expect([for (final request in asked) request.method], ['GET', 'PUT', 'DELETE']);
    for (final request in asked) {
      expect(
        request.url.toString(),
        'https://api.example/api/v1/profiles/cust-1/address',
      );
      expect(request.headers['Authorization'], 'Bearer token-1');
    }
    expect(asked[1].headers['Content-Type'], startsWith('application/json'));
    expect(jsonDecode(asked[1].body), {
      'address': ' 99/1 Soi Sukhumvit 31, Bangkok 10110 ',
      'courier_note': 'Leave it at the guard house',
    });
  });

  test('no address saved loads as none', () async {
    final addresses = api(
      (request) async => answer({
        'code': 'not_found',
        'message': 'No delivery address is saved.',
      }, 404),
    );
    expect(await addresses.load(), isNull);
  });

  test('a refusal or no answer is an error', () async {
    final refused = api((request) async => answer({}, 403));
    await expectLater(
      refused.load(),
      throwsA(isA<AddressRefused>().having((e) => e.status, 'status', 403)),
    );
    await expectLater(
      refused.save(const DeliveryAddress(address: '1 Silom Road')),
      throwsA(isA<AddressRefused>()),
    );
    await expectLater(refused.delete(), throwsA(isA<AddressRefused>()));
    final never = Completer<http.Response>();
    final silent = ApiAddresses(
      FakeAccounts(signedIn: true),
      client: MockClient((request) => never.future),
      base: 'https://api.example',
      timeout: const Duration(milliseconds: 10),
    );
    await expectLater(silent.load(), throwsA(isA<TimeoutException>()));
  });

  test('nobody signed in has no address to reach', () async {
    final addresses = api(
      (request) async => answer(kept, 200),
      accounts: FakeAccounts(),
    );
    await expectLater(addresses.load(), throwsA(isA<StateError>()));
  });
}
