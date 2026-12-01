import 'package:flutter_test/flutter_test.dart';
import 'package:ordering/src/cart.dart';
import 'package:ordering/src/catalog.dart';

import 'fakes.dart';

void main() {
  test('a bill adds the small-order fee under ฿100, and says what skips it', () {
    final cart = Cart()..add(kruaKhunMae, padThai);
    final small = cart.bill(smallOrder);
    expect(
      (small.food, small.deliveryFee, small.smallOrderFee, small.total),
      (8000, 1500, 2000, 11500),
    );
    expect(small.toSkipSmallOrderFee, 2000);
    cart.add(kruaKhunMae, padThai);
    final enough = cart.bill(smallOrder);
    expect((enough.food, enough.smallOrderFee, enough.total), (16000, 0, 17500));
    expect(enough.toSkipSmallOrderFee, 0);
    expect(cart.count, 2);
  });

  test("a cart holds one restaurant's dishes: another's empties it", () {
    final cart = Cart()..add(kruaKhunMae, padThai);
    expect(cart.takes(kruaKhunMae), isTrue);
    expect(cart.takes(somTamNua), isFalse);
    cart.add(somTamNua, somTam);
    expect(cart.restaurant, somTamNua);
    expect([for (final line in cart.lines) line.dish.name], ['Som tam Thai']);
  });

  test('the last one out empties the cart, and a dish stops at 20', () {
    final cart = Cart();
    for (var i = 0; i < 25; i++) {
      cart.add(kruaKhunMae, padThai);
    }
    expect(cart.quantityOf(padThai), mostOfADish);
    for (var i = 0; i < mostOfADish; i++) {
      cart.remove(padThai);
    }
    expect(cart.isEmpty, isTrue);
    expect(cart.restaurant, isNull);
    expect(cart.takes(somTamNua), isTrue);
  });

  test('the order id stays until the cart changes', () {
    final cart = Cart()..add(kruaKhunMae, padThai);
    final first = cart.orderId;
    expect(cart.orderId, first);
    cart.add(kruaKhunMae, greenCurry);
    expect(cart.orderId, isNot(first));
  });

  test('a newer catalog changes prices and drops what is gone', () {
    final cart = Cart()
      ..add(kruaKhunMae, padThai)
      ..add(kruaKhunMae, greenCurry);
    const dearer = Restaurant(
      id: 'rest-00',
      name: 'Krua Khun Mae',
      cuisine: 'Thai street food',
      deliveryFee: 2500,
      deliveryMinutes: 30,
      dishes: [
        Dish(
          id: 'rest-00-01',
          name: 'Pad thai with shrimp',
          description: 'Rice noodles with egg, tofu and peanuts',
          price: 9000,
        ),
      ],
    );
    cart.refresh(const [dearer, somTamNua]);
    expect([for (final line in cart.lines) (line.dish.name, line.price)], [
      ('Pad thai with shrimp', 9000),
    ]);
    expect(cart.bill(smallOrder).deliveryFee, 2500);
    cart.refresh(const [somTamNua]);
    expect(cart.isEmpty, isTrue);
  });
}
