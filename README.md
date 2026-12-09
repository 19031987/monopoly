---
title: Monopoly
emoji: 🎲
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# Monopoly (Python 3, standard library only)

A complete, playable standard Monopoly: 40-square US board, 2-8 players, human and AI players,
Chance / Community Chest decks (16 cards each), doubles and three-doubles-to-jail, jail rules,
buying, auctions on decline, rent (monopoly doubling, houses/hotels, railroad/utility multipliers),
even building with a finite house/hotel supply, mortgages, trading, taxes, $200 Go salary,
bankruptcy and a winner.

## Layout
- `monopoly/board.py`  – board squares, rents, prices, card decks (data only)
- `monopoly/engine.py` – rules engine (`Game`, `Player`, `Trade`, `Controller`); no console I/O
- `monopoly/ai.py`     – `AIController` computer player
- `monopoly/cli.py`    – terminal interface (`HumanController`, argument parsing)
- `monopoly/web.py`    – web UI and HTTP server (`python3 app.py`)
- `tests/test_monopoly.py` – unit tests (unittest)

## Run
```
python3 -m monopoly --players 4 --ai 3          # 1 human + 3 AI players
python3 -m monopoly --players 2 --ai 0          # hot-seat, 2 humans
python3 -m monopoly --simulate --players 4 --seed 7        # fully automatic game with log
python3 -m monopoly --simulate --players 6 --seed 7 --quiet  # only the final summary
```
Options: `--players N` (2-8), `--ai K`, `--seed S` (reproducible dice/decks), `--simulate`
(all AI, non-interactive), `--max-turns T` (default 2000; if reached, the richest player wins),
`--quiet`.

In interactive mode, at the start and end of your turn a menu offers: (b)uild, (s)ell building,
(m)ortgage, (u)nmortgage, (t)rade, (i)nfo, (d)one. Prompts appear for buying, jail choices, and auction bids
(enter 0 to pass). Property squares are referred to by board number (0 = Go ... 39 = Boardwalk).

## Tests
```
python3 -m unittest discover -s tests -v
```

## Rules notes / simplifications
- Mortgaged property received via trade/bankruptcy costs the receiver 10% of its mortgage value immediately.
- Buildings must be sold (at half price) before a property in that colour group is traded; on bankruptcy
  buildings are liquidated to the bank.
- Bankrupt to a player: all assets go to that creditor; bankrupt to the bank: properties are auctioned.
- Rolling doubles to leave jail does not grant an extra roll; paying/using a card first does.
- Free Parking pays nothing (standard rules).
