"""Web UI and HTTP server for Monopoly (Python stdlib only)."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import urllib.parse
import uuid

from . import board
from .ai import AIController
from .board import SQUARES, PROPERTY
from .engine import Controller, Game, Player, Trade

GROUP_COLORS = {
    "brown": "#8b4513",
    "lightblue": "#87ceeb",
    "pink": "#d81b60",
    "orange": "#ef6c00",
    "red": "#d32f2f",
    "yellow": "#fbc02d",
    "green": "#2e7d32",
    "darkblue": "#1565c0",
    "railroad": "#37474f",
    "utility": "#546e7a",
}

PLAYER_COLORS = ["#e53935", "#1e88e5", "#43a047", "#fb8c00", "#8e24aa", "#00897b", "#6d4c41", "#3949ab"]


class WebController(Controller):
    """Bridges synchronous engine callbacks to async web API requests."""

    def __init__(self, session):
        self.session = session

    def _ask(self, prompt_type, message, extra=None):
        ev = threading.Event()
        with self.session.lock:
            if self.session.stopped:
                raise SystemExit("Game stopped")
            self.session.pending = {
                "type": prompt_type,
                "message": message,
                **(extra or {}),
            }
            self.session.reply_event = ev
            self.session.reply_data = None
        ev.wait()
        with self.session.lock:
            if self.session.stopped:
                raise SystemExit("Game stopped")
            return self.session.reply_data

    def wants_to_buy(self, game, player, idx):
        sq = SQUARES[idx]
        res = self._ask(
            "buy",
            f"Buy {sq['name']} for ${sq['price']}? (Cash: ${player.cash})",
            {"square": idx, "price": sq["price"], "name": sq["name"]},
        )
        return bool(res and res.get("buy"))

    def bid(self, game, player, idx, current_bid):
        sq = SQUARES[idx]
        res = self._ask(
            "bid",
            f"Auction for {sq['name']} (current bid ${current_bid}, your cash ${player.cash})",
            {"square": idx, "current_bid": current_bid, "name": sq["name"], "max_bid": player.cash},
        )
        try:
            amount = int((res or {}).get("amount", 0))
        except (TypeError, ValueError):
            amount = 0
        return amount if current_bid < amount <= player.cash else 0

    def jail_action(self, game, player):
        res = self._ask(
            "jail",
            f"{player.name} is in Jail (turn {player.jail_turns + 1}). Choose action:",
            {"can_pay": player.cash >= board.JAIL_FINE, "has_card": player.jail_cards > 0},
        )
        act = (res or {}).get("choice", "roll")
        return act if act in ("pay", "card", "roll") else "roll"

    def raise_funds(self, game, player, needed):
        self.manage(game, player, forced=needed)

    def respond_trade(self, game, player, trade):
        res = self._ask(
            "trade_offer",
            f"Trade offer from {trade.proposer.name}",
            {
                "from": trade.proposer.name,
                "give_props": [SQUARES[i]["name"] for i in trade.give_props],
                "get_props": [SQUARES[i]["name"] for i in trade.get_props],
                "give_cash": trade.give_cash,
                "get_cash": trade.get_cash,
                "give_cards": trade.give_cards,
                "get_cards": trade.get_cards,
            },
        )
        return bool(res and res.get("accept"))

    def manage(self, game, player, forced=None):
        while True:
            if forced is not None and player.cash >= forced:
                return
            buildable = [i for i in game.owned_by(player) if game.can_build(player, i)]
            sellable = [i for i in game.owned_by(player) if game.can_sell_building(player, i)]
            mortgageable = [i for i in game.owned_by(player) if game.can_mortgage(player, i)]
            unmortgageable = [
                i for i in game.owned_by(player)
                if game.state[i].mortgaged and player.cash >= game.unmortgage_cost(i)
            ]
            if forced is None and not (buildable or sellable or mortgageable or unmortgageable):
                # Still let player trade or end turn if they own anything or want to inspect
                pass
            msg = (
                f"Raise ${forced} (cash ${player.cash}) or end to go bankrupt"
                if forced is not None
                else f"{player.name}'s turn management (cash ${player.cash})"
            )
            res = self._ask(
                "manage",
                msg,
                {
                    "player": player.name,
                    "forced": forced,
                    "buildable": buildable,
                    "sellable": sellable,
                    "mortgageable": mortgageable,
                    "unmortgageable": unmortgageable,
                },
            )
            if not isinstance(res, dict):
                return
            act = res.get("action", "done")
            raw_idx = res.get("square")
            sq_idx = None
            if raw_idx is not None and not isinstance(raw_idx, bool):
                try:
                    sq_idx = int(raw_idx)
                except (TypeError, ValueError):
                    sq_idx = None
                if sq_idx is not None and not (0 <= sq_idx < len(SQUARES)):
                    sq_idx = None
            if act == "done":
                return
            elif act == "build" and forced is None and sq_idx is not None:
                game.build(player, sq_idx)
            elif act == "sell" and sq_idx is not None:
                game.sell_building(player, sq_idx)
            elif act == "mortgage" and sq_idx is not None:
                game.mortgage(player, sq_idx)
            elif act == "unmortgage" and forced is None and sq_idx is not None:
                game.unmortgage(player, sq_idx)
            elif act == "trade" and forced is None:
                td = res.get("trade")
                if isinstance(td, dict):
                    partner_name = td.get("partner")
                    partner = next(
                        (p for p in game.active_players() if p is not player and p.name == partner_name),
                        None,
                    )
                    if partner:
                        try:
                            give_props = [int(x) for x in (td.get("give_props") or [])]
                            get_props = [int(x) for x in (td.get("get_props") or [])]
                            give_cash = int(td.get("give_cash", 0) or 0)
                            get_cash = int(td.get("get_cash", 0) or 0)
                            give_cards = int(td.get("give_cards", 0) or 0)
                            get_cards = int(td.get("get_cards", 0) or 0)
                        except (TypeError, ValueError):
                            game.say("Invalid trade parameters")
                        else:
                            t = Trade(
                                player,
                                partner,
                                give_props=give_props,
                                get_props=get_props,
                                give_cash=give_cash,
                                get_cash=get_cash,
                                give_cards=give_cards,
                                get_cards=get_cards,
                            )
                            err = game.trade_error(t)
                            if err:
                                game.say(f"Invalid trade: {err}")
                            else:
                                game.propose_trade(t)


class GameSession:
    def __init__(self, n_players=4, n_ai=3, seed=None, human_name="You"):
        self.id = uuid.uuid4().hex[:12]
        self.lock = threading.Lock()
        self.logs = []
        self.pending = None
        self.reply_event = None
        self.reply_data = None
        self.stopped = False
        self.finished = False

        n_players = max(2, min(8, int(n_players)))
        n_ai = max(0, min(n_players, int(n_ai)))
        players = []
        for k in range(n_players):
            if k < n_players - n_ai:
                name = human_name if k == 0 else f"Player-{k + 1}"
                players.append(Player(name, WebController(self)))
            else:
                players.append(Player(f"AI-{k + 1}", AIController(reserve=100 + 50 * (k % 3))))

        self.game = Game(players, seed=seed, output=self._log)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _log(self, msg):
        with self.lock:
            self.logs.append(msg)
            if len(self.logs) > 200:
                self.logs = self.logs[-200:]

    def _run(self):
        try:
            self.game.play(max_turns=2000)
        except SystemExit:
            pass
        finally:
            with self.lock:
                self.finished = True
                self.pending = None

    def submit_action(self, payload):
        with self.lock:
            if self.reply_event is not None:
                self.reply_data = payload
                self.pending = None
                ev = self.reply_event
                self.reply_event = None
                ev.set()
                return True
            return False

    def stop(self):
        with self.lock:
            self.stopped = True
            self.pending = None
            if self.reply_event is not None:
                ev = self.reply_event
                self.reply_event = None
                ev.set()

    def snapshot(self):
        with self.lock:
            g = self.game
            squares = []
            for idx, sq in enumerate(SQUARES):
                st = g.state[idx]
                squares.append({
                    "index": idx,
                    "name": sq["name"],
                    "kind": sq["kind"],
                    "group": sq.get("group"),
                    "color": GROUP_COLORS.get(sq.get("group"), ""),
                    "price": sq.get("price"),
                    "house_cost": sq.get("house_cost"),
                    "owner": st.owner.name if (st and st.owner) else None,
                    "owner_idx": g.players.index(st.owner) if (st and st.owner) else None,
                    "houses": st.houses if st else 0,
                    "mortgaged": st.mortgaged if st else False,
                })
            players = []
            for idx, p in enumerate(g.players):
                players.append({
                    "index": idx,
                    "name": p.name,
                    "color": PLAYER_COLORS[idx % len(PLAYER_COLORS)],
                    "cash": p.cash,
                    "position": p.position,
                    "in_jail": p.in_jail,
                    "jail_cards": p.jail_cards,
                    "bankrupt": p.bankrupt,
                    "net_worth": 0 if p.bankrupt else g.net_worth(p),
                    "is_human": isinstance(p.controller, WebController),
                })
            return {
                "game_id": self.id,
                "turn_count": g.turn_count,
                "last_roll": list(g.last_roll),
                "houses_left": g.houses_left,
                "hotels_left": g.hotels_left,
                "finished": self.finished,
                "winner": g.winner.name if g.winner else None,
                "pending": self.pending,
                "logs": list(self.logs[-60:]),
                "squares": squares,
                "players": players,
            }


SESSIONS = {}
SESSIONS_LOCK = threading.Lock()


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Monopoly — Standard Edition</title>
<style>
  :root {
    --bg: #0f172a;
    --panel: #1e293b;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #22c55e;
    --board-bg: #cde6d0;
    --cell-bg: #f8fafc;
    --cell-text: #0f172a;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    display: flex;
    flex-direction: column;
    min-height: 100vh;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    justify-content: space-between;
    padding: 10px 18px;
    background: var(--panel);
    border-bottom: 1px solid var(--border);
  }
  header h1 { margin: 0; font-size: 1.15rem; letter-spacing: 0.03em; }
  .controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 0.85rem; }
  .controls label { display: flex; align-items: center; gap: 4px; color: var(--muted); }
  .controls input, .controls select {
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 4px 8px; font-size: 0.85rem;
  }
  button {
    background: #2563eb; color: #fff; border: none; border-radius: 6px;
    padding: 6px 12px; font-weight: 600; cursor: pointer; font-size: 0.85rem;
  }
  button:hover { filter: brightness(1.1); }
  button.secondary { background: #475569; }
  button.success { background: #16a34a; }
  button.danger { background: #dc2626; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }

  .layout {
    display: grid;
    grid-template-columns: minmax(620px, 760px) 1fr;
    gap: 14px;
    padding: 14px;
    flex: 1;
  }
  @media (max-width: 1050px) {
    .layout { grid-template-columns: 1fr; }
  }

  .board {
    display: grid;
    grid-template-columns: repeat(11, minmax(0, 1fr));
    grid-template-rows: repeat(11, minmax(52px, 1fr));
    gap: 2px;
    background: #1e293b;
    border: 3px solid #334155;
    border-radius: 8px;
    aspect-ratio: 1 / 1;
    width: 100%;
  }
  .sq {
    background: var(--cell-bg);
    color: var(--cell-text);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 2px;
    font-size: 0.62rem;
    line-height: 1.1;
    overflow: hidden;
    position: relative;
    border-radius: 2px;
  }
  .sq.mortgaged { opacity: 0.55; background: #cbd5e1; }
  .sq-bar {
    height: 9px;
    width: 100%;
    border-radius: 2px 2px 0 0;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    font-weight: 700;
    font-size: 0.58rem;
  }
  .sq-name { font-weight: 600; text-align: center; word-break: break-word; }
  .sq-meta { display: flex; justify-content: space-between; align-items: center; font-size: 0.58rem; color: #334155; }
  .owner-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; border: 1px solid #0003; }
  .tokens { display: flex; flex-wrap: wrap; gap: 2px; justify-content: center; }
  .token {
    width: 10px; height: 10px; border-radius: 50%; border: 1.5px solid #fff;
    box-shadow: 0 0 2px #000;
  }

  .center-panel {
    grid-column: 2 / 11;
    grid-row: 2 / 11;
    background: var(--board-bg);
    color: #0f172a;
    border-radius: 6px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    overflow: hidden;
  }
  .center-title {
    display: flex; justify-content: space-between; align-items: center;
    border-bottom: 2px solid #0f172a22; padding-bottom: 6px;
  }
  .center-title h2 { margin: 0; font-size: 1.2rem; letter-spacing: 0.08em; }
  .action-box {
    background: #ffffffdd;
    border: 1px solid #94a3b8;
    border-radius: 8px;
    padding: 10px;
    font-size: 0.88rem;
  }
  .action-buttons { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .log-box {
    flex: 1;
    background: #0f172a;
    color: #e2e8f0;
    border-radius: 6px;
    padding: 8px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.75rem;
    overflow-y: auto;
    line-height: 1.4;
  }

  .sidebar {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
  }
  .card h3 { margin: 0 0 8px 0; font-size: 0.95rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
  .player-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 6px 8px;
    border-radius: 6px;
    background: #0f172a88;
    margin-bottom: 6px;
    font-size: 0.85rem;
  }
  .player-row.bankrupt { opacity: 0.45; text-decoration: line-through; }
  .prop-list { font-size: 0.78rem; color: var(--muted); max-height: 280px; overflow-y: auto; }
  .prop-item { display: flex; justify-content: space-between; padding: 3px 0; border-bottom: 1px solid #33415566; }
  .manage-grid { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .manage-select { padding: 4px; border-radius: 4px; border: 1px solid #64748b; font-size: 0.8rem; }
</style>
</head>
<body>
<header>
  <h1>MONOPOLY</h1>
  <div class="controls">
    <label>Name <input id="humanName" value="You" size="8"></label>
    <label>Players
      <select id="numPlayers">
        <option value="2">2</option>
        <option value="3">3</option>
        <option value="4" selected>4</option>
        <option value="5">5</option>
        <option value="6">6</option>
        <option value="7">7</option>
        <option value="8">8</option>
      </select>
    </label>
    <label>Mode
      <select id="gameMode">
        <option value="human" selected>1 Human + AI</option>
        <option value="ai">All AI (Simulate)</option>
      </select>
    </label>
    <label>Seed <input id="seedInput" placeholder="random" size="6"></label>
    <button id="newGameBtn" class="success">New Game</button>
  </div>
</header>

<div class="layout">
  <div class="board" id="board">
    <div class="center-panel">
      <div class="center-title">
        <h2>MONOPOLY</h2>
        <span id="turnBadge">Turn 0</span>
      </div>
      <div class="action-box" id="actionBox">Click <strong>New Game</strong> to start playing.</div>
      <div class="log-box" id="logBox"></div>
    </div>
  </div>

  <div class="sidebar">
    <div class="card">
      <h3>Players</h3>
      <div id="playersList"></div>
    </div>
    <div class="card">
      <h3>Bank &amp; Owned Properties</h3>
      <div id="bankInfo" style="font-size:0.82rem;color:var(--muted);margin-bottom:6px;"></div>
      <div class="prop-list" id="propList"></div>
    </div>
  </div>
</div>

<script>
let gameId = null;
let pollTimer = null;
let lastActionKey = null;
let lastBoardKey = null;

function gridPos(idx) {
  if (idx <= 10) return { row: 11, col: 11 - idx };
  if (idx <= 20) return { row: 11 - (idx - 10), col: 1 };
  if (idx <= 30) return { row: 1, col: 1 + (idx - 20) };
  return { row: 1 + (idx - 30), col: 11 };
}

async function startNewGame() {
  const players = parseInt(document.getElementById("numPlayers").value, 10);
  const mode = document.getElementById("gameMode").value;
  const ai = mode === "ai" ? players : players - 1;
  const seedRaw = document.getElementById("seedInput").value.trim();
  const seed = seedRaw === "" ? null : parseInt(seedRaw, 10);
  const human_name = document.getElementById("humanName").value.trim() || "You";

  const resp = await fetch("/api/new", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ players, ai, seed, human_name }),
  });
  const data = await resp.json();
  gameId = data.game_id;
  lastActionKey = null;
  lastBoardKey = null;
  render(data.state);
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(fetchState, 450);
}

async function fetchState() {
  if (!gameId) return;
  const resp = await fetch("/api/state?game_id=" + encodeURIComponent(gameId));
  if (!resp.ok) return;
  const state = await resp.json();
  render(state);
  if (state.finished && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

async function sendAction(payload) {
  if (!gameId) return;
  await fetch("/api/action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ game_id: gameId, ...payload }),
  });
  await fetchState();
}

function render(state) {
  const boardKey = JSON.stringify({
    t: state.turn_count,
    r: state.last_roll,
    f: state.finished,
    h: state.houses_left,
    ho: state.hotels_left,
    l: state.logs.length,
    p: state.players.map(p => [p.cash, p.position, p.in_jail, p.bankrupt, p.jail_cards]),
    o: state.squares.map(s => [s.owner_idx, s.houses, s.mortgaged]),
  });

  if (boardKey !== lastBoardKey) {
    lastBoardKey = boardKey;
    document.getElementById("turnBadge").textContent =
      `Turn ${state.turn_count} | Dice: ${state.last_roll[0]}+${state.last_roll[1]}`;

    const boardEl = document.getElementById("board");
    boardEl.querySelectorAll(".sq").forEach(el => el.remove());

  for (const sq of state.squares) {
    const cell = document.createElement("div");
    cell.className = "sq" + (sq.mortgaged ? " mortgaged" : "");
    const pos = gridPos(sq.index);
    cell.style.gridRow = pos.row;
    cell.style.gridColumn = pos.col;

    if (sq.color) {
      const bar = document.createElement("div");
      bar.className = "sq-bar";
      bar.style.background = sq.color;
      if (sq.houses > 0) bar.textContent = sq.houses === 5 ? "H" : String(sq.houses);
      cell.appendChild(bar);
    }

    const name = document.createElement("div");
    name.className = "sq-name";
    name.textContent = sq.name;
    cell.appendChild(name);

    const tokens = document.createElement("div");
    tokens.className = "tokens";
    for (const p of state.players) {
      if (!p.bankrupt && p.position === sq.index) {
        const t = document.createElement("span");
        t.className = "token";
        t.style.background = p.color;
        t.title = p.name;
        tokens.appendChild(t);
      }
    }
    cell.appendChild(tokens);

    const meta = document.createElement("div");
    meta.className = "sq-meta";
    const priceSpan = document.createElement("span");
    priceSpan.textContent = sq.price ? "$" + sq.price : "";
    meta.appendChild(priceSpan);
    if (sq.owner_idx !== null) {
      const dot = document.createElement("span");
      dot.className = "owner-dot";
      dot.style.background = state.players[sq.owner_idx].color;
      dot.title = "Owner: " + sq.owner;
      meta.appendChild(dot);
    }
    cell.appendChild(meta);
    boardEl.appendChild(cell);
  }

  // Players list
  const pList = document.getElementById("playersList");
  pList.innerHTML = "";
  for (const p of state.players) {
    const row = document.createElement("div");
    row.className = "player-row" + (p.bankrupt ? " bankrupt" : "");
    const left = document.createElement("span");
    left.innerHTML = `<span class="owner-dot" style="background:${p.color};margin-right:6px;"></span>`;
    left.appendChild(document.createTextNode(p.name + (p.in_jail ? " (Jail)" : "")));
    const right = document.createElement("span");
    right.textContent = p.bankrupt ? "BANKRUPT" : `$${p.cash} (NW $${p.net_worth})`;
    row.appendChild(left);
    row.appendChild(right);
    pList.appendChild(row);
  }

  // Bank & Properties
  document.getElementById("bankInfo").textContent =
    `Houses left: ${state.houses_left} | Hotels left: ${state.hotels_left}`;
  const propList = document.getElementById("propList");
  propList.innerHTML = "";
  for (const sq of state.squares) {
    if (!sq.owner) continue;
    const item = document.createElement("div");
    item.className = "prop-item";
    const left = document.createElement("span");
    left.textContent = `${sq.index}. ${sq.name}`;
    const right = document.createElement("span");
    const status = sq.mortgaged ? " [M]" : (sq.houses ? (sq.houses === 5 ? " [Hotel]" : ` [${sq.houses}H]`) : "");
    right.textContent = sq.owner + status;
      item.appendChild(left);
      item.appendChild(right);
      propList.appendChild(item);
    }

    // Logs
    const logEl = document.getElementById("logBox");
    logEl.textContent = state.logs.join("\n");
    logEl.scrollTop = logEl.scrollHeight;
  }

  // Action box (only rebuild when finished/winner/pending changes)
  const actionKey = JSON.stringify({ finished: state.finished, winner: state.winner, pending: state.pending });
  if (actionKey === lastActionKey) return;
  lastActionKey = actionKey;

  const box = document.getElementById("actionBox");
  box.innerHTML = "";
  if (state.finished) {
    const msg = document.createElement("div");
    msg.innerHTML = `<strong>Game Over!</strong> Winner: `;
    msg.appendChild(document.createTextNode(state.winner || "None"));
    box.appendChild(msg);
  } else if (!state.pending) {
    box.textContent = "AI players are taking their turns...";
  } else {
    const p = state.pending;
    const msg = document.createElement("div");
    msg.textContent = p.message;
    box.appendChild(msg);
    const btns = document.createElement("div");
    btns.className = "action-buttons";

    if (p.type === "buy") {
      const b1 = document.createElement("button");
      b1.className = "success"; b1.textContent = "Buy";
      b1.onclick = () => sendAction({ buy: true });
      const b2 = document.createElement("button");
      b2.className = "secondary"; b2.textContent = "Auction";
      b2.onclick = () => sendAction({ buy: false });
      btns.append(b1, b2);
    } else if (p.type === "bid") {
      const inp = document.createElement("input");
      inp.type = "number"; inp.min = p.current_bid + 1; inp.max = p.max_bid;
      inp.value = Math.min(p.max_bid, p.current_bid + 10);
      inp.style.width = "90px";
      const b1 = document.createElement("button");
      b1.className = "success"; b1.textContent = "Place Bid";
      b1.onclick = () => sendAction({ amount: parseInt(inp.value, 10) || 0 });
      const b2 = document.createElement("button");
      b2.className = "secondary"; b2.textContent = "Pass";
      b2.onclick = () => sendAction({ amount: 0 });
      btns.append(inp, b1, b2);
    } else if (p.type === "jail") {
      const bRoll = document.createElement("button");
      bRoll.textContent = "Roll Doubles";
      bRoll.onclick = () => sendAction({ choice: "roll" });
      btns.appendChild(bRoll);
      if (p.can_pay) {
        const bPay = document.createElement("button");
        bPay.className = "success"; bPay.textContent = "Pay $50";
        bPay.onclick = () => sendAction({ choice: "pay" });
        btns.appendChild(bPay);
      }
      if (p.has_card) {
        const bCard = document.createElement("button");
        bCard.className = "success"; bCard.textContent = "Use Jail Card";
        bCard.onclick = () => sendAction({ choice: "card" });
        btns.appendChild(bCard);
      }
    } else if (p.type === "trade_offer") {
      const det = document.createElement("div");
      det.style.fontSize = "0.8rem";
      const giveCards = p.give_cards ? ` + ${p.give_cards} jail card(s)` : "";
      const getCards = p.get_cards ? ` + ${p.get_cards} jail card(s)` : "";
      det.textContent = `Receive: ${p.give_props.join(", ") || "none"} + $${p.give_cash}${giveCards} | Give: ${p.get_props.join(", ") || "none"} + $${p.get_cash}${getCards}`;
      box.appendChild(det);
      const b1 = document.createElement("button");
      b1.className = "success"; b1.textContent = "Accept";
      b1.onclick = () => sendAction({ accept: true });
      const b2 = document.createElement("button");
      b2.className = "danger"; b2.textContent = "Decline";
      b2.onclick = () => sendAction({ accept: false });
      btns.append(b1, b2);
    } else if (p.type === "manage") {
      const addAct = (label, actName, list, cls) => {
        if (!list || !list.length) return;
        const sel = document.createElement("select");
        sel.className = "manage-select";
        for (const idx of list) {
          const opt = document.createElement("option");
          opt.value = idx;
          opt.textContent = `${idx}: ${state.squares[idx].name}`;
          sel.appendChild(opt);
        }
        const btn = document.createElement("button");
        btn.className = cls || "";
        btn.textContent = label;
        btn.onclick = () => sendAction({ action: actName, square: parseInt(sel.value, 10) });
        btns.append(sel, btn);
      };
      if (p.forced === null) {
        addAct("Build", "build", p.buildable, "success");
        addAct("Unmortgage", "unmortgage", p.unmortgageable, "");
      }
      addAct("Sell Bldg", "sell", p.sellable, "secondary");
      addAct("Mortgage", "mortgage", p.mortgageable, "secondary");
      const done = document.createElement("button");
      done.textContent = p.forced !== null ? "Done / Bankrupt" : "End Turn";
      done.onclick = () => sendAction({ action: "done" });
      btns.appendChild(done);

      if (p.forced === null) {
        const others = state.players.filter(pl => !pl.bankrupt && pl.name !== p.player);
        if (others.length) {
          const tradeWrap = document.createElement("div");
          tradeWrap.style.cssText = "margin-top:8px;padding-top:6px;border-top:1px solid #cbd5e1;font-size:0.78rem;";
          const title = document.createElement("div");
          title.innerHTML = "<strong>Propose Trade</strong>";
          tradeWrap.appendChild(title);

          const row1 = document.createElement("div");
          row1.style.cssText = "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:4px;";
          const partnerSel = document.createElement("select");
          partnerSel.className = "manage-select";
          for (const pl of others) {
            const opt = document.createElement("option");
            opt.value = pl.name;
            opt.textContent = `${pl.name} ($${pl.cash})`;
            partnerSel.appendChild(opt);
          }

          const givePropsSel = document.createElement("select");
          givePropsSel.multiple = true;
          givePropsSel.size = 3;
          givePropsSel.className = "manage-select";
          for (const sq of state.squares) {
            if (sq.owner === p.player) {
              const opt = document.createElement("option");
              opt.value = sq.index;
              opt.textContent = `${sq.index}: ${sq.name}`;
              givePropsSel.appendChild(opt);
            }
          }

          const getPropsSel = document.createElement("select");
          getPropsSel.multiple = true;
          getPropsSel.size = 3;
          getPropsSel.className = "manage-select";
          const refreshGetProps = () => {
            getPropsSel.innerHTML = "";
            for (const sq of state.squares) {
              if (sq.owner === partnerSel.value) {
                const opt = document.createElement("option");
                opt.value = sq.index;
                opt.textContent = `${sq.index}: ${sq.name}`;
                getPropsSel.appendChild(opt);
              }
            }
          };
          partnerSel.onchange = refreshGetProps;
          refreshGetProps();

          const giveCashInp = document.createElement("input");
          giveCashInp.type = "number"; giveCashInp.min = "0"; giveCashInp.value = "0"; giveCashInp.style.width = "64px";
          const getCashInp = document.createElement("input");
          getCashInp.type = "number"; getCashInp.min = "0"; getCashInp.value = "0"; getCashInp.style.width = "64px";
          const giveCardsInp = document.createElement("input");
          giveCardsInp.type = "number"; giveCardsInp.min = "0"; giveCardsInp.value = "0"; giveCardsInp.style.width = "48px";
          const getCardsInp = document.createElement("input");
          getCardsInp.type = "number"; getCardsInp.min = "0"; getCardsInp.value = "0"; getCardsInp.style.width = "48px";

          const tradeBtn = document.createElement("button");
          tradeBtn.className = "success";
          tradeBtn.textContent = "Propose Trade";
          tradeBtn.onclick = () => sendAction({
            action: "trade",
            trade: {
              partner: partnerSel.value,
              give_props: Array.from(givePropsSel.selectedOptions).map(o => parseInt(o.value, 10)),
              get_props: Array.from(getPropsSel.selectedOptions).map(o => parseInt(o.value, 10)),
              give_cash: parseInt(giveCashInp.value, 10) || 0,
              get_cash: parseInt(getCashInp.value, 10) || 0,
              give_cards: parseInt(giveCardsInp.value, 10) || 0,
              get_cards: parseInt(getCardsInp.value, 10) || 0,
            },
          });

          const lbl = (txt, el) => {
            const s = document.createElement("label");
            s.style.cssText = "display:flex;align-items:center;gap:3px;";
            s.textContent = txt + " ";
            s.appendChild(el);
            return s;
          };
          row1.append(
            lbl("Partner:", partnerSel),
            lbl("Give props:", givePropsSel),
            lbl("Get props:", getPropsSel),
            lbl("Give $:", giveCashInp),
            lbl("Get $:", getCashInp),
            lbl("Give cards:", giveCardsInp),
            lbl("Get cards:", getCardsInp),
            tradeBtn
          );
          tradeWrap.appendChild(row1);
          box.appendChild(tradeWrap);
        }
      }
    }
    box.appendChild(btns);
  }
}

document.getElementById("newGameBtn").addEventListener("click", startNewGame);
</script>
</body>
</html>
"""


class MonopolyHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return  # quiet HTTP logs

    def _send_json(self, code, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len or 0)
        except ValueError:
            raise ValueError("invalid Content-Length")
        if length < 0:
            raise ValueError("invalid Content-Length")
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("invalid JSON")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/api/state":
            qs = urllib.parse.parse_qs(parsed.query)
            gid = (qs.get("game_id") or [None])[0]
            with SESSIONS_LOCK:
                sess = SESSIONS.get(gid)
            if not sess:
                self._send_json(404, {"error": "game not found"})
            else:
                self._send_json(200, sess.snapshot())
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            data = self._read_json()
        except ValueError as e:
            self._send_json(400, {"error": str(e)})
            return
        if parsed.path == "/api/new":
            raw_players = data.get("players", 4)
            raw_ai = data.get("ai", 3)
            raw_seed = data.get("seed")
            human_name = data.get("human_name", "You")
            if isinstance(raw_players, bool) or isinstance(raw_ai, bool) or isinstance(raw_seed, bool):
                self._send_json(400, {"error": "invalid parameter type"})
                return
            try:
                n_players = int(raw_players)
                n_ai = int(raw_ai)
                seed = None if raw_seed is None else int(raw_seed)
            except (TypeError, ValueError):
                self._send_json(400, {"error": "invalid numeric parameter"})
                return
            if not 2 <= n_players <= 8:
                self._send_json(400, {"error": "players must be between 2 and 8"})
                return
            if not 0 <= n_ai <= n_players:
                self._send_json(400, {"error": "ai must be between 0 and players"})
                return
            if not isinstance(human_name, str) or not human_name.strip():
                human_name = "You"
            sess = GameSession(
                n_players=n_players,
                n_ai=n_ai,
                seed=seed,
                human_name=human_name,
            )
            oldest_sess = None
            with SESSIONS_LOCK:
                if len(SESSIONS) > 50:
                    oldest = next(iter(SESSIONS))
                    oldest_sess = SESSIONS.pop(oldest, None)
                SESSIONS[sess.id] = sess
            if oldest_sess is not None:
                oldest_sess.stop()
            self._send_json(200, {"game_id": sess.id, "state": sess.snapshot()})
        elif parsed.path == "/api/action":
            gid = data.get("game_id")
            with SESSIONS_LOCK:
                sess = SESSIONS.get(gid)
            if not sess:
                self._send_json(404, {"error": "game not found"})
                return
            ok = sess.submit_action(data)
            self._send_json(200, {"ok": ok})
        else:
            self._send_json(404, {"error": "not found"})


def main():
    port = int(os.environ.get("PORT", "7860"))
    server = ThreadingHTTPServer(("0.0.0.0", port), MonopolyHandler)
    print(f"Monopoly web server listening on http://0.0.0.0:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
