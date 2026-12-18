"""Command line interface for Monopoly.

Examples:
    python3 -m monopoly --players 3 --ai 2          # 1 human + 2 AI
    python3 -m monopoly --simulate --players 4 --seed 7
"""
import argparse
import sys

from . import board
from .board import SQUARES
from .ai import AIController
from .engine import Controller, Game, Player, Trade


def describe(game, idx):
    sq, st = SQUARES[idx], game.state[idx]
    s = "%2d %-24s" % (idx, sq["name"])
    if st:
        s += " $%-4d" % sq["price"]
        if st.owner:
            s += " owner=%s" % st.owner.name
            if st.mortgaged:
                s += " [mortgaged]"
            if st.houses:
                s += " [%s]" % ("hotel" if st.houses == 5 else "%d houses" % st.houses)
    return s


def show_player(game, p):
    print("%s: $%d, square %d (%s)%s%s, net worth $%d" % (
        p.name, p.cash, p.position, SQUARES[p.position]["name"],
        ", IN JAIL" if p.in_jail else "",
        ", %d jail card(s)" % p.jail_cards if p.jail_cards else "",
        game.net_worth(p)))
    for i in game.owned_by(p):
        print("   " + describe(game, i))


class HumanController(Controller):
    def __init__(self, input_fn=input):
        self.ask = input_fn

    def _yn(self, prompt):
        try:
            return self.ask(prompt + " [y/n] ").strip().lower().startswith("y")
        except EOFError:
            return False

    def _int(self, prompt, default=0):
        try:
            return int(self.ask(prompt).strip())
        except (ValueError, EOFError):
            return default

    def wants_to_buy(self, game, player, idx):
        return self._yn("Buy %s for $%d (you have $%d)?" % (SQUARES[idx]["name"],
                                                          SQUARES[idx]["price"], player.cash))

    def bid(self, game, player, idx, current_bid):
        b = self._int("%s: bid on %s (current $%d, you have $%d, 0 to pass): " % (
            player.name, SQUARES[idx]["name"], current_bid, player.cash))
        return b if current_bid < b <= player.cash else 0

    def jail_action(self, game, player):
        opts = "(p)ay $50, (r)oll" + (", (c)ard" if player.jail_cards else "")
        try:
            a = self.ask("%s is in jail: %s? " % (player.name, opts)).strip().lower()
        except EOFError:
            return "roll"
        return {"p": "pay", "c": "card"}.get(a[:1], "roll")

    def raise_funds(self, game, player, needed):
        print("%s must raise $%d (cash $%d). Sell buildings/mortgage; 'd' when done "
              "(you will go bankrupt if still short)." % (player.name, needed, player.cash))
        self.manage(game, player, forced=needed)

    def respond_trade(self, game, player, trade):
        print("\nTrade offer to %s from %s:" % (player.name, trade.proposer.name))
        print("  you receive: %s, $%d, %d card(s)" % (
            [SQUARES[i]["name"] for i in trade.give_props], trade.give_cash, trade.give_cards))
        print("  you give:    %s, $%d, %d card(s)" % (
            [SQUARES[i]["name"] for i in trade.get_props], trade.get_cash, trade.get_cards))
        return self._yn("Accept?")

    def _pick_prop(self, game, player, cond, prompt):
        cands = [i for i in game.owned_by(player) if cond(i)]
        if not cands:
            print("  (none available)")
            return None
        for i in cands:
            print("   " + describe(game, i))
        n = self._int(prompt + " square number: ", -1)
        return n if n in cands else None

    def manage(self, game, player, forced=None):
        while True:
            if forced is not None and player.cash >= forced:
                return
            try:
                c = self.ask("[%s $%d] (b)uild (s)ell (m)ortgage (u)nmortgage (t)rade "
                             "(i)nfo (d)one: " % (player.name, player.cash)).strip().lower()[:1]
            except EOFError:
                return
            if c in ("d", ""):
                return
            if c == "i":
                for p in game.active_players():
                    show_player(game, p)
            elif c == "b" and forced is None:
                i = self._pick_prop(game, player, lambda k: game.can_build(player, k), "Build on")
                if i is not None:
                    game.build(player, i)
            elif c == "s":
                i = self._pick_prop(game, player, lambda k: game.can_sell_building(player, k), "Sell on")
                if i is not None:
                    game.sell_building(player, i)
            elif c == "m":
                i = self._pick_prop(game, player, lambda k: game.can_mortgage(player, k), "Mortgage")
                if i is not None:
                    game.mortgage(player, i)
            elif c == "u" and forced is None:
                i = self._pick_prop(game, player, lambda k: game.state[k].mortgaged, "Unmortgage")
                if i is not None and not game.unmortgage(player, i):
                    print("  cannot afford")
            elif c == "t" and forced is None:
                self._trade(game, player)

    def _trade(self, game, player):
        others = [p for p in game.active_players() if p is not player]
        for n, o in enumerate(others):
            print("  %d: %s" % (n, o.name))
        n = self._int("Trade with #: ", -1)
        if not 0 <= n < len(others):
            return
        o = others[n]
        parse = lambda s: [int(x) for x in s.replace(",", " ").split() if x.isdigit()]
        try:
            give_s = self.ask("Squares you give (numbers): ")
            get_s = self.ask("Squares you get (numbers): ")
        except EOFError:
            return
        t = Trade(player, o,
                  give_props=parse(give_s),
                  get_props=parse(get_s),
                  give_cash=self._int("Cash you give: "), get_cash=self._int("Cash you get: "),
                  give_cards=self._int("Jail cards you give: "), get_cards=self._int("Jail cards you get: "))
        err = game.trade_error(t)
        if err:
            print("  invalid trade: " + err)
        elif game.propose_trade(t):
            print("  trade done")
        else:
            print("  trade not completed")


def build_game(args, output):
    n = args.players
    if not 2 <= n <= 8:
        raise SystemExit("--players must be between 2 and 8")
    if not args.simulate and not 0 <= args.ai <= n:
        raise SystemExit("--ai must be between 0 and --players")
    n_ai = n if args.simulate else args.ai
    players = []
    for k in range(n):
        if k < n - n_ai:
            try:
                name = input("Name for player %d: " % (k + 1)).strip() or "Player%d" % (k + 1)
            except EOFError:
                name = "Player%d" % (k + 1)
            players.append(Player(name, HumanController()))
        else:
            players.append(Player("AI-%d" % (k + 1), AIController(reserve=100 + 50 * (k % 3))))
    return Game(players, seed=args.seed, output=output)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="monopoly", description="Play Monopoly in the terminal.")
    ap.add_argument("--players", type=int, default=4, help="number of players (2-8)")
    ap.add_argument("--ai", type=int, default=3, help="how many of the players are AI")
    ap.add_argument("--seed", type=int, default=None, help="random seed for reproducible games")
    ap.add_argument("--simulate", action="store_true", help="all players AI, non-interactive")
    ap.add_argument("--max-turns", type=int, default=2000, help="turn cap (richest wins at cap)")
    ap.add_argument("--quiet", action="store_true", help="only print the summary")
    args = ap.parse_args(argv)
    out = None if args.quiet else print
    game = build_game(args, out)
    winner = game.play(args.max_turns)
    print("\n=== Game over after %d turns ===" % game.turn_count)
    for p in game.players:
        print("%-8s %s  net worth $%d" % (p.name, "BANKRUPT" if p.bankrupt else "active  ",
                                         game.net_worth(p) if not p.bankrupt else 0))
    print("Winner: %s" % winner.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
