"""Computer-controlled players."""
from . import board
from .board import SQUARES, PROPERTY
from .engine import Controller, Trade


class AIController(Controller):
    def __init__(self, reserve=150):
        self.reserve = reserve

    # -- helpers --
    def _completes_set(self, game, player, idx):
        sq = SQUARES[idx]
        if sq["kind"] != PROPERTY:
            return False
        members = board.group_members(sq["group"])
        return all(game.state[i].owner is player for i in members if i != idx)

    def _value(self, game, player, idx):
        v = SQUARES[idx]["price"]
        if self._completes_set(game, player, idx):
            v *= 2
        elif SQUARES[idx]["kind"] != PROPERTY:
            v *= 1.1
        return v

    # -- decisions --
    def wants_to_buy(self, game, player, idx):
        price = SQUARES[idx]["price"]
        if self._completes_set(game, player, idx):
            return True
        return player.cash - price >= self.reserve

    def bid(self, game, player, idx, current_bid):
        limit = min(player.cash - 20, int(self._value(game, player, idx) * 0.9))
        nxt = current_bid + 10
        return nxt if nxt <= limit else 0

    def jail_action(self, game, player):
        if player.jail_cards:
            return "card"
        unowned = sum(1 for st in game.state if st and st.owner is None)
        if player.cash > 400 and unowned > 8:
            return "pay"
        return "roll"

    def manage(self, game, player):
        # unmortgage when comfortable
        for i in game.owned_by(player):
            if game.state[i].mortgaged and player.cash - game.unmortgage_cost(i) >= self.reserve + 100:
                game.unmortgage(player, i)
        # build evenly, cheapest first
        while True:
            options = [i for i in game.owned_by(player)
                       if game.can_build(player, i)
                       and player.cash - SQUARES[i]["house_cost"] >= self.reserve]
            if not options:
                break
            game.build(player, min(options, key=lambda k: (game.state[k].houses, SQUARES[k]["price"])))
        self._try_trade(game, player)

    def _try_trade(self, game, player):
        if player.cash < 300:
            return
        for group in set(s["group"] for s in SQUARES if s["kind"] == PROPERTY):
            members = board.group_members(group)
            mine = [i for i in members if game.state[i].owner is player]
            missing = [i for i in members if game.state[i].owner is not player]
            if len(missing) != 1 or not mine:
                continue
            idx = missing[0]
            owner = game.state[idx].owner
            if owner is None or owner.bankrupt:
                continue
            offer = int(SQUARES[idx]["price"] * 2)
            if player.cash - offer < self.reserve:
                continue
            trade = Trade(player, owner, get_props=[idx], give_cash=offer)
            if game.propose_trade(trade):
                return

    def respond_trade(self, game, player, trade):
        # trade.partner is `player`: they receive proposer's give_*, give up get_*
        gain = trade.give_cash + sum(self._value(game, player, i) for i in trade.give_props)
        gain += 50 * trade.give_cards
        loss = trade.get_cash + 50 * trade.get_cards
        for i in trade.get_props:
            loss += SQUARES[i]["price"]
            if SQUARES[i]["kind"] == PROPERTY:
                members = board.group_members(SQUARES[i]["group"])
                others = [j for j in members if j != i]
                # does the proposer end up with a full set?
                after = set(trade.give_props) | {j for j in others if game.state[j].owner is trade.proposer}
                if all(j in after or j in trade.give_props for j in others):
                    loss += SQUARES[i]["price"] * 1.0
                if any(game.state[j].owner is player for j in others):
                    loss += SQUARES[i]["price"] * 0.5
        return gain >= loss * 1.1 and player.cash + trade.give_cash - trade.get_cash >= 0
