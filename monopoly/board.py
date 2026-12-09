"""Static data for the standard (US) Monopoly board and card decks."""

GO, JAIL, GO_TO_JAIL, FREE_PARKING = 0, 10, 30, 20
GO_SALARY = 200
JAIL_FINE = 50
STARTING_CASH = 1500
TOTAL_HOUSES = 32
TOTAL_HOTELS = 12

# Square kinds
PROPERTY, RAILROAD, UTILITY, TAX, CHANCE, CHEST, CORNER = (
    "property", "railroad", "utility", "tax", "chance", "chest", "corner")


def _prop(name, group, price, rents, house_cost):
    return dict(name=name, kind=PROPERTY, group=group, price=price,
                rents=rents, house_cost=house_cost)


def _rr(name):
    return dict(name=name, kind=RAILROAD, group="railroad", price=200)


def _util(name):
    return dict(name=name, kind=UTILITY, group="utility", price=150)


# rents: base, 1 house, 2, 3, 4, hotel
SQUARES = [
    dict(name="Go", kind=CORNER),
    _prop("Mediterranean Avenue", "brown", 60, (2, 10, 30, 90, 160, 250), 50),
    dict(name="Community Chest", kind=CHEST),
    _prop("Baltic Avenue", "brown", 60, (4, 20, 60, 180, 320, 450), 50),
    dict(name="Income Tax", kind=TAX, amount=200),
    _rr("Reading Railroad"),
    _prop("Oriental Avenue", "lightblue", 100, (6, 30, 90, 270, 400, 550), 50),
    dict(name="Chance", kind=CHANCE),
    _prop("Vermont Avenue", "lightblue", 100, (6, 30, 90, 270, 400, 550), 50),
    _prop("Connecticut Avenue", "lightblue", 120, (8, 40, 100, 300, 450, 600), 50),
    dict(name="Jail / Just Visiting", kind=CORNER),
    _prop("St. Charles Place", "pink", 140, (10, 50, 150, 450, 625, 750), 100),
    _util("Electric Company"),
    _prop("States Avenue", "pink", 140, (10, 50, 150, 450, 625, 750), 100),
    _prop("Virginia Avenue", "pink", 160, (12, 60, 180, 500, 700, 900), 100),
    _rr("Pennsylvania Railroad"),
    _prop("St. James Place", "orange", 180, (14, 70, 200, 550, 750, 950), 100),
    dict(name="Community Chest", kind=CHEST),
    _prop("Tennessee Avenue", "orange", 180, (14, 70, 200, 550, 750, 950), 100),
    _prop("New York Avenue", "orange", 200, (16, 80, 220, 600, 800, 1000), 100),
    dict(name="Free Parking", kind=CORNER),
    _prop("Kentucky Avenue", "red", 220, (18, 90, 250, 700, 875, 1050), 150),
    dict(name="Chance", kind=CHANCE),
    _prop("Indiana Avenue", "red", 220, (18, 90, 250, 700, 875, 1050), 150),
    _prop("Illinois Avenue", "red", 240, (20, 100, 300, 750, 925, 1100), 150),
    _rr("B&O Railroad"),
    _prop("Atlantic Avenue", "yellow", 260, (22, 110, 330, 800, 975, 1150), 150),
    _prop("Ventnor Avenue", "yellow", 260, (22, 110, 330, 800, 975, 1150), 150),
    _util("Water Works"),
    _prop("Marvin Gardens", "yellow", 280, (24, 120, 360, 850, 1025, 1200), 150),
    dict(name="Go To Jail", kind=CORNER),
    _prop("Pacific Avenue", "green", 300, (26, 130, 390, 900, 1100, 1275), 200),
    _prop("North Carolina Avenue", "green", 300, (26, 130, 390, 900, 1100, 1275), 200),
    dict(name="Community Chest", kind=CHEST),
    _prop("Pennsylvania Avenue", "green", 320, (28, 150, 450, 1000, 1200, 1400), 200),
    _rr("Short Line"),
    dict(name="Chance", kind=CHANCE),
    _prop("Park Place", "darkblue", 350, (35, 175, 500, 1100, 1300, 1500), 200),
    dict(name="Luxury Tax", kind=TAX, amount=100),
    _prop("Boardwalk", "darkblue", 400, (50, 200, 600, 1400, 1700, 2000), 200),
]

# Cards: (text, action, argument)
CHANCE_CARDS = [
    ("Advance to Go (Collect $200)", "move", 0),
    ("Advance to Illinois Avenue", "move", 24),
    ("Advance to St. Charles Place", "move", 11),
    ("Advance to the nearest Utility (pay 10x dice if owned)", "nearest_utility", None),
    ("Advance to the nearest Railroad (pay double rent if owned)", "nearest_railroad", None),
    ("Advance to the nearest Railroad (pay double rent if owned)", "nearest_railroad", None),
    ("Bank pays you dividend of $50", "collect", 50),
    ("Get Out of Jail Free", "jail_card", None),
    ("Go back 3 spaces", "back", 3),
    ("Go to Jail. Go directly to Jail. Do not pass Go", "jail", None),
    ("Make general repairs on all your property: $25 per house, $100 per hotel", "repairs", (25, 100)),
    ("Speeding fine $15", "pay", 15),
    ("Take a trip to Reading Railroad", "move", 5),
    ("Advance to Boardwalk", "move", 39),
    ("You have been elected Chairman of the Board. Pay each player $50", "pay_each", 50),
    ("Your building loan matures. Collect $150", "collect", 150),
]

CHEST_CARDS = [
    ("Advance to Go (Collect $200)", "move", 0),
    ("Bank error in your favor. Collect $200", "collect", 200),
    ("Doctor's fee. Pay $50", "pay", 50),
    ("From sale of stock you get $50", "collect", 50),
    ("Get Out of Jail Free", "jail_card", None),
    ("Go to Jail. Go directly to Jail. Do not pass Go", "jail", None),
    ("Holiday fund matures. Receive $100", "collect", 100),
    ("Income tax refund. Collect $20", "collect", 20),
    ("It is your birthday. Collect $10 from every player", "collect_each", 10),
    ("Life insurance matures. Collect $100", "collect", 100),
    ("Hospital fees. Pay $100", "pay", 100),
    ("School fees. Pay $50", "pay", 50),
    ("Receive $25 consultancy fee", "collect", 25),
    ("You are assessed for street repairs: $40 per house, $115 per hotel", "repairs", (40, 115)),
    ("You have won second prize in a beauty contest. Collect $10", "collect", 10),
    ("You inherit $100", "collect", 100),
]


def group_members(group):
    return [i for i, s in enumerate(SQUARES) if s.get("group") == group]
