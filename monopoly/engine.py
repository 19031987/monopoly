"""Monopoly rules engine (no I/O besides an optional output callback).

Decisions are delegated to a ``Controller`` object per player so the same
engine drives human CLI play, AI players and unit tests.
"""
import random

from . import board
from .board import (SQUARES, PROPERTY, RAILROAD, UTILITY, TAX, CHANCE, CHEST,
                    GO_TO_JAIL, JAIL, GO_SALARY, JAIL_FINE)


class Controller:
    """Decision interface. Subclasses override what they need."""

    def wants_to_buy(self, game, player, idx):
        return False

    def bid(self, game, player, idx, current_bid):
        """Return a bid strictly greater than current_bid, or 0 to pass."""
        return 0

    def manage(self, game, player):
        """Called at the start and end of the player's turn (build, mortgage, trade)."""

    def jail_action(self, game, player):
        """Return 'pay', 'card' or 'roll'."""
        return "roll"

    def raise_funds(self, game, player, needed):
        game.auto_raise_funds(player, needed)

    def respond_trade(self, game, player, trade):
        return False


class Player:
    def __init__(self, name, controller=None):
        self.name = name
        self.controller = controller or Controller()
        self.cash = board.STARTING_CASH
        self.position = 0
        self.in_jail = False
        self.jail_turns = 0
        self.jail_cards = 0
        self.bankrupt = False

    def __repr__(self):
        return "Player(%s, $%d)" % (self.name, self.cash)


class PropState:
    __slots__ = ("owner", "houses", "mortgaged")

    def __init__(self):
        self.owner = None
        self.houses = 0  # 5 == hotel
        self.mortgaged = False


class Trade:
    """Proposal from ``proposer`` to ``partner``."""

    def __init__(self, proposer, partner, give_props=(), get_props=(),
                 give_cash=0, get_cash=0, give_cards=0, get_cards=0):
        self.proposer, self.partner = proposer, partner
        self.give_props, self.get_props = list(give_props), list(get_props)
        self.give_cash, self.get_cash = give_cash, get_cash
        self.give_cards, self.get_cards = give_cards, get_cards


class Game:
    def __init__(self, players, seed=None, output=None):
        if not 2 <= len(players) <= 8:
            raise ValueError("Monopoly needs 2-8 players")
        self.players = list(players)
        self.rng = random.Random(seed)
        self.output = output
        self.state = [PropState() if s["kind"] in (PROPERTY, RAILROAD, UTILITY) else None
                      for s in SQUARES]
        self.houses_left = board.TOTAL_HOUSES
        self.hotels_left = board.TOTAL_HOTELS
        self.chance_deck = list(range(len(board.CHANCE_CARDS)))
        self.chest_deck = list(range(len(board.CHEST_CARDS)))
        self.rng.shuffle(self.chance_deck)
        self.rng.shuffle(self.chest_deck)
        self.current = 0
        self.turn_count = 0
        self.last_roll = (0, 0)
        self.winner = None
        self._held = []  # (deck, card) Get Out of Jail Free cards held by players

    # ---- utilities -------------------------------------------------
    def say(self, msg):
        if self.output:
            self.output(msg)

    def roll(self):
        self.last_roll = (self.rng.randint(1, 6), self.rng.randint(1, 6))
        return self.last_roll

    def active_players(self):
        return [p for p in self.players if not p.bankrupt]

    def owned_by(self, player):
        return [i for i, st in enumerate(self.state) if st and st.owner is player]

    def group_owned_by(self, player, group):
        return [i for i in board.group_members(group) if self.state[i].owner is player]

    def has_monopoly(self, player, group):
        if group in ("railroad", "utility"):
            return False  # no building; handled by counts
        members = board.group_members(group)
        return all(self.state[i].owner is player for i in members)

    def net_worth(self, player):
        total = player.cash
        for i in self.owned_by(player):
            st = self.state[i]
            total += SQUARES[i]["price"] // 2 if st.mortgaged else SQUARES[i]["price"]
            total += st.houses * SQUARES[i].get("house_cost", 0)
        return total

    # ---- money -----------------------------------------------------
    def pay(self, player, amount, creditor=None):
        """Charge player; returns False if they went bankrupt."""
        if amount <= 0:
            return True
        if player.cash < amount:
            player.controller.raise_funds(self, player, amount)
        if player.cash < amount:
            self.declare_bankruptcy(player, creditor)
            return False
        player.cash -= amount
        if creditor is not None:
            creditor.cash += amount
        return True

    def liquidation_value(self, player):
        v = player.cash
        for i in self.owned_by(player):
            st = self.state[i]
            v += st.houses * SQUARES[i].get("house_cost", 0) // 2
            if not st.mortgaged:
                v += SQUARES[i]["price"] // 2
        return v

    def auto_raise_funds(self, player, needed):
        """Sell buildings and mortgage properties until cash >= needed."""
        while player.cash < needed:
            sellable = [i for i in self.owned_by(player) if self.can_sell_building(player, i)]
            if sellable:
                # sell from the most expensive group first
                i = max(sellable, key=lambda k: (SQUARES[k]["house_cost"], self.state[k].houses))
                self.sell_building(player, i)
                continue
            mortgageable = [i for i in self.owned_by(player) if self.can_mortgage(player, i)]
            if not mortgageable:
                return
            self.mortgage(player, min(mortgageable, key=lambda k: SQUARES[k]["price"]))

    def declare_bankruptcy(self, player, creditor=None):
        self.say("%s is bankrupt!" % player.name)
        # buildings are liquidated to the bank
        for i in self.owned_by(player):
            st = self.state[i]
            if st.houses:
                player.cash += st.houses * SQUARES[i]["house_cost"] // 2
                if st.houses == 5:
                    self.hotels_left += 1
                else:
                    self.houses_left += st.houses
                st.houses = 0
        freed = []
        for i in self.owned_by(player):
            st = self.state[i]
            if creditor is not None:
                st.owner = creditor
                if st.mortgaged:  # creditor pays 10% interest if able
                    fee = min(creditor.cash, (SQUARES[i]["price"] // 2 + 9) // 10)
                    creditor.cash -= fee
            else:
                st.owner, st.mortgaged = None, False
                freed.append(i)
        if creditor is not None:
            creditor.cash += player.cash
            creditor.jail_cards += player.jail_cards
        else:
            for _ in range(player.jail_cards):
                self.return_jail_card(player)
        player.cash = 0
        player.jail_cards = 0
        player.bankrupt = True
        player.in_jail = False
        for i in freed:
            self.auction(i)
        self._check_winner()

    def _check_winner(self):
        alive = self.active_players()
        if len(alive) == 1:
            self.winner = alive[0]

    # ---- buying / auctions ------------------------------------------
    def buy(self, player, idx):
        price = SQUARES[idx]["price"]
        st = self.state[idx]
        if st.owner is not None or player.cash < price:
            return False
        player.cash -= price
        st.owner = player
        self.say("%s buys %s for $%d" % (player.name, SQUARES[idx]["name"], price))
        return True

    def auction(self, idx):
        name = SQUARES[idx]["name"]
        self.say("Auction for %s" % name)
        bidders = [p for p in self.active_players()]
        high, winner = 0, None
        # start with the current player to give a stable order
        start = self.current if self.current < len(self.players) else 0
        order = sorted(bidders, key=lambda p: (self.players.index(p) - start) % len(self.players))
        while len(order) > 1 or (order and winner is None):
            raised = False
            for p in list(order):
                if p is winner:
                    continue
                b = p.controller.bid(self, p, idx, high)
                if b > high and b <= p.cash:
                    high, winner, raised = b, p, True
                    self.say("  %s bids $%d" % (p.name, b))
                else:
                    order.remove(p)
            if not raised:
                break
        if winner is not None:
            winner.cash -= high
            self.state[idx].owner = winner
            self.say("%s wins %s for $%d" % (winner.name, name, high))
        else:
            self.say("No bids; %s stays with the bank" % name)
        return winner

    # ---- rent ------------------------------------------------------
    def rent(self, idx, dice_total=None, multiplier_card=False):
        sq, st = SQUARES[idx], self.state[idx]
        if st is None or st.owner is None or st.mortgaged:
            return 0
        owner = st.owner
        if sq["kind"] == RAILROAD:
            n = len(self.group_owned_by(owner, "railroad"))
            r = 25 * 2 ** (n - 1)
            return r * 2 if multiplier_card else r
        if sq["kind"] == UTILITY:
            if dice_total is None:
                dice_total = sum(self.last_roll)
            n = len(self.group_owned_by(owner, "utility"))
            mult = 10 if (multiplier_card or n == 2) else 4
            return mult * dice_total
        if st.houses:
            return sq["rents"][st.houses]
        base = sq["rents"][0]
        return base * 2 if self.has_monopoly(owner, sq["group"]) else base

    # ---- building / mortgage ---------------------------------------
    def _group_states(self, idx):
        return [self.state[i] for i in board.group_members(SQUARES[idx]["group"])]

    def can_build(self, player, idx):
        sq, st = SQUARES[idx], self.state[idx]
        if sq["kind"] != PROPERTY or st.owner is not player:
            return False
        if not self.has_monopoly(player, sq["group"]):
            return False
        group = self._group_states(idx)
        if any(g.mortgaged for g in group):
            return False
        if st.houses >= 5 or st.houses != min(g.houses for g in group):
            return False
        if player.cash < sq["house_cost"]:
            return False
        if st.houses == 4:
            return self.hotels_left > 0
        return self.houses_left > 0

    def build(self, player, idx):
        if not self.can_build(player, idx):
            return False
        st = self.state[idx]
        player.cash -= SQUARES[idx]["house_cost"]
        if st.houses == 4:
            self.hotels_left -= 1
            self.houses_left += 4
        else:
            self.houses_left -= 1
        st.houses += 1
        self.say("%s builds on %s (%s)" % (player.name, SQUARES[idx]["name"],
                                          "hotel" if st.houses == 5 else "%d house(s)" % st.houses))
        return True

    def can_sell_building(self, player, idx):
        sq, st = SQUARES[idx], self.state[idx]
        if sq["kind"] != PROPERTY or st.owner is not player or st.houses == 0:
            return False
        if st.houses != max(g.houses for g in self._group_states(idx)):
            return False
        if st.houses == 5 and self.houses_left < 4:
            return False
        return True

    def _remove_building(self, idx):
        st = self.state[idx]
        if st.houses == 5:
            self.hotels_left += 1
            self.houses_left -= 4
            # hotel breaks down to 4 houses when sold (or all removed on bankruptcy)
        else:
            self.houses_left += 1
        st.houses -= 1

    def sell_building(self, player, idx):
        if not self.can_sell_building(player, idx):
            return False
        self._remove_building(idx)
        player.cash += SQUARES[idx]["house_cost"] // 2
        self.say("%s sells a building on %s" % (player.name, SQUARES[idx]["name"]))
        return True

    def can_mortgage(self, player, idx):
        st = self.state[idx]
        if st is None or st.owner is not player or st.mortgaged:
            return False
        if SQUARES[idx]["kind"] == PROPERTY:
            if any(g.houses for g in self._group_states(idx)):
                return False
        return True

    def mortgage(self, player, idx):
        if not self.can_mortgage(player, idx):
            return False
        self.state[idx].mortgaged = True
        player.cash += SQUARES[idx]["price"] // 2
        self.say("%s mortgages %s" % (player.name, SQUARES[idx]["name"]))
        return True

    def unmortgage_cost(self, idx):
        half = SQUARES[idx]["price"] // 2
        return -(-half * 11 // 10)  # mortgage value + 10%, rounded up (integer math)

    def unmortgage(self, player, idx):
        st = self.state[idx]
        if st is None or st.owner is not player or not st.mortgaged:
            return False
        cost = self.unmortgage_cost(idx)
        if player.cash < cost:
            return False
        player.cash -= cost
        st.mortgaged = False
        self.say("%s unmortgages %s" % (player.name, SQUARES[idx]["name"]))
        return True

    # ---- trading ---------------------------------------------------
    def trade_error(self, t):
        """Return None if valid, otherwise a reason string."""
        a, b = t.proposer, t.partner
        if a is b or a.bankrupt or b.bankrupt:
            return "invalid parties"
        for idxs, owner in ((t.give_props, a), (t.get_props, b)):
            for i in idxs:
                st = self.state[i]
                if st is None or st.owner is not owner:
                    return "%s does not own %s" % (owner.name, SQUARES[i]["name"])
                if SQUARES[i]["kind"] == PROPERTY and any(g.houses for g in self._group_states(i)):
                    return "buildings must be sold before trading %s" % SQUARES[i]["name"]
        if min(t.give_cash, t.get_cash, t.give_cards, t.get_cards) < 0:
            return "negative amounts"
        if a.cash < t.give_cash or b.cash < t.get_cash:
            return "insufficient cash"
        if a.jail_cards < t.give_cards or b.jail_cards < t.get_cards:
            return "insufficient cards"
        # interest on mortgaged properties received
        fee_a = sum((SQUARES[i]["price"] // 2 + 9) // 10 for i in t.get_props if self.state[i].mortgaged)
        fee_b = sum((SQUARES[i]["price"] // 2 + 9) // 10 for i in t.give_props if self.state[i].mortgaged)
        if a.cash - t.give_cash + t.get_cash < fee_a or b.cash - t.get_cash + t.give_cash < fee_b:
            return "cannot afford mortgage interest"
        return None

    def execute_trade(self, t):
        err = self.trade_error(t)
        if err:
            return False
        a, b = t.proposer, t.partner
        a.cash += t.get_cash - t.give_cash
        b.cash += t.give_cash - t.get_cash
        a.jail_cards += t.get_cards - t.give_cards
        b.jail_cards += t.give_cards - t.get_cards
        for i in t.give_props:
            self._transfer(i, a, b)
        for i in t.get_props:
            self._transfer(i, b, a)
        self.say("Trade completed between %s and %s" % (a.name, b.name))
        return True

    def _transfer(self, idx, old, new):
        st = self.state[idx]
        st.owner = new
        if st.mortgaged:
            new.cash -= (SQUARES[idx]["price"] // 2 + 9) // 10

    def propose_trade(self, t):
        if self.trade_error(t):
            return False
        if t.partner.controller.respond_trade(self, t.partner, t):
            return self.execute_trade(t)
        self.say("%s declines the trade" % t.partner.name)
        return False

    # ---- movement / landing ----------------------------------------
    def send_to_jail(self, player):
        player.position = JAIL
        player.in_jail = True
        player.jail_turns = 0
        self.say("%s goes to Jail" % player.name)

    def move_to(self, player, target, collect=True):
        if target < player.position and collect:
            player.cash += GO_SALARY
            self.say("%s passes Go and collects $%d" % (player.name, GO_SALARY))
        player.position = target

    def advance(self, player, steps):
        target = (player.position + steps) % 40
        if player.position + steps >= 40:
            player.cash += GO_SALARY
            self.say("%s passes Go and collects $%d" % (player.name, GO_SALARY))
        player.position = target

    def land(self, player, card_mult=False, dice_total=None):
        """Resolve the square the player stands on."""
        idx = player.position
        sq = SQUARES[idx]
        kind = sq["kind"]
        self.say("%s lands on %s" % (player.name, sq["name"]))
        if kind in (PROPERTY, RAILROAD, UTILITY):
            st = self.state[idx]
            if st.owner is None:
                if player.cash >= sq["price"] and player.controller.wants_to_buy(self, player, idx):
                    self.buy(player, idx)
                else:
                    self.auction(idx)
            elif st.owner is not player:
                r = self.rent(idx, dice_total if dice_total is not None else sum(self.last_roll),
                              card_mult)
                if r:
                    self.say("%s pays $%d rent to %s" % (player.name, r, st.owner.name))
                    self.pay(player, r, st.owner)
        elif kind == TAX:
            self.say("%s pays $%d tax" % (player.name, sq["amount"]))
            self.pay(player, sq["amount"])
        elif idx == GO_TO_JAIL:
            self.send_to_jail(player)
        elif kind == CHANCE:
            self.draw_card(player, "chance")
        elif kind == CHEST:
            self.draw_card(player, "chest")

    def draw_card(self, player, which):
        deck = self.chance_deck if which == "chance" else self.chest_deck
        cards = board.CHANCE_CARDS if which == "chance" else board.CHEST_CARDS
        n = deck.pop(0)
        text, action, arg = cards[n]
        self.say("%s draws: %s" % (player.name, text))
        if action == "jail_card":
            player.jail_cards += 1  # card is held by player, not in deck
            self._held.append((which, n))
            return
        deck.append(n)
        self.apply_card(player, action, arg)

    def apply_card(self, player, action, arg):
        if action == "move":
            self.move_to(player, arg)
            self.land(player)
        elif action == "nearest_railroad":
            t = next(i for i in [(player.position + k) % 40 for k in range(1, 41)]
                     if SQUARES[i]["kind"] == RAILROAD)
            self.move_to(player, t)
            self.land(player, card_mult=True)
        elif action == "nearest_utility":
            t = next(i for i in [(player.position + k) % 40 for k in range(1, 41)]
                     if SQUARES[i]["kind"] == UTILITY)
            self.move_to(player, t)
            if self.state[t].owner is not None and self.state[t].owner is not player:
                # card rule: roll again and pay 10x
                total = sum(self.roll())
                self.land(player, card_mult=True, dice_total=total)
            else:
                self.land(player)
        elif action == "collect":
            player.cash += arg
        elif action == "pay":
            self.pay(player, arg)
        elif action == "back":
            player.position = (player.position - arg) % 40
            self.land(player)
        elif action == "jail":
            self.send_to_jail(player)
        elif action == "repairs":
            hc, hotc = arg
            cost = 0
            for i in self.owned_by(player):
                h = self.state[i].houses
                cost += hotc if h == 5 else h * hc
            self.pay(player, cost)
        elif action == "pay_each":
            for o in self.active_players():
                if o is not player and not player.bankrupt:
                    self.pay(player, arg, o)
        elif action == "collect_each":
            for o in self.active_players():
                if o is not player:
                    self.pay(o, arg, player)

    def return_jail_card(self, player):
        player.jail_cards -= 1
        which, n = self._held.pop(0)
        (self.chance_deck if which == "chance" else self.chest_deck).append(n)

    # ---- turn loop -------------------------------------------------
    def _release_from_jail(self, player):
        player.in_jail = False
        player.jail_turns = 0

    def play_turn(self):
        p = self.players[self.current]
        if p.bankrupt or self.winner:
            return
        self.turn_count += 1
        self.say("--- %s's turn (cash $%d) ---" % (p.name, p.cash))
        p.controller.manage(self, p)
        doubles = 0
        while not p.bankrupt:
            move_allowed_extra = True
            if p.in_jail:
                action = p.controller.jail_action(self, p)
                if action == "card" and p.jail_cards > 0:
                    self.return_jail_card(p)
                    self._release_from_jail(p)
                    self.say("%s uses a Get Out of Jail Free card" % p.name)
                elif action == "pay" and p.cash >= JAIL_FINE:
                    self.pay(p, JAIL_FINE)
                    self._release_from_jail(p)
                    self.say("%s pays $%d to leave jail" % (p.name, JAIL_FINE))
            d1, d2 = self.roll()
            self.say("%s rolls %d + %d" % (p.name, d1, d2))
            if p.in_jail:
                if d1 == d2:
                    self._release_from_jail(p)
                    self.say("%s rolled doubles and leaves jail" % p.name)
                    move_allowed_extra = False
                else:
                    p.jail_turns += 1
                    if p.jail_turns < 3:
                        break
                    # third failed attempt: must pay fine
                    if p.jail_cards > 0:
                        self.return_jail_card(p)
                    elif not self.pay(p, JAIL_FINE):
                        break
                    self._release_from_jail(p)
                    move_allowed_extra = False
            elif d1 == d2:
                doubles += 1
                if doubles == 3:
                    self.say("%s rolled three doubles!" % p.name)
                    self.send_to_jail(p)
                    break
            self.advance(p, d1 + d2)
            self.land(p, dice_total=d1 + d2)
            if p.bankrupt or p.in_jail or d1 != d2 or not move_allowed_extra:
                break
        if not p.bankrupt:
            p.controller.manage(self, p)
        self._next_player()

    def _next_player(self):
        if self.winner:
            return
        for _ in range(len(self.players)):
            self.current = (self.current + 1) % len(self.players)
            if not self.players[self.current].bankrupt:
                return

    def play(self, max_turns=5000):
        """Run until one player remains or max_turns; returns the winner
        (richest player by net worth if the turn cap is reached)."""
        while not self.winner and self.turn_count < max_turns:
            self.play_turn()
        if not self.winner:
            self.winner = max(self.active_players(), key=self.net_worth)
            self.say("Turn limit reached; richest player wins")
        return self.winner
