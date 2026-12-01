"""The simulated restaurants and their menus (T602).

The simulator's orders come from RESTAURANTS restaurants, rest-00 to rest-39
(fitcore.sim_events), which were only ids. catalog() gives each one a name,
a cuisine, a delivery fee, a usual delivery time and a menu of six to ten
dishes, so the ordering app has something to browse and simulated orders
point at restaurants with names. Everything is made from the tables below
and each restaurant's own random stream, so the same catalog comes out on
any machine. English names for now; Thai comes later, as a translation pass.

Money is whole satang, as everywhere (fitcore.documents).
"""

import random
from datetime import datetime
from typing import Any

from fitcore.sim_events import RESTAURANTS

# Each cuisine's dishes: name, a line for the menu, and a usual price in baht.
CUISINES: dict[str, tuple[tuple[str, str, int], ...]] = {
    "Thai street food": (
        (
            "Pad thai with shrimp",
            "Rice noodles with egg, tofu, peanuts and bean sprouts",
            80,
        ),
        (
            "Pad kra pao with pork",
            "Minced pork with holy basil and chilli, a fried egg on rice",
            65,
        ),
        (
            "Khao man gai",
            "Poached chicken on rice cooked in its broth, with ginger sauce",
            60,
        ),
        (
            "Crab fried rice",
            "Jasmine rice fried with crab meat, egg and spring onion",
            90,
        ),
        (
            "Tom yum goong",
            "Hot and sour shrimp soup with lemongrass and lime leaves",
            120,
        ),
        (
            "Green curry with chicken",
            "Coconut green curry with Thai eggplant and basil",
            95,
        ),
        (
            "Massaman curry with beef",
            "Slow-cooked beef and potatoes in a mild peanut curry",
            130,
        ),
        ("Moo ping", "Grilled pork skewers with sticky rice", 60),
        ("Khao moo daeng", "Red barbecue pork over rice with sweet gravy", 60),
        ("Pad see ew", "Wide rice noodles with soy, egg and Chinese broccoli", 70),
        ("Mango sticky rice", "Ripe mango with sweet coconut sticky rice", 90),
        ("Thai iced tea", "Strong black tea with condensed milk, over ice", 40),
    ),
    "Isan": (
        ("Som tam Thai", "Green papaya salad with peanuts, dried shrimp and lime", 60),
        (
            "Som tam pu pla ra",
            "Papaya salad with salted crab and fermented fish sauce",
            65,
        ),
        ("Larb moo", "Minced pork salad with mint, shallots and toasted rice", 80),
        ("Gai yang", "Half a grilled marinated chicken", 140),
        ("Nam tok neua", "Grilled beef salad with chilli and toasted rice", 110),
        ("Sai krok Isan", "Sour fermented pork and rice sausages", 70),
        ("Tam sua", "Papaya salad with rice vermicelli", 70),
        ("Kor moo yang", "Grilled pork neck with jaew dipping sauce", 110),
        ("Sticky rice", "A basket of steamed glutinous rice", 15),
        ("Tom saep", "Spicy and sour pork rib soup", 100),
        ("Larb ped", "Minced duck salad with herbs and toasted rice", 110),
        ("Tam taeng", "Spicy cucumber salad", 55),
    ),
    "Noodles": (
        (
            "Boat noodles with pork",
            "Small bowls of rich, dark pork broth with rice noodles",
            50,
        ),
        (
            "Tom yum noodles",
            "Hot and sour noodle soup with pork and ground peanuts",
            60,
        ),
        ("Beef noodle soup", "Braised beef and meatballs in a clear spiced broth", 60),
        (
            "Khao soi gai",
            "Northern curry noodle soup with chicken and crispy noodles",
            85,
        ),
        ("Bamee moo daeng", "Egg noodles with barbecue pork and wontons", 60),
        ("Yen ta fo", "Pink broth with fish balls, squid and morning glory", 60),
        ("Rad na moo", "Wide noodles in a thick gravy with pork and greens", 65),
        ("Kuay jab", "Rolled rice noodles in a peppery pork broth", 60),
        (
            "Seafood sukiyaki",
            "Glass noodles, seafood and vegetables with sukiyaki sauce",
            80,
        ),
        (
            "Fish ball noodle soup",
            "Thin rice noodles with fish balls in a clear broth",
            55,
        ),
        ("Wonton soup", "Shrimp and pork wontons in chicken broth", 55),
        ("Crispy pork egg noodles", "Dry egg noodles with crispy pork belly", 70),
    ),
    "Japanese": (
        ("Salmon sashimi", "Ten slices of fresh salmon", 190),
        ("Chicken teriyaki don", "Grilled chicken in teriyaki sauce over rice", 150),
        ("Tonkotsu ramen", "Pork bone broth, chashu, egg and thin noodles", 190),
        ("Katsu curry", "Crisp pork cutlet with Japanese curry and rice", 170),
        ("California roll", "Crab stick, avocado and cucumber, eight pieces", 140),
        ("Salmon nigiri set", "Six pieces of salmon nigiri", 180),
        ("Gyoza", "Six pan-fried pork dumplings", 90),
        ("Miso soup", "With tofu and wakame", 40),
        ("Karaage", "Japanese fried chicken with lemon and mayonnaise", 120),
        ("Unagi don", "Grilled eel over rice with sweet sauce", 290),
        ("Edamame", "Steamed soybeans with sea salt", 60),
        ("Matcha ice cream", "Two scoops of green tea ice cream", 70),
    ),
    "Korean": (
        (
            "Korean fried chicken",
            "Twice-fried chicken, sweet and spicy or soy garlic",
            220,
        ),
        ("Bibimbap", "Rice with vegetables, beef, egg and gochujang", 160),
        ("Kimchi jjigae", "Kimchi stew with pork and tofu", 150),
        ("Tteokbokki", "Rice cakes in a sweet and spicy sauce", 120),
        ("Bulgogi rice", "Marinated grilled beef over rice", 170),
        ("Japchae", "Sweet potato noodles with beef and vegetables", 140),
        ("Kimbap", "Rice rolls with egg, ham and vegetables", 110),
        ("Seafood pancake", "Crisp scallion pancake with squid and shrimp", 150),
        ("Soondubu jjigae", "Soft tofu stew with seafood", 150),
        ("Kimchi fried rice", "With a fried egg on top", 130),
        ("Corn cheese", "Sweet corn baked with melted cheese", 90),
        ("Hotteok", "Sweet pancakes filled with brown sugar and nuts", 60),
    ),
    "Burgers": (
        (
            "Classic cheeseburger",
            "Beef patty, cheddar, pickles, onion and house sauce",
            189,
        ),
        ("Double smash burger", "Two smashed beef patties with double cheese", 249),
        (
            "Crispy chicken burger",
            "Fried chicken thigh, slaw and spicy mayonnaise",
            179,
        ),
        (
            "Mushroom Swiss burger",
            "Beef patty with sauteed mushrooms and Swiss cheese",
            219,
        ),
        (
            "Plant-based burger",
            "A plant-based patty with lettuce, tomato and vegan mayo",
            229,
        ),
        ("Fries", "Skin-on fries with sea salt", 69),
        ("Cheese fries", "Fries with cheese sauce and spring onion", 99),
        ("Onion rings", "Beer-battered onion rings", 89),
        ("Chicken wings", "Six wings, buffalo or barbecue", 159),
        ("Chocolate milkshake", "Thick chocolate shake", 109),
        ("Coleslaw", "Crunchy cabbage and carrot slaw", 59),
        ("Iced lemon tea", "Freshly brewed, lightly sweetened", 45),
    ),
    "Pizza and pasta": (
        ("Margherita pizza", "Tomato, mozzarella and basil", 249),
        ("Pepperoni pizza", "Tomato, mozzarella and pepperoni", 299),
        ("Four cheese pizza", "Mozzarella, gorgonzola, parmesan and fontina", 329),
        ("Hawaiian pizza", "Ham and pineapple", 279),
        ("Tom yum seafood pizza", "Shrimp and squid with a tom yum sauce", 349),
        ("Spaghetti carbonara", "Bacon, egg yolk and parmesan", 219),
        ("Spaghetti bolognese", "Slow-cooked beef and tomato sauce", 199),
        ("Penne arrabbiata", "Spicy tomato and garlic sauce", 189),
        ("Lasagne", "Layers of beef ragu, bechamel and pasta", 239),
        ("Garlic bread", "With herb butter", 89),
        ("Tiramisu", "Coffee-soaked sponge with mascarpone", 129),
        ("Rocket and parmesan salad", "With balsamic dressing", 159),
    ),
    "Indian": (
        ("Butter chicken", "Tandoori chicken in a creamy tomato sauce", 220),
        (
            "Chicken tikka masala",
            "Chicken tikka in a spiced onion and tomato sauce",
            220,
        ),
        ("Palak paneer", "Indian cheese in a spinach sauce", 190),
        ("Dal makhani", "Black lentils slow-cooked with butter and cream", 160),
        ("Lamb rogan josh", "Lamb in a Kashmiri chilli sauce", 280),
        ("Chicken biryani", "Spiced rice layered with chicken, with raita", 240),
        ("Vegetable samosas", "Two pastries filled with spiced potato and peas", 90),
        ("Garlic naan", "Flatbread from the tandoor with garlic butter", 50),
        ("Plain naan", "Flatbread from the tandoor", 40),
        ("Chana masala", "Chickpeas in a tangy spiced sauce", 150),
        ("Mango lassi", "Yogurt and mango drink", 80),
        ("Gulab jamun", "Milk dumplings in rose syrup", 80),
    ),
    "Healthy bowls": (
        ("Salmon poke bowl", "Raw salmon, rice, avocado, edamame and sesame", 239),
        ("Tuna poke bowl", "Raw tuna, rice, cucumber, seaweed and ponzu", 229),
        (
            "Chicken quinoa bowl",
            "Grilled chicken, quinoa, roasted vegetables and tahini",
            199,
        ),
        ("Tofu teriyaki bowl", "Teriyaki tofu, brown rice and greens", 179),
        ("Chicken Caesar wrap", "Grilled chicken, romaine and parmesan in a wrap", 169),
        ("Greek salad", "Tomato, cucumber, olives and feta", 159),
        ("Avocado toast", "Sourdough with smashed avocado and a poached egg", 149),
        ("Acai bowl", "Acai, banana, granola and berries", 189),
        ("Green smoothie", "Spinach, banana, apple and ginger", 119),
        ("Overnight oats", "Oats soaked in almond milk with chia and fruit", 129),
        ("Roasted vegetable soup", "With a slice of wholegrain bread", 129),
        ("Orange juice", "Cold-pressed", 99),
    ),
    "Coffee and desserts": (
        ("Iced latte", "Espresso and milk over ice", 75),
        ("Americano", "Espresso and hot water", 60),
        ("Cappuccino", "Espresso with steamed milk and foam", 70),
        ("Iced mocha", "Espresso, chocolate and milk over ice", 85),
        ("Matcha latte", "Japanese green tea with milk", 85),
        ("Butter croissant", "Baked this morning", 65),
        ("Chocolate brownie", "Fudgy, with walnuts", 75),
        ("Banana bread", "A thick slice, toasted", 70),
        ("Baked cheesecake", "New York style", 120),
        ("Honey toast", "Thick toast with honey, butter and vanilla ice cream", 159),
        ("Thai tea bingsu", "Shaved milk ice with Thai tea and toppings", 159),
        ("Coconut ice cream", "Served in a coconut shell", 60),
    ),
}

# Four restaurants per cuisine. rest-NN cooks the (NN mod 10)th cuisine and
# has the (NN div 10)th of its names, so each cuisine is spread over the ids.
NAMES: dict[str, tuple[str, str, str, str]] = {
    "Thai street food": (
        "Krua Khun Mae",
        "Pad Thai Sukhumvit",
        "Rot Dee Kitchen",
        "Baan Kra Pao",
    ),
    "Isan": ("Som Tam Nua", "Isan Corner", "Gai Yang Wichian", "Larb Lao Dee"),
    "Noodles": (
        "Boat Noodle Victory",
        "Khao Soi Lamduan",
        "Bamee Ari",
        "Yen Ta Fo Saphan Khwai",
    ),
    "Japanese": ("Sakura Sushi Bar", "Ramen Tsubaki", "Donburi House", "Izakaya Hana"),
    "Korean": ("Seoul Kitchen", "Kimchi Pot", "Gangnam Fried Chicken", "Bibim House"),
    "Burgers": ("Sixty Burgers", "Patty Shack", "Bun and Grill", "Burger Lab Ekkamai"),
    "Pizza and pasta": (
        "Forno Napoli",
        "Pasta Mia",
        "Slice Thonglor",
        "Trattoria Sole",
    ),
    "Indian": (
        "Masala Junction",
        "Tandoor Nights",
        "Curry Leaf Silom",
        "Biryani Bazaar",
    ),
    "Healthy bowls": ("Green Bowl Co.", "Poke Lagoon", "Fit Kitchen Ari", "Salad Days"),
    "Coffee and desserts": (
        "Daily Grind Cafe",
        "Bingsu Garden",
        "Toast and Tea",
        "Morning Glory Bakery",
    ),
}

DISHES = (6, 10)  # the fewest and most dishes a menu has
FEES = (0, 10, 15, 20, 25, 29)  # delivery fees in baht
MINUTES = (20, 25, 30, 35, 40, 45)  # usual delivery times
SATANG = 100


def restaurant_ids() -> list[str]:
    """The simulator's restaurant ids, as its orders carry them."""
    return [f"rest-{n:02d}" for n in range(RESTAURANTS)]


def restaurant(n: int, updated_at: datetime) -> dict[str, Any]:
    """rest-NN's document, fitcore.documents' restaurants schema."""
    restaurant_id = restaurant_ids()[n]
    cuisine = list(CUISINES)[n % len(CUISINES)]
    # Python's random with a text seed comes out the same on every machine.
    rng = random.Random(f"fitcore.sim_catalog/{restaurant_id}")
    dishes = CUISINES[cuisine]
    picked = sorted(rng.sample(range(len(dishes)), rng.randint(*DISHES)))
    return {
        "restaurant_id": restaurant_id,
        "name": NAMES[cuisine][n // len(CUISINES)],
        "cuisine": cuisine,
        "delivery_fee": rng.choice(FEES) * SATANG,
        "delivery_minutes": rng.choice(MINUTES),
        "open": True,
        "dishes": [
            {
                "dish_id": f"{restaurant_id}-{i + 1:02d}",
                "name": dishes[i][0],
                "description": dishes[i][1],
                # Each kitchen prices a little differently, to the nearest 5 baht.
                "price": round(dishes[i][2] * rng.uniform(0.9, 1.2) / 5) * 5 * SATANG,
            }
            for i in picked
        ],
        "updated_at": updated_at,
    }


def catalog(updated_at: datetime) -> list[dict[str, Any]]:
    """Every simulated restaurant's document, rest-00 first."""
    return [restaurant(n, updated_at) for n in range(RESTAURANTS)]
