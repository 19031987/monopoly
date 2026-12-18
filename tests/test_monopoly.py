import io
import unittest
from contextlib import redirect_stdout

from monopoly import board, cli
from monopoly.ai import AIController
from monopoly.engine import Controller, Game, Player, Trade


class Scripted:
    """Stand-in for random.Random that returns scripted die values."""

    def __init__(self, dice):
        self.dice = list(dice)

    def randint(self, a, b):
        return self.dice.pop(0)

    def shuffle(self, x):
        pass


class Buyer(Controller):
    def wants_to_buy(self, game, player, idx):
        return True


def make(n=2, ctrl=Controller):
    players = [Player("P%d" % i, ctrl()) for i in range(n)]
    return Game(players, seed=1), players


def give(game, player, *idxs):
    for i in idxs:
        game.state[i].owner = player


class BoardTests(unittest.TestCase):
    def test_board_shape(self):
        self.assertEqual(len(board.SQUARES), 40)
        kinds = [s["kind"] for s in board.SQUARES]
        self.assertEqual(kinds.count("railroad"), 4)
        self.assertEqual(kinds.count("utility"), 2)
        self.assertEqual(kinds.count("property"), 22)
        self.assertEqual(kinds.count("chance"), 3)
        self.assertEqual(kinds.count("chest"), 3)
        self.assertEqual(len(board.CHANCE_CARDS), 16)
        self.assertEqual(len(board.CHEST_CARDS), 16)

    def test_known_prices(self):
        s = board.SQUARES
        self.assertEqual((s[1]["name"], s[1]["price"]), ("Mediterranean Avenue", 60))
        self.assertEqual((s[39]["name"], s[39]["price"], s[39]["rents"][5]), ("Boardwalk", 400, 2000))
        self.assertEqual(s[37]["rents"][0], 35)
        props = sum(x["price"] for x in s if x["kind"] == "property")
        self.assertEqual(props, 4590)

    def test_group_sizes(self):
        self.assertEqual(len(board.group_members("brown")), 2)
        self.assertEqual(len(board.group_members("darkblue")), 2)
        for g in ("lightblue", "pink", "orange", "red", "yellow", "green"):
            self.assertEqual(len(board.group_members(g)), 3)

class RentTests(unittest.TestCase):
    def test_monopoly_doubles_base_rent(self):
        g, (a, b) = make()
        give(g, a, 1)
        self.assertEqual(g.rent(1), 2)
        give(g, a, 3)
        self.assertEqual(g.rent(1), 4)

    def test_house_rents(self):
        g, (a, b) = make()
        give(g, a, 37, 39)
        g.state[37].houses = 3
        self.assertEqual(g.rent(37), 1100)
        g.state[37].houses = 5
        self.assertEqual(g.rent(37), 1500)

    def test_railroad_rent_scales(self):
        g, (a, b) = make()
        give(g, a, 5)
        self.assertEqual(g.rent(5), 25)
        give(g, a, 15, 25)
        self.assertEqual(g.rent(5), 100)
        give(g, a, 35)
        self.assertEqual(g.rent(5), 200)

    def test_utility_rent(self):
        g, (a, b) = make()
        give(g, a, 12)
        self.assertEqual(g.rent(12, 7), 28)
        give(g, a, 28)
        self.assertEqual(g.rent(12, 7), 70)

    def test_mortgaged_pays_no_rent(self):
        g, (a, b) = make()
        give(g, a, 5)
        g.state[5].mortgaged = True
        self.assertEqual(g.rent(5), 0)

    def test_landing_pays_rent(self):
        g, (a, b) = make()
        give(g, b, 39)
        g.rng = Scripted([4, 4])
        a.position = 31
        g.advance(a, 8)
        g.land(a)
        self.assertEqual(a.cash, 1500 - 50)
        self.assertEqual(b.cash, 1550)


class MovementTests(unittest.TestCase):
    def test_pass_go_salary(self):
        g, (a, b) = make()
        a.position = 38
        g.advance(a, 5)
        self.assertEqual(a.position, 3)
        self.assertEqual(a.cash, 1700)

    def test_income_and_luxury_tax(self):
        g, (a, b) = make()
        a.position = 4
        g.land(a)
        self.assertEqual(a.cash, 1300)
        a.position = 38
        g.land(a)
        self.assertEqual(a.cash, 1200)

    def test_go_to_jail_square(self):
        g, (a, b) = make()
        a.position = 30
        g.land(a)
        self.assertTrue(a.in_jail)
        self.assertEqual(a.position, 10)

    def test_three_doubles_goes_to_jail(self):
        g, (a, b) = make()
        g.rng = Scripted([1, 1, 1, 1, 2, 2])
        g.play_turn()
        self.assertTrue(a.in_jail)
        self.assertEqual(a.position, 10)
        self.assertEqual(g.current, 1)

    def test_doubles_roll_again(self):
        g, (a, b) = make()
        # doubles (3,3) -> square 6, roll again (1,2) -> square 9
        g.rng = Scripted([3, 3, 1, 2])
        g.play_turn()
        self.assertEqual(a.position, 9)
        self.assertEqual(g.current, 1)

    def test_jail_roll_doubles_leaves(self):
        g, (a, b) = make()
        g.send_to_jail(a)
        g.rng = Scripted([2, 2])
        g.play_turn()
        self.assertFalse(a.in_jail)
        self.assertEqual(a.position, 14)

    def test_jail_third_failure_pays_fine(self):
        g, (a, b) = make()
        g.send_to_jail(a)
        a.jail_turns = 2
        g.rng = Scripted([1, 2])
        g.play_turn()
        self.assertFalse(a.in_jail)
        self.assertEqual(a.position, 13)
        self.assertEqual(a.cash, 1450)

    def test_jail_stay_when_no_doubles(self):
        g, (a, b) = make()
        g.send_to_jail(a)
        g.rng = Scripted([1, 2])
        g.play_turn()
        self.assertTrue(a.in_jail)
        self.assertEqual(a.jail_turns, 1)
        self.assertEqual(a.position, 10)

    def test_jail_card_use(self):
        g, (a, b) = make()
        a.controller.jail_action = lambda game, p: "card"
        a.jail_cards = 1
        g._held.append(("chance", 7))
        g.send_to_jail(a)
        g.rng = Scripted([1, 2])
        g.play_turn()
        self.assertFalse(a.in_jail)
        self.assertEqual(a.jail_cards, 0)
        self.assertEqual(a.position, 13)


class CardTests(unittest.TestCase):
    def test_nearest_railroad_double_rent(self):
        g, (a, b) = make()
        give(g, b, 15)
        a.position = 7
        g.apply_card(a, "nearest_railroad", None)
        self.assertEqual(a.position, 15)
        self.assertEqual(a.cash, 1450)

    def test_nearest_utility_ten_times(self):
        g, (a, b) = make()
        give(g, b, 28)
        a.position = 22
        g.rng = Scripted([3, 4])
        g.apply_card(a, "nearest_utility", None)
        self.assertEqual(a.position, 28)
        self.assertEqual(a.cash, 1500 - 70)

    def test_repairs(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        g.state[1].houses = 2
        g.state[3].houses = 5
        g.apply_card(a, "repairs", (25, 100))
        self.assertEqual(a.cash, 1500 - 150)

    def test_pay_each_and_collect_each(self):
        g, ps = make(3)
        g.apply_card(ps[0], "pay_each", 50)
        self.assertEqual([p.cash for p in ps], [1400, 1550, 1550])
        g.apply_card(ps[0], "collect_each", 10)
        self.assertEqual(ps[0].cash, 1420)

    def test_go_back_three(self):
        g, (a, b) = make()
        a.position = 7
        g.apply_card(a, "back", 3)
        self.assertEqual(a.position, 4)
        self.assertEqual(a.cash, 1300)  # lands on income tax

    def test_move_card_passes_go(self):
        g, (a, b) = make()
        a.position = 36
        g.apply_card(a, "move", 5)
        self.assertEqual(a.cash, 1700)  # passed Go; unowned square goes to auction with no bids

    def test_jail_card_is_held_and_returned(self):
        g, (a, b) = make()
        g.chance_deck.remove(7)
        g.chance_deck.insert(0, 7)
        g.draw_card(a, "chance")
        self.assertEqual(a.jail_cards, 1)
        self.assertEqual(len(g.chance_deck), 15)
        g.return_jail_card(a)
        self.assertEqual(len(g.chance_deck), 16)

    def test_deck_cycles_all_cards(self):
        g, (a, b) = make()
        a.cash = 10 ** 6
        seen = set()
        for _ in range(15):
            before = list(g.chest_deck)
            seen.add(before[0])
            g.draw_card(a, "chest")
            a.position = 0
            a.in_jail = False
        self.assertEqual(len(seen), 15)


class BuildTests(unittest.TestCase):
    def test_cannot_build_without_monopoly(self):
        g, (a, b) = make()
        give(g, a, 1)
        self.assertFalse(g.build(a, 1))

    def test_even_build_rule(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        self.assertTrue(g.build(a, 1))
        self.assertFalse(g.build(a, 1))  # must build on 3 first
        self.assertTrue(g.build(a, 3))
        self.assertTrue(g.build(a, 1))
        self.assertEqual(a.cash, 1500 - 150)

    def test_hotel_and_supply(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        for _ in range(4):
            g.build(a, 1)
            g.build(a, 3)
        self.assertEqual(g.houses_left, 32 - 8)
        self.assertTrue(g.build(a, 1))
        self.assertEqual(g.state[1].houses, 5)
        self.assertEqual(g.hotels_left, 11)
        self.assertEqual(g.houses_left, 24 + 4)

    def test_house_shortage(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        g.houses_left = 0
        self.assertFalse(g.build(a, 1))

    def test_sell_must_be_even(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        g.build(a, 1)
        g.build(a, 3)
        g.build(a, 1)
        self.assertFalse(g.sell_building(a, 3))
        cash = a.cash
        self.assertTrue(g.sell_building(a, 1))
        self.assertEqual(a.cash, cash + 25)

    def test_no_build_on_mortgaged_group(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        g.mortgage(a, 3)
        self.assertFalse(g.build(a, 1))


class MortgageTests(unittest.TestCase):
    def test_mortgage_and_unmortgage(self):
        g, (a, b) = make()
        give(g, a, 39)
        self.assertTrue(g.mortgage(a, 39))
        self.assertEqual(a.cash, 1700)
        self.assertFalse(g.mortgage(a, 39))
        self.assertTrue(g.unmortgage(a, 39))
        self.assertEqual(a.cash, 1700 - 220)

    def test_cannot_mortgage_with_houses_in_group(self):
        g, (a, b) = make()
        give(g, a, 1, 3)
        g.build(a, 1)
        self.assertFalse(g.mortgage(a, 3))


class AuctionTests(unittest.TestCase):
    class Bidder(Controller):
        def __init__(self, limit):
            self.limit = limit

        def bid(self, game, player, idx, current):
            return current + 10 if current + 10 <= self.limit else 0

    def test_decline_triggers_auction_highest_wins(self):
        players = [Player("A", Controller()), Player("B", self.Bidder(100)), Player("C", self.Bidder(150))]
        g = Game(players, seed=1)
        players[0].position = 1
        g.land(players[0])  # A declines -> auction
        self.assertIs(g.state[1].owner, players[2])
        self.assertEqual(players[2].cash, 1500 - 100)

    def test_no_bids_leaves_unowned(self):
        g, (a, b) = make()
        a.position = 1
        g.land(a)
        self.assertIsNone(g.state[1].owner)

    def test_buy_when_wanted(self):
        g, (a, b) = make(ctrl=Buyer)
        a.position = 1
        g.land(a)
        self.assertIs(g.state[1].owner, a)
        self.assertEqual(a.cash, 1440)


class TradeTests(unittest.TestCase):
    class Yes(Controller):
        def respond_trade(self, game, player, trade):
            return True

    def test_trade_exchanges_assets(self):
        a, b = Player("A"), Player("B", self.Yes())
        g = Game([a, b], seed=1)
        give(g, a, 1)
        give(g, b, 3)
        t = Trade(a, b, give_props=[1], get_props=[3], give_cash=100, get_cards=0)
        self.assertTrue(g.propose_trade(t))
        self.assertIs(g.state[1].owner, b)
        self.assertIs(g.state[3].owner, a)
        self.assertEqual((a.cash, b.cash), (1400, 1600))

    def test_declined_trade_changes_nothing(self):
        g, (a, b) = make()
        give(g, a, 1)
        self.assertFalse(g.propose_trade(Trade(a, b, give_props=[1])))
        self.assertIs(g.state[1].owner, a)

    def test_invalid_trades_rejected(self):
        a, b = Player("A"), Player("B", self.Yes())
        g = Game([a, b], seed=1)
        give(g, b, 3)
        self.assertIsNotNone(g.trade_error(Trade(a, b, give_props=[3])))      # not owner
        self.assertIsNotNone(g.trade_error(Trade(a, b, give_cash=5000)))      # no cash
        give(g, a, 1)
        give(g, b, 3)
        g.state[3].houses = 1
        self.assertIsNotNone(g.trade_error(Trade(a, b, get_props=[3])))       # buildings

    def test_mortgaged_property_interest(self):
        a, b = Player("A"), Player("B", self.Yes())
        g = Game([a, b], seed=1)
        give(g, a, 39)
        g.mortgage(a, 39)
        cash = b.cash
        g.execute_trade(Trade(a, b, give_props=[39]))
        self.assertEqual(b.cash, cash - 20)
        self.assertTrue(g.state[39].mortgaged)

    def test_ai_accepts_generous_and_rejects_stingy(self):
        a, b = Player("A"), Player("B", AIController())
        g = Game([a, b], seed=1)
        give(g, b, 39)
        self.assertFalse(b.controller.respond_trade(g, b, Trade(a, b, get_props=[39], give_cash=100)))
        self.assertTrue(b.controller.respond_trade(g, b, Trade(a, b, get_props=[39], give_cash=1400)))


class BankruptcyTests(unittest.TestCase):
    def test_bankrupt_to_player_transfers_assets(self):
        g, ps = make(3)
        a, b, c = ps
        a.cash = 10
        give(g, a, 39, 37)
        a.jail_cards = 0
        g.pay(a, 5000, b)
        self.assertTrue(a.bankrupt)
        self.assertIs(g.state[39].owner, b)
        # a liquidated (mortgaged) everything: 1500 + 10 + 200 + 175 - 10% interest (20 + 18)
        self.assertEqual(b.cash, 1847)
        self.assertTrue(g.state[39].mortgaged)
        self.assertIsNone(g.winner)

    def test_forced_liquidation_avoids_bankruptcy(self):
        g, (a, b) = make()
        a.cash = 0
        give(g, a, 39, 37)
        self.assertTrue(g.pay(a, 300, b))
        self.assertFalse(a.bankrupt)
        self.assertTrue(g.state[39].mortgaged or g.state[37].mortgaged)

    def test_bankrupt_to_bank_auctions_properties_and_clears_buildings(self):
        g, (a, b) = make()
        a.cash = 0
        give(g, a, 1, 3)
        g.state[1].houses = 1
        g.houses_left -= 1
        g.state[3].houses = 1
        g.houses_left -= 1
        g.pay(a, 5000)
        self.assertTrue(a.bankrupt)
        self.assertEqual(g.houses_left, 32)
        self.assertEqual(g.state[1].houses, 0)

    def test_last_player_standing_wins(self):
        g, (a, b) = make()
        a.cash = 0
        g.pay(a, 100, b)
        self.assertIs(g.winner, b)


class SimulationTests(unittest.TestCase):
    def test_full_simulated_games_finish_and_conserve_invariants(self):
        for seed in range(1, 6):
            for n in (2, 4, 8):
                players = [Player("AI%d" % i, AIController()) for i in range(n)]
                g = Game(players, seed=seed)
                winner = g.play(max_turns=3000)
                self.assertIsNotNone(winner)
                self.assertFalse(winner.bankrupt)
                self.assertTrue(0 <= g.houses_left <= 32)
                self.assertTrue(0 <= g.hotels_left <= 12)
                for p in players:
                    self.assertGreaterEqual(p.cash, 0)
                built = sum(st.houses for st in g.state if st and st.houses < 5)
                self.assertEqual(32 - g.houses_left, built)

    def test_same_seed_is_reproducible(self):
        def run():
            ps = [Player("A", AIController()), Player("B", AIController())]
            g = Game(ps, seed=42)
            g.play(500)
            return g.turn_count, [p.cash for p in ps]
        self.assertEqual(run(), run())

    def test_player_count_validation(self):
        with self.assertRaises(ValueError):
            Game([Player("solo")])
        with self.assertRaises(ValueError):
            Game([Player(str(i)) for i in range(9)])

    def test_cli_simulate(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["--simulate", "--players", "3", "--seed", "5", "--quiet"])
        self.assertIn("Winner:", buf.getvalue())

    def test_ai_proposes_mutual_monopoly_swap(self):
        a = Player("A", AIController())
        b = Player("B", AIController())
        g = Game([a, b], seed=1)
        # A has Brown 1 + Light Blue 6; B has Brown 3 + Light Blue 8, 9
        give(g, a, 1, 6)
        give(g, b, 3, 8, 9)
        a.controller.manage(g, a)
        self.assertTrue(g.has_monopoly(a, "brown"))
        self.assertTrue(g.has_monopoly(b, "light_blue"))

    def test_ai_games_finish_decisively(self):
        for seed in range(10):
            ps = [Player("AI%d" % i, AIController(reserve=100 + 50 * (i % 3))) for i in range(4)]
            g = Game(ps, seed=seed)
            winner = g.play(max_turns=2000)
            self.assertLess(g.turn_count, 2000)
            self.assertEqual(len(g.active_players()), 1)
            self.assertIs(winner, g.active_players()[0])

    def test_human_controller_eof_graceful(self):
        def eof(_prompt=""):
            raise EOFError
        hc = cli.HumanController(input_fn=eof)
        g, (a, b) = make()
        a.controller = hc
        self.assertFalse(hc.wants_to_buy(g, a, 1))
        self.assertEqual(hc.bid(g, a, 1, 10), 0)
        self.assertEqual(hc.jail_action(g, a), "roll")
        hc.manage(g, a)
        self.assertFalse(hc.respond_trade(g, a, Trade(b, a, give_cash=100)))

    def test_interactive_game_completes_on_eof(self):
        def eof(_prompt=""):
            raise EOFError
        human = Player("Human", cli.HumanController(input_fn=eof))
        ai = Player("AI-1", AIController())
        g = Game([human, ai], seed=7)
        winner = g.play(max_turns=500)
        self.assertIsNotNone(winner)
        self.assertFalse(winner.bankrupt)

    def test_web_game_session_ai_finishes(self):
        from monopoly.web import GameSession
        sess = GameSession(n_players=2, n_ai=2, seed=7)
        sess.thread.join(timeout=10)
        snap = sess.snapshot()
        self.assertTrue(snap["finished"])
        self.assertIsNotNone(snap["winner"])
        self.assertEqual(len(snap["squares"]), 40)

    def test_cli_ai_validation(self):
        with self.assertRaises(SystemExit) as cm1:
            cli.main(["--players", "2", "--ai", "-1"])
        self.assertIn("--ai must be between 0 and --players", str(cm1.exception))
        with self.assertRaises(SystemExit) as cm2:
            cli.main(["--players", "2", "--ai", "5"])
        self.assertIn("--ai must be between 0 and --players", str(cm2.exception))


class WebTests(unittest.TestCase):
    def test_snapshot_lightblue_and_darkblue_colors(self):
        from monopoly.web import GROUP_COLORS, GameSession
        sess = GameSession(n_players=2, n_ai=2, seed=1)
        sess.thread.join(timeout=10)
        snap = sess.snapshot()
        by_idx = {sq["index"]: sq for sq in snap["squares"]}
        self.assertEqual(by_idx[6]["group"], "lightblue")
        self.assertEqual(by_idx[6]["color"], GROUP_COLORS["lightblue"])
        self.assertTrue(by_idx[6]["color"])
        self.assertEqual(by_idx[39]["group"], "darkblue")
        self.assertEqual(by_idx[39]["color"], GROUP_COLORS["darkblue"])
        self.assertTrue(by_idx[39]["color"])

    def test_session_stop_unblocks_waiting_controller(self):
        import time
        from monopoly.web import GameSession
        sess = GameSession(n_players=2, n_ai=1, seed=1)
        deadline = time.time() + 5.0
        while time.time() < deadline:
            with sess.lock:
                if sess.reply_event is not None:
                    break
            time.sleep(0.01)
        self.assertIsNotNone(sess.reply_event)
        sess.stop()
        sess.thread.join(timeout=5)
        self.assertFalse(sess.thread.is_alive())
        self.assertTrue(sess.snapshot()["finished"])

    def test_web_trade_with_jail_cards(self):
        import threading
        import time
        from monopoly.web import GameSession, WebController

        class AcceptTrade(Controller):
            def respond_trade(self, game, player, trade):
                return True

        sess = GameSession(n_players=2, n_ai=2, seed=1)
        sess.thread.join(timeout=10)
        sess.stopped = False

        a = Player("You", WebController(sess))
        b = Player("Partner", AcceptTrade())
        a.jail_cards = 2
        b.jail_cards = 1
        g = Game([a, b], seed=1)

        t = threading.Thread(target=a.controller.manage, args=(g, a), daemon=True)
        t.start()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            with sess.lock:
                if sess.reply_event is not None:
                    break
            time.sleep(0.01)

        self.assertTrue(sess.submit_action({
            "action": "trade",
            "trade": {
                "partner": "Partner",
                "give_props": [],
                "get_props": [],
                "give_cash": 0,
                "get_cash": 0,
                "give_cards": 1,
                "get_cards": 0,
            },
        }))

        deadline = time.time() + 5.0
        while time.time() < deadline:
            with sess.lock:
                if sess.reply_event is not None:
                    break
            time.sleep(0.01)
        self.assertTrue(sess.submit_action({"action": "done"}))
        t.join(timeout=5)
        self.assertEqual(a.jail_cards, 1)
        self.assertEqual(b.jail_cards, 2)

    def test_http_400_validation(self):
        import http.client
        import json
        import socket
        import threading
        from http.server import ThreadingHTTPServer
        from monopoly.web import MonopolyHandler

        server = ThreadingHTTPServer(("127.0.0.1", 0), MonopolyHandler)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            # 1. Malformed JSON
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/new", body=b"{bad", headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 400)
            self.assertEqual(json.loads(resp.read())["error"], "invalid JSON")
            conn.close()

            # 2. Non-dict JSON
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/new", body=b"[1, 2, 3]", headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 400)
            resp.read()
            conn.close()

            # 3. Negative Content-Length via raw socket
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(
                    b"POST /api/new HTTP/1.1\r\n"
                    b"Host: localhost\r\n"
                    b"Content-Length: -5\r\n"
                    b"Connection: close\r\n\r\n"
                )
                raw = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                self.assertIn(b"400", raw.split(b"\r\n", 1)[0])

            # 4. Invalid /api/new params
            for bad_body in (
                {"players": 1, "ai": 0},
                {"players": 9, "ai": 0},
                {"players": "abc", "ai": 0},
                {"players": 4, "ai": 5},
                {"players": 4, "ai": -1},
                {"players": 4, "ai": 3, "seed": "not_int"},
            ):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/api/new",
                    body=json.dumps(bad_body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 400, f"Expected 400 for {bad_body}")
                resp.read()
                conn.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
