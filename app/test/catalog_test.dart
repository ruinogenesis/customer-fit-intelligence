import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ordering/src/catalog.dart';

import 'fakes.dart';

/// GET /api/v1/catalog's answer, as the API sends it (T602).
const answer = {
  'restaurants': [
    {
      'restaurant_id': 'rest-00',
      'name': 'Krua Khun Mae',
      'cuisine': 'Thai street food',
      'delivery_fee': 1500,
      'delivery_minutes': 30,
      'dishes': [
        {
          'dish_id': 'rest-00-01',
          'name': 'Pad thai with shrimp',
          'description': 'Rice noodles with egg, tofu and peanuts',
          'price': 8000,
        },
      ],
    },
  ],
  'small_order': {'fee': 2000, 'under': 10000},
};

List<String> names(List<Found> found) => [for (final hit in found) hit.dish.name];

void main() {
  test('money reads as baht, with satang only when there are some', () {
    expect(baht(8000), '฿80');
    expect(baht(14050), '฿140.50');
    expect(baht(5), '฿0.05');
    expect(baht(0), '฿0');
  });

  test('search finds dishes by name first, then by what else it says', () {
    // Pad thai and som tam say "thai" in their names; the green curry's
    // restaurant cooks Thai street food.
    expect(names(search(sample, 'thai')), [
      'Pad thai with shrimp',
      'Som tam Thai',
      'Green curry with chicken',
    ]);
    expect(names(search(sample, 'peanuts')), ['Pad thai with shrimp', 'Som tam Thai']);
    expect(names(search(sample, 'isan chicken')), ['Gai yang']);
    expect(names(search(sample, '  Gai   YANG ')), ['Gai yang']);
    expect(search(sample, 'sushi'), isEmpty);
    expect(search(sample, '   '), isEmpty);
  });

  test("the catalog is read with the customer's token", () async {
    final asked = <http.Request>[];
    final client = MockClient((request) async {
      asked.add(request);
      return http.Response.bytes(utf8.encode(jsonEncode(answer)), 200);
    });
    final catalog = ApiCatalog(
      FakeAccounts(signedIn: true),
      client: client,
      base: 'https://api.example',
    );
    final loaded = await catalog.load();
    expect(asked.single.method, 'GET');
    expect(asked.single.url.toString(), 'https://api.example/api/v1/catalog');
    expect(asked.single.headers['Authorization'], 'Bearer token-1');
    final restaurant = loaded.restaurants.single;
    expect(restaurant.name, 'Krua Khun Mae');
    expect(restaurant.summary, 'Thai street food, ฿15 delivery, about 30 min');
    expect(restaurant.dishes.single.price, 8000);
    expect(loaded.smallOrder.fee, 2000);
    expect(loaded.smallOrder.under, 10000);
  });

  test('the small-order fee comes under the line, not at it', () {
    const rule = SmallOrder(fee: 2000, under: 10000);
    expect(rule.feeFor(0), 2000);
    expect(rule.feeFor(9999), 2000);
    expect(rule.feeFor(10000), 0);
    expect(rule.feeFor(25000), 0);
  });

  test('a refusal or no answer is an error', () async {
    final refused = ApiCatalog(
      FakeAccounts(signedIn: true),
      client: MockClient((request) async => http.Response('{}', 401)),
      base: 'https://api.example',
    );
    await expectLater(
      refused.load(),
      throwsA(isA<CatalogRefused>().having((e) => e.status, 'status', 401)),
    );
    final never = Completer<http.Response>();
    final silent = ApiCatalog(
      FakeAccounts(signedIn: true),
      client: MockClient((request) => never.future),
      base: 'https://api.example',
      timeout: const Duration(milliseconds: 10),
    );
    await expectLater(silent.load(), throwsA(isA<TimeoutException>()));
  });
}
