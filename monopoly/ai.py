"""Computer-controlled players."""
from . import board
from .board import SQUARES, PROPERTY
from .engine import Controller, Trade


class AIController(Controller):
    def __init__(self, reserve=150):
        self.reserve = reserve

    # -- helpers --
    def _completes_set(self, game, player, idx, extra_owned=()):
        sq = SQUARES[idx]
        if sq["kind"] != PROPERTY:
            return False
        members = board.group_members(sq["group"])
        extra = set(extra_owned)
        return all(game.state[i].owner is player or i in extra for i in members if i != idx)

    def _group_count(self, game, player, group):
        return sum(1 for i in board.group_members(group) if game.state[i].owner is player)

    def _opponent_one_away(self, game, player, idx):
        sq = SQUARES[idx]
        if sq["kind"] != PROPERTY:
            return False
        members = board.group_members(sq["group"])
        for p in game.active_players():
            if p is player:
                continue
            if all(game.state[i].owner is p for i in members if i != idx):
                return True
        return False

    def _value(self, game, player, idx, extra_owned=()):
        sq = SQUARES[idx]
        v = float(sq["price"])
        if sq["kind"] == PROPERTY:
            if self._completes_set(game, player, idx, extra_owned):
                v *= 2.3
            elif self._group_count(game, player, sq["group"]) > 0:
                v *= 1.35
        elif sq["kind"] == board.RAILROAD:
            cnt = self._group_count(game, player, "railroad")
            v *= 1.1 + 0.25 * cnt
        else:
            v *= 1.1
        if game.state[idx].mortgaged:
            v -= sq["price"] * 0.45
        return v

    def _tradeable_props(self, game, player):
        res = []
        for i in game.owned_by(player):
            sq = SQUARES[i]
            if sq["kind"] == PROPERTY:
                if game.has_monopoly(player, sq["group"]):
                    continue
                if any(game.state[j].houses for j in board.group_members(sq["group"])):
                    continue
            res.append(i)
        return res

    # -- decisions --
    def wants_to_buy(self, game, player, idx):
        price = SQUARES[idx]["price"]
        if player.cash < price:
            return False
        if self._completes_set(game, player, idx) or self._opponent_one_away(game, player, idx):
            return True
        unowned = sum(1 for st in game.state if st and st.owner is None)
        res = min(self.reserve, 50) if unowned > 8 else self.reserve
        return player.cash - price >= res

    def bid(self, game, player, idx, current_bid):
        val = self._value(game, player, idx)
        if self._opponent_one_away(game, player, idx):
            val = max(val, SQUARES[idx]["price"] * 1.5)
        limit = min(player.cash - 20, int(val))
        if current_bid >= limit:
            return 0
        nxt = current_bid + 10
        return nxt if nxt <= limit else limit

    def jail_action(self, game, player):
        if player.jail_cards:
            return "card"
        unowned = sum(1 for st in game.state if st and st.owner is None)
        if player.cash > 300 and unowned > 6:
            return "pay"
        return "roll"

    def manage(self, game, player):
        # 1. Unmortgage monopolies first, then other properties
        for i in game.owned_by(player):
            st = game.state[i]
            if st.mortgaged and SQUARES[i]["kind"] == PROPERTY and game.has_monopoly(player, SQUARES[i]["group"]):
                if player.cash - game.unmortgage_cost(i) >= self.reserve:
                    game.unmortgage(player, i)
        for i in game.owned_by(player):
            if game.state[i].mortgaged and player.cash - game.unmortgage_cost(i) >= self.reserve + 100:
                game.unmortgage(player, i)
        # 2. Propose trades to complete monopolies
        self._try_trade(game, player)
        # 3. Build evenly, cheapest first
        while True:
            options = [i for i in game.owned_by(player)
                       if game.can_build(player, i)
                       and player.cash - SQUARES[i]["house_cost"] >= self.reserve]
            if not options:
                break
            game.build(player, min(options, key=lambda k: (game.state[k].houses, SQUARES[k]["price"])))

    def _try_trade(self, game, player):
        groups = sorted(set(s["group"] for s in SQUARES if s["kind"] == PROPERTY))
        tradeable = self._tradeable_props(game, player)
        for group in groups:
            members = board.group_members(group)
            mine = [i for i in members if game.state[i].owner is player]
            missing = [i for i in members if game.state[i].owner is not player]
            if len(missing) != 1 or not mine:
                continue
            get_idx = missing[0]
            partner = game.state[get_idx].owner
            if partner is None or partner.bankrupt:
                continue
            if any(game.state[j].houses for j in members):
                continue

            # Try property-for-property swap first (especially mutual monopoly swaps)
            partner_groups = [
                g for g in groups
                if g != group and len([m for m in board.group_members(g) if game.state[m].owner is partner]) >= 1
            ]
            candidates = []
            for give_idx in tradeable:
                if SQUARES[give_idx]["group"] == group:
                    continue
                completes_partner = (
                    SQUARES[give_idx]["kind"] == PROPERTY
                    and SQUARES[give_idx]["group"] in partner_groups
                    and self._completes_set(game, partner, give_idx)
                )
                candidates.append((0 if completes_partner else 1, give_idx))
            candidates.sort()

            for _, give_idx in candidates[:4]:
                diff = SQUARES[get_idx]["price"] - SQUARES[give_idx]["price"]
                give_cash = max(0, min(player.cash - self.reserve, int(diff * 1.2) + 50))
                get_cash = max(0, min(partner.cash - 100, int(-diff * 0.8))) if diff < -40 else 0
                t = Trade(player, partner, give_props=[give_idx], get_props=[get_idx],
                          give_cash=give_cash, get_cash=get_cash)
                if not game.trade_error(t) and game.propose_trade(t):
                    return

            # Fallback: cash-only offer to buy the missing property
            offer = int(SQUARES[get_idx]["price"] * 2.3)
            if player.cash - offer >= self.reserve:
                t = Trade(player, partner, get_props=[get_idx], give_cash=offer)
                if not game.trade_error(t) and game.propose_trade(t):
                    return

    def respond_trade(self, game, player, trade):
        # trade.partner is `player`: they receive proposer's give_*, give up get_*
        if any(SQUARES[i]["kind"] == PROPERTY and game.has_monopoly(player, SQUARES[i]["group"])
               for i in trade.get_props):
            return False

        gain = trade.give_cash + sum(self._value(game, player, i, trade.give_props) for i in trade.give_props)
        gain += 50 * trade.give_cards

        player_completes = any(
            self._completes_set(game, player, i, trade.give_props) for i in trade.give_props
        )

        loss = trade.get_cash + 50 * trade.get_cards
        for i in trade.get_props:
            sq = SQUARES[i]
            loss += sq["price"]
            if sq["kind"] == PROPERTY:
                members = board.group_members(sq["group"])
                others = [j for j in members if j != i]
                after = set(trade.give_props) | {j for j in others if game.state[j].owner is trade.proposer}
                if all(j in after for j in others):
                    # Proposer completes a monopoly; penalize less if we also get a monopoly
                    loss += sq["price"] * (0.2 if player_completes else 0.9)
                if any(game.state[j].owner is player for j in others):
                    loss += sq["price"] * 0.4
        return gain >= loss * 1.05 and player.cash + trade.give_cash - trade.get_cash >= 0
