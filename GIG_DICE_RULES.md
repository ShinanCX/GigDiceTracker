# Cyberpunk TCG – Gig Dice Reference

Gathered from the official Comprehensive Rules (https://cyberpunktcg.com/comprehensive-rules, mirrored at
https://rulespal.com/cyberpunk-trading-card-game/rulebook) and the official Gameplay Guide
(https://cyberpunktcg.com/gameplay-guide). Rule numbers refer to the Comprehensive Rules.

## The dice (6.1, 6.3, 7.2)

Each player brings a 6-set with exactly one die of each size. **One die = one Gig.**

| Die | Min | Max | Notes |
|-----|-----|-----|-------|
| d4  | 1 | 4  | Bottom of the fixer stack |
| d6  | 1 | 6  | |
| d8  | 1 | 8  | |
| d10 | 1 | 10 | A face showing "0" counts as **10** (6.3.3) |
| d12 | 1 | 12 | |
| d20 | 1 | 20 | Must be rolled in **last** (8.6.5.1.1) |

- Value = top face (6.3). "Min Gig" = value 1, "Max Gig" = value equal to its number of sides (6.3.1–6.3.2).
- Values can be **increased**, **decreased** or **set**. They can't go outside 1..sides, and they can't be "changed" to the value they already have (6.4–6.4.5).

## Zones a die can be in

| Zone | Rule | Counts as Gig / Street Cred? |
|------|------|------------------------------|
| **Fixer area** (not yet rolled) | 5.10 | No. Public, not controlled, can't be targeted |
| **Friendly Gig area** (your Gigs) | 5.11 | Yes, for you |
| **Rival Gig area** | 5.12 | Yes, for the rival |

- Setup: all 6 dice start in your fixer area, stacked d4, d6, d8, d10, d12, d20 from the bottom up (7.8.1).
- **Roll-in:** once per turn, in the Start Phase after drawing, pick one die from your fixer area (the d20 only once it's the last one left), roll it, and place it in your Gig area with that value (8.6.5).

## Moving between players

- **Stealing (6.7, 9.23):** the attacking player chooses rival Gigs and moves them, values unchanged, to their own Gig area. A die that started as Player A's can end up controlled by Player B.
  - Gigs stolen = floor(Power / 10) + 1, and 0 if Power is 0. So power 1–9 steals 1, 10–19 steals 2, 20–29 steals 3, and so on.
- **Swap (6.6):** a friendly Gig and a rival Gig trade places at the same time, values unchanged. A swap doesn't count as stealing.
- **Value-pair (6.5):** two dice with the same value in the same Gig area. Each die can be in only one pair.

## Street Cred (11.2)

- Street Cred = **sum of the values of all dice in your friendly Gig area.**
- With no Gigs, Street Cred is **Null ("–")**. Null is not 0, it is lower than 0, and it is neither even nor odd.

## Winning (1.10–1.13)

- At the start of your turn, before the Ready Step, if you control **7 or more Gigs**, you win. There are 12 dice in total, so 7 is a majority.
- **Overtime** begins after two consecutive turns in which both players start with an empty fixer area, usually after each player's 7th turn (turn 14 when every turn is counted). In overtime, controlling 7+ Gigs at **any moment** wins immediately.
- Card effects can add other win conditions (1.12). If both players win at the same time, the game is a tie.

## What the overlay needs to track (derived)

Per player:
- Fixer area: which of the 6 dice haven't been rolled in yet. The d20 is locked until it is the last one left.
- Gig area: a list of dice, each with its **size**, current **value**, and **original owner**, since stolen dice keep their identity.
- Gig count (win at 7) and Street Cred (sum, or "–" when empty).
- Turn counter / overtime flag (optional).

Actions: roll-in (random or manual value), +/- or set a value (clamped to 1..sides), steal (move a die to the other side), swap, plus undo.

> Caveat: an older developer blog post (`/blog/developer-insights-gig-dice`) says "6 Gigs" to win. The current
> Comprehensive Rules and Gameplay Guide say **7**. The rules had a large update in late October 2026, so check
> the official page for the latest version.
