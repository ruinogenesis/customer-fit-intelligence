import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ordering/src/deliveries.dart';
import 'package:ordering/src/tracking.dart';

import 'fakes.dart';

/// One order as GET /api/v1/profiles/{id}/deliveries/{order_id} answers.
const onTheWay = {
  'order_id': 'order-1',
  'restaurant_name': 'Krua Khun Mae',
  'status': 'on_the_way',
  'placed_at': '2026-12-02T06:00:00+00:00',
  'promised_eta': '2026-12-02T06:30:00+00:00',
  'eta': '2026-12-02T06:33:00+00:00',
  'rated': false,
};

http.Response answer(Object body, int status) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status);

ApiDeliveries api(MockClientHandler handler, {FakeAccounts? accounts}) =>
    ApiDeliveries(
      accounts ?? FakeAccounts(signedIn: true),
      client: MockClient(handler),
      base: 'https://api.example',
    );

void main() {
  test("orders on their way and one order's tracking, with the customer's token",
      () async {
    final asked = <http.Request>[];
    final deliveries = api((request) async {
      asked.add(request);
      return request.url.path.endsWith('/order-1')
          ? answer(onTheWay, 200)
          : answer({
              'deliveries': [onTheWay],
            }, 200);
    });
    final listed = await deliveries.onTheirWay();
    final one = await deliveries.track('order-1');
    expect([for (final request in asked) request.url.toString()], [
      'https://api.example/api/v1/profiles/cust-1/deliveries',
      'https://api.example/api/v1/profiles/cust-1/deliveries/order-1',
    ]);
    for (final request in asked) {
      expect(request.headers['Authorization'], 'Bearer token-1');
    }
    expect(listed.single.orderId, 'order-1');
    expect(one.stage, Stage.onTheWay);
    expect(one.restaurantName, 'Krua Khun Mae');
    expect(one.promisedEta, DateTime.utc(2026, 12, 2, 6, 30));
    expect(one.eta, DateTime.utc(2026, 12, 2, 6, 33));
    expect(one.minutesLate, 3);
  });

  test('an order not there is gone; other refusals are errors', () async {
    final gone = api((request) async => answer({'message': 'There is no such order.'}, 404));
    await expectLater(gone.track('order-9'), throwsA(isA<OrderGone>()));
    final broken = api((request) async => http.Response('Server Error', 500));
    await expectLater(broken.track('order-1'), throwsA(isA<http.ClientException>()));
    await expectLater(broken.onTheirWay(), throwsA(isA<http.ClientException>()));
    final nobody = api((request) async => answer(onTheWay, 200), accounts: FakeAccounts());
    await expectLater(nobody.onTheirWay(), throwsA(isA<StateError>()));
  });

  test('how it goes says when, against the promise', () {
    expect(howItGoes(kruaOrder), endsWith(', 3 min late'));
    expect(howItGoes(kruaOrder), startsWith('Arriving around '));
    final early = Tracking(
      orderId: 'order-2',
      restaurantName: 'Som Tam Nua',
      stage: Stage.delivered,
      placedAt: placedAt,
      promisedEta: placedAt.add(const Duration(minutes: 30)),
      eta: placedAt.add(const Duration(minutes: 28)),
    );
    expect(howItGoes(early), startsWith('Delivered at '));
    expect(howItGoes(early), endsWith(', 2 min early'));
    final onTime = Tracking(
      orderId: 'order-3',
      restaurantName: 'Som Tam Nua',
      stage: Stage.onTheWay,
      placedAt: placedAt,
      promisedEta: placedAt.add(const Duration(minutes: 30)),
      eta: placedAt.add(const Duration(minutes: 30, seconds: 20)),
    );
    expect(howItGoes(onTime), endsWith(', on time'));
  });
  test("a rating goes to POST .../rating with the customer's token, stars given only",
      () async {
    final sent = <http.Request>[];
    final deliveries = api((request) async {
      sent.add(request);
      return answer({'order_id': 'order-1', 'food': 5, 'accuracy': 4}, 201);
    });
    await deliveries.rate('order-1', const Rating(food: 5, accuracy: 4));
    final request = sent.single;
    expect(request.method, 'POST');
    expect(
      request.url.toString(),
      'https://api.example/api/v1/profiles/cust-1/deliveries/order-1/rating',
    );
    expect(request.headers['Authorization'], 'Bearer token-1');
    expect(request.headers['Content-Type'], startsWith('application/json'));
    expect(jsonDecode(request.body), {'food': 5, 'accuracy': 4});
    // The same stars again: the API answers 200, which is just as good.
    final again = api((request) async => answer({'order_id': 'order-1'}, 200));
    await again.rate('order-1', const Rating(food: 5, accuracy: 4));
  });

  test("a refused rating carries the API's message, or a plain one", () async {
    final rated = api(
      (request) async => answer({'message': 'This order has been rated already.'}, 409),
    );
    await expectLater(
      rated.rate('order-1', const Rating(courier: 3)),
      throwsA(isA<RatingRefused>()
          .having((e) => e.status, 'status', 409)
          .having((e) => e.message, 'message', 'This order has been rated already.')),
    );
    final broken = api((request) async => http.Response('Server Error', 503));
    await expectLater(
      broken.rate('order-1', const Rating(courier: 3)),
      throwsA(isA<RatingRefused>().having((e) => e.message, 'message', unrated)),
    );
  });

  test('a delivered order still to rate is to rate; a rated one is not', () {
    expect(kruaOrder.toRate, isFalse);
    expect(kruaDelivered.toRate, isTrue);
    final rated = Tracking.fromJson({
      ...onTheWay,
      'status': 'delivered',
      'rated': true,
    });
    expect((rated.delivered, rated.rated, rated.toRate), (true, true, false));
    expect(const Rating().isEmpty, isTrue);
    expect(const Rating(courier: 2).toJson(), {'courier': 2});
  });
}
