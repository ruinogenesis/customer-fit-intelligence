import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ordering/src/orders.dart';

import 'fakes.dart';

/// POST /api/v1/orders's answer, as the API sends it (T603).
const kept = {
  'order_id': 'order-1',
  'customer_id': 'cust-1',
  'restaurant_id': 'rest-00',
  'restaurant_name': 'Krua Khun Mae',
  'lines': [
    {
      'dish_id': 'rest-00-01',
      'name': 'Pad thai with shrimp',
      'price': 8000,
      'quantity': 1,
    },
  ],
  'food': 8000,
  'delivery_fee': 1500,
  'small_order_fee': 2000,
  'total': 11500,
  'gateway': 'sandbox',
  'charge_id': 'sandbox_1',
  'placed_at': '2026-12-02T06:00:00+00:00',
  'promised_eta': '2026-12-02T06:30:00+00:00',
};

const order = Order(
  orderId: 'order-1',
  customerId: 'cust-1',
  restaurantId: 'rest-00',
  lines: [('rest-00-01', 1)],
  card: sandboxCard,
  total: 11500,
);

http.Response answer(Object body, int status) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status);

ApiOrders api(MockClientHandler handler) => ApiOrders(
      FakeAccounts(signedIn: true),
      client: MockClient(handler),
      base: 'https://api.example',
    );

void main() {
  test("an order is sent with the customer's token, and its receipt read",
      () async {
    final asked = <http.Request>[];
    final orders = api((request) async {
      asked.add(request);
      return answer(kept, 201);
    });
    final receipt = await orders.place(order);
    final request = asked.single;
    expect(request.method, 'POST');
    expect(request.url.toString(), 'https://api.example/api/v1/orders');
    expect(request.headers['Authorization'], 'Bearer token-1');
    expect(request.headers['Content-Type'], startsWith('application/json'));
    expect(jsonDecode(request.body), {
      'order_id': 'order-1',
      'customer_id': 'cust-1',
      'restaurant_id': 'rest-00',
      'lines': [
        {'dish_id': 'rest-00-01', 'quantity': 1},
      ],
      'card': 'sandbox_card',
      'total': 11500,
    });
    expect(receipt.restaurantName, 'Krua Khun Mae');
    expect(receipt.lines.single.name, 'Pad thai with shrimp');
    expect(
      (receipt.food, receipt.deliveryFee, receipt.smallOrderFee, receipt.total),
      (8000, 1500, 2000, 11500),
    );
    expect(receipt.promisedEta, DateTime.utc(2026, 12, 2, 6, 30));
  });

  test('sent again, the same order is answered with its receipt', () async {
    final orders = api((request) async => answer(kept, 200));
    expect((await orders.place(order)).orderId, 'order-1');
  });

  test("a refusal carries the API's message, or a plain one", () async {
    final declined = api(
      (request) async => answer({
        'code': 'payment_required',
        'message': 'The card was declined, so nothing was charged.',
      }, 402),
    );
    await expectLater(
      declined.place(order),
      throwsA(
        isA<OrderRefused>()
            .having((e) => e.status, 'status', 402)
            .having(
              (e) => e.message,
              'message',
              'The card was declined, so nothing was charged.',
            ),
      ),
    );
    final broken = api((request) async => http.Response('Server Error', 500));
    await expectLater(
      broken.place(order),
      throwsA(isA<OrderRefused>().having((e) => e.message, 'message', unsent)),
    );
  });

  test('no answer is an error', () async {
    final never = Completer<http.Response>();
    final silent = ApiOrders(
      FakeAccounts(signedIn: true),
      client: MockClient((request) => never.future),
      base: 'https://api.example',
      timeout: const Duration(milliseconds: 10),
    );
    await expectLater(silent.place(order), throwsA(isA<TimeoutException>()));
  });
}
