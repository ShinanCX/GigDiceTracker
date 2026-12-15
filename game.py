"""Gig dice game state and rules (Cyberpunk TCG Comprehensive Rules, see GIG_DICE_RULES.md).

The state is a plain JSON-serialisable dict. `apply(state, action)` mutates it in place or
raises GameError (the caller restores a snapshot on error).
"""
import random
import time

SIZES = [4, 6, 8, 10, 12, 20]
WIN_GIGS = 7
LOG_LIMIT = 40


class GameError(Exception):
    pass


FORMATS = (1, 3)   # best of 1 / best of 3
STAGES = ("swiss", "knockout")   # tournament stage: match time and round-end procedure differ (Tournament Rules 3.4.5)


def new_game(names=None, match=None):
    """A fresh game in the setup step: nobody can act until `chooseFirst` picks the first player.

    `match` carries over between the games of a match:
      format   1 | 3 | None (not chosen yet)
      stage    "swiss" (a match can be a draw) | "knockout" (single elimination: there is always a winner)
      untimed  True = no match clock, so no round-end procedure either (e.g. finals at regionals)
      game     number of the current game in the match (1, 2, 3)
      results  winners of the finished earlier games, e.g. [2, 1]
    """
    names = names or {"1": "Player 1", "2": "Player 2"}
    match = match or {"format": None, "game": 1, "results": []}
    match.setdefault("id", "%x" % random.getrandbits(48))   # identifies the match (the server's timer follows it)
    match.setdefault("linkId", "%x" % random.getrandbits(48))  # player links follow it (kept by a rematch)
    match.setdefault("stage", "swiss")
    match.setdefault("untimed", False)
    match.setdefault("final", False)                         # match ended by time: decided on standing
    dice = []
    for p in (1, 2):
        for s in SIZES:
            dice.append({
                "id": "p%d-d%d" % (p, s),
                "owner": p,          # whose 6-set the die belongs to
                "sides": s,
                "zone": "fixer",     # "fixer" | "gig"
                "controller": p,     # whose Gig area it sits in (when zone == "gig")
                "value": None,
                "order": 0,          # arrival order in a Gig area, for stable display
            })
    state = {
        "players": {"1": {"name": names.get("1", "Player 1")},
                    "2": {"name": names.get("2", "Player 2")}},
        "match": match,
        "dice": dice,
        "first": None,               # 1 | 2 | None (= setup: not chosen yet)
        "rollOff": None,             # {"1": d20, "2": d20, "winner": 1|2|None (tie)} - game 1 only
        "chosenBy": None,            # player who picked the first player
        "active": None,
        "turn": 1,
        "rolledThisTurn": False,
        "overtime": False,
        "turnStartedEmpty": False,   # did the current turn begin with both fixer areas empty?
        "emptyStreak": 0,            # consecutive such turns (rule 1.11.1)
        "winner": None,              # 1 | 2 | None
        "draw": False,               # game ended in a draw (match-end procedure)
        # match time elapsed: {"turn": T, "lastTurn": T+3}; turn None = time ran out between games.
        # Knockout only: "pending" = the next game starts in the procedure, "sudden" = more Gigs wins at once
        "timeUp": None,
        "counter": 0,
        "event": {"n": 0, "type": "newGame", "dice": []},
        "log": [],
    }
    if match["game"] == 1:
        if not match.get("format"):
            _log(state, "New match - choose best of 1 or best of 3.")
    else:
        _log(state, "Game %d - %s lost the last game and chooses who goes first."
             % (match["game"], _name(state, chooser(state))))
    return state


# ---------------------------------------------------------------- match helpers

def knockout(state):
    return state["match"].get("stage") == "knockout"


def format_label(state):
    m = state["match"]
    return "%s, best of %d%s" % ("knockout" if knockout(state) else "Swiss", m["format"],
                                 ", untimed" if m.get("untimed") else "")


def seed_chooses(state):
    """Knockout game 1: no roll-off. The higher seed chooses who goes first and the host enters it."""
    return knockout(state) and state["match"]["game"] == 1


def wins_needed(state):
    return 2 if state["match"]["format"] == 3 else 1


def score(state, p):
    """Games won in this match, the current game included once it has a winner. Draws count for nobody."""
    return state["match"]["results"].count(p) + (1 if state["winner"] == p else 0)


def game_over(state):
    return bool(state["winner"] or state.get("draw"))


def match_over(state):
    """Decided by wins (2 in Bo3, 1 in Bo1), or ended by time (then decided on standing)."""
    if not state["match"]["format"]:
        return False
    return state["match"].get("final") or any(score(state, p) >= wins_needed(state) for p in (1, 2))


def match_winner(state):
    """Match winner, or None while running / on a match draw (equal standing when time ran out)."""
    if not match_over(state):
        return None
    s1, s2 = score(state, 1), score(state, 2)
    return 1 if s1 > s2 else 2 if s2 > s1 else None


def time_up(state):
    """Match time elapsed (called by the server's clock). Starts the match-end procedure:
    finish the current turn, then 3 more turns; 7+ Gigs at the end of the last one wins. Otherwise it's a draw
    in Swiss, while a knockout game goes on until one player has more Gigs.
    Between games (or after the game just ended) the match ends right away on the current standing - except in a
    knockout match that stands equal: the next game is played, starting in the procedure."""
    if state.get("timeUp"):
        return
    if _needs_decider(state) and (game_over(state) or state.get("first") is None):
        state["timeUp"] = {"turn": None, "lastTurn": None, "pending": True}
        _log(state, "TIME! The match stands equal - the next game starts in the round-end procedure.")
    elif game_over(state) or state.get("first") is None:
        state["timeUp"] = {"turn": None, "lastTurn": None}
        state["match"]["final"] = True
        _log(state, "TIME! The match ends on the current standing.")
        _log_match_result(state)
    else:
        _start_round_end(state)
    _event(state, "timeUp", [])


def _start_round_end(state):
    t = state["turn"]   # "turn 0" of the procedure
    state["timeUp"] = {"turn": t, "lastTurn": t + 3}
    _log(state, "TIME! Finish turn %d, then 3 more turns (until turn %d)." % (t, t + 3))


def _needs_decider(state):
    """A knockout match can't end while both players have won the same number of games."""
    return knockout(state) and score(state, 1) == score(state, 2)


def _end_game(state):
    """Bookkeeping once a game ends (win or draw)."""
    if state.get("timeUp") and not _needs_decider(state):
        state["match"]["final"] = True   # no time left for another game
    if match_over(state):
        _log_match_result(state)
    _event(state, "win", [])


def _log_match_result(state):
    w = match_winner(state)
    sc = "%d-%d" % (score(state, 1), score(state, 2))
    _log(state, "%s WINS THE MATCH! (%s)" % (_name(state, w), sc) if w else "The match is a DRAW (%s)." % sc)


def chooser(state):
    """Who decides the first player: game 1 -> roll-off winner, later games -> loser of the previous game.
    None in knockout game 1: the tracker doesn't know the seeds (see seed_chooses)."""
    results = state["match"]["results"]
    if state["match"]["game"] > 1 and results:
        return 3 - results[-1]
    if seed_chooses(state):
        return None
    ro = state.get("rollOff") or {}
    return ro.get("winner")


# ---------------------------------------------------------------- helpers

def _name(state, p):
    return state["players"][str(p)]["name"]


def _log(state, msg):
    state["log"].insert(0, {"t": int(time.time()), "msg": msg})
    del state["log"][LOG_LIMIT:]


def _event(state, kind, dice):
    state["event"] = {"n": state["event"]["n"] + 1, "type": kind, "dice": dice}


def _die(state, die_id):
    for d in state["dice"]:
        if d["id"] == die_id:
            return d
    raise GameError("Unknown die %r." % die_id)


def _player(value):
    try:
        p = int(value)
    except (TypeError, ValueError):
        p = 0
    if p not in (1, 2):
        raise GameError("Player must be 1 or 2.")
    return p


def _int(value, what):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise GameError("%s must be a number." % what)


def _label(d):
    owner = "" if d["zone"] == "gig" and d["controller"] == d["owner"] else " (P%d's)" % d["owner"]
    return "d%d%s" % (d["sides"], owner)


def gigs(state, p):
    return [d for d in state["dice"] if d["zone"] == "gig" and d["controller"] == p]


def fixer(state, p):
    return [d for d in state["dice"] if d["zone"] == "fixer" and d["owner"] == p]


def _require_gig(d):
    if d["zone"] != "gig":
        raise GameError("d%d is still in the fixer area." % d["sides"])


def _set_value(state, d, value):
    if not 1 <= value <= d["sides"]:
        raise GameError("A d%d can only show 1-%d (rule 6.4.4)." % (d["sides"], d["sides"]))
    if value == d["value"]:
        raise GameError("The die already shows %d (rule 6.4.5)." % value)
    old = d["value"]
    d["value"] = value
    return old


def _check_win(state, turn_start=False):
    if game_over(state):
        return
    if state["overtime"]:  # rule 1.11: 7+ Gigs at any time
        for p in (1, 2):
            if len(gigs(state, p)) >= WIN_GIGS:
                state["winner"] = p
    elif turn_start and len(gigs(state, state["active"])) >= WIN_GIGS:  # rule 1.10
        state["winner"] = state["active"]
    if not state["winner"] and (state.get("timeUp") or {}).get("sudden"):  # knockout after the last extra turn
        n1, n2 = len(gigs(state, 1)), len(gigs(state, 2))
        if n1 != n2:
            state["winner"] = 1 if n1 > n2 else 2
    if state["winner"]:
        w = state["winner"]
        _log(state, "%s WINS game %d with %d Gigs! (%d-%d)" % (
            _name(state, w), state["match"]["game"], len(gigs(state, w)), score(state, 1), score(state, 2)))
        _end_game(state)


# ---------------------------------------------------------------- permissions (remote play)

HOST_ONLY = {"setFormat", "nextGame", "newMatch", "rematch", "clearWinner", "toggleOvertime"}


def role_player(role):
    return {"p1": 1, "p2": 2}.get(role)


def check_permission(state, a, role):
    """Host may do everything. A player link may only play its own side:
    roll in / end turn on its own turn, set or adjust any Gig (card effects), send its own Gigs back to the
    fixer, steal from the rival (the attacker takes them)."""
    if role == "host":
        return
    p = role_player(role)
    if not p:
        raise GameError("No access - open the control panel with your link.")
    kind = a.get("type")
    if kind in HOST_ONLY:
        raise GameError("Only the host can do that.")
    if kind == "rollIn":
        if _die(state, a.get("die"))["owner"] != p:
            raise GameError("You can only roll in your own dice.")
    elif kind == "endTurn":
        if state.get("active") != p:
            raise GameError("It's not your turn.")
    elif kind in ("adjust", "set"):
        # card effects can raise or lower any Gig, the rival's included
        if _die(state, a.get("die"))["zone"] != "gig":
            raise GameError("Only Gigs in a Gig area can be changed.")
    elif kind == "toFixer":
        d = _die(state, a.get("die"))
        if d["zone"] != "gig" or d["controller"] != p:
            raise GameError("You can only send Gigs from your own Gig area back to the fixer.")
    elif kind == "steal":
        ids = a.get("dice") or ([a["die"]] if a.get("die") else [])
        if any(_die(state, i)["controller"] == p for i in ids):
            raise GameError("Steals are made by the attacker - tap your rival's Gig to steal it.")
    elif kind == "chooseFirst":
        if seed_chooses(state):
            raise GameError("The higher seed chooses who goes first - tell the host, who enters it.")
        who = chooser(state)
        if who and who != p:
            raise GameError("%s chooses who goes first." % _name(state, who))
    elif kind == "setName":
        if _player(a.get("player")) != p:
            raise GameError("You can only change your own name.")
    # swap and rollOff: either player


# ---------------------------------------------------------------- actions

def apply(state, a):
    kind = a.get("type")
    handler = ACTIONS.get(kind)
    if not handler:
        raise GameError("Unknown action %r." % kind)
    if state["match"].get("final") and kind not in ("newMatch", "rematch", "setName", "clearWinner"):
        raise GameError("The match is over - start a new match.")
    if game_over(state) and kind not in ("newMatch", "rematch", "nextGame", "setName", "clearWinner"):
        raise GameError("The game is over - undo, clear the result, or go to the next game / a new match.")
    if state.get("first") is None and kind not in ("setFormat", "rollOff", "chooseFirst", "setName", "newMatch", "rematch"):
        raise GameError("Set up the game first: choose who goes first.")
    handler(state, a)


def _replace(state, new):
    """Swap in a fresh game state, keeping the event counter rising so pages notice the change."""
    new["event"]["n"] = state["event"]["n"] + 1
    state.clear()
    state.update(new)


def _names(state):
    return {k: v["name"] for k, v in state["players"].items()}


def _stage(a, default):
    stage = a.get("stage") or default
    if stage not in STAGES:
        raise GameError("Stage must be Swiss or knockout.")
    return stage


def a_new_match(state, a):
    fmt = a.get("format")
    match = None
    if fmt not in (None, ""):
        fmt = _int(fmt, "Format")
        if fmt not in FORMATS:
            raise GameError("Format must be best of 1 or best of 3.")
        match = {"format": fmt, "stage": _stage(a, "swiss"), "untimed": bool(a.get("untimed")),
                 "game": 1, "results": []}
    _replace(state, new_game(_names(state), match))


def a_rematch(state, a):
    """A new match after a finished one: same format and stage, same names, same player links."""
    m = state["match"]
    if not (match_over(state) or m.get("final")):
        raise GameError("The match isn't over yet.")
    _replace(state, new_game(_names(state), {"format": m["format"], "stage": m.get("stage", "swiss"),
                                             "untimed": bool(m.get("untimed")), "game": 1, "results": [],
                                             "linkId": m.get("linkId") or m["id"]}))
    _log(state, "Rematch (%s) - %s." % (format_label(state), "the higher seed chooses who goes first"
                                if seed_chooses(state) else "roll off to choose who goes first"))


def a_next_game(state, a):
    m = state["match"]
    if not game_over(state):
        raise GameError("The current game isn't over yet.")
    if match_over(state):
        raise GameError("The match is decided - start a new match.")
    tu = state.get("timeUp")
    _replace(state, new_game(_names(state), {
        "id": m["id"],   # same match: the match timer keeps running
        "linkId": m.get("linkId") or m["id"],
        "format": m["format"], "stage": m.get("stage", "swiss"), "untimed": bool(m.get("untimed")),
        "game": m["game"] + 1, "results": m["results"] + [state["winner"] or 0]}))
    if tu:   # knockout decider after time was called
        state["timeUp"] = {"turn": None, "lastTurn": None, "pending": True}
        _log(state, "Time is up - this game starts in the round-end procedure.")


def a_set_format(state, a):
    if state["match"]["game"] != 1 or state.get("first") is not None:
        raise GameError("The format can only be changed before the first game starts.")
    fmt = _int(a.get("format"), "Format")
    if fmt not in FORMATS:
        raise GameError("Format must be best of 1 or best of 3.")
    m = state["match"]
    m.update(format=fmt, stage=_stage(a, m.get("stage", "swiss")), untimed=bool(a.get("untimed", m.get("untimed"))))
    if knockout(state):
        state["rollOff"] = None   # no roll-off in knockout
    _log(state, "Match format: %s." % format_label(state))
    _event(state, "format", [])


def a_roll_off(state, a):
    """Game 1: both players roll a d20; the higher roll chooses who goes first. Ties roll again."""
    if state.get("first") is not None:
        raise GameError("The game has already started.")
    if not state["match"]["format"]:
        raise GameError("Choose best of 1 or best of 3 first.")
    if state["match"]["game"] > 1:
        raise GameError("No roll-off after game 1 - the loser of the last game chooses.")
    if seed_chooses(state):
        raise GameError("No roll-off in knockout - the higher seed chooses who goes first.")
    ro = state.get("rollOff")
    if ro and ro.get("winner"):
        raise GameError("%s already won the roll-off - undo to roll again." % _name(state, ro["winner"]))
    r1, r2 = random.randint(1, 20), random.randint(1, 20)
    winner = 1 if r1 > r2 else 2 if r2 > r1 else None
    state["rollOff"] = {"1": r1, "2": r2, "winner": winner}
    _log(state, "Roll-off: %s %d - %s %d. %s" % (
        _name(state, 1), r1, _name(state, 2), r2,
        "%s chooses who goes first." % _name(state, winner) if winner else "Tie - roll again!"))
    _event(state, "rollOff", [])


def a_choose_first(state, a):
    if state.get("first") is not None:
        raise GameError("The first player has already been chosen - start a new game to change it.")
    if not state["match"]["format"]:
        raise GameError("Choose best of 1 or best of 3 first.")
    who = chooser(state)
    if not who and not seed_chooses(state):
        raise GameError("Roll off first - the winner chooses who goes first.")
    p = _player(a.get("player"))
    state.update(first=p, active=p, chosenBy=who, turn=1)
    _log(state, "%s: %s goes first." % ("%s chooses" % _name(state, who) if who else "Higher seed's choice", _name(state, p)))
    if (state.get("timeUp") or {}).get("pending"):
        _start_round_end(state)   # turn 1 is "turn 0" of the procedure
    _event(state, "first", [])


def a_roll_in(state, a):
    d = _die(state, a.get("die"))
    if d["zone"] != "fixer":
        raise GameError("d%d is not in the fixer area." % d["sides"])
    if d["owner"] != state["active"]:
        raise GameError("Only %s can roll in a Gig - it's their turn." % _name(state, state["active"]))
    if state["rolledThisTurn"]:
        raise GameError("%s already rolled in a Gig this turn." % _name(state, state["active"]))
    others = [x for x in fixer(state, d["owner"]) if x is not d]
    if d["sides"] == 20 and others:
        raise GameError("The d20 can only be rolled in last (rule 8.6.5.1.1).")
    if a.get("value") in (None, ""):
        value, how = random.randint(1, d["sides"]), "rolls"
    else:
        value, how = _int(a.get("value"), "Value"), "rolls in"
        if not 1 <= value <= d["sides"]:
            raise GameError("A d%d can only show 1-%d." % (d["sides"], d["sides"]))
    state["counter"] += 1
    d.update(zone="gig", controller=d["owner"], value=value, order=state["counter"])
    state["rolledThisTurn"] = True
    _log(state, "%s %s d%d: %d" % (_name(state, d["owner"]), how, d["sides"], value))
    _event(state, "roll", [d["id"]])
    _check_win(state)


def a_adjust(state, a):
    d = _die(state, a.get("die"))
    _require_gig(d)
    delta = _int(a.get("delta"), "Delta")
    target = max(1, min(d["sides"], d["value"] + delta))
    old = _set_value(state, d, target)
    _log(state, "%s: %s %d -> %d" % (_name(state, d["controller"]), _label(d), old, target))
    _event(state, "value", [d["id"]])


def a_set(state, a):
    d = _die(state, a.get("die"))
    _require_gig(d)
    old = _set_value(state, d, _int(a.get("value"), "Value"))
    _log(state, "%s: %s set %d -> %d" % (_name(state, d["controller"]), _label(d), old, d["value"]))
    _event(state, "value", [d["id"]])


def a_steal(state, a):
    ids = a.get("dice") or ([a["die"]] if a.get("die") else [])
    if not ids:
        raise GameError("Choose at least one Gig to steal.")
    dice = [_die(state, i) for i in ids]
    victims = {d["controller"] for d in dice}
    for d in dice:
        _require_gig(d)
    if len(victims) != 1:
        raise GameError("Stolen Gigs must all come from the same Gig area.")
    thief = 3 - victims.pop()
    for d in dice:  # rule 6.7.2.2: all move at the same time
        state["counter"] += 1
        d.update(controller=thief, order=state["counter"])
    _log(state, "%s steals %s" % (_name(state, thief),
                                  ", ".join("d%d (%d)" % (d["sides"], d["value"]) for d in dice)))
    _event(state, "steal", ids)
    _check_win(state)


def a_swap(state, a):
    d1, d2 = _die(state, a.get("die")), _die(state, a.get("with"))
    _require_gig(d1)
    _require_gig(d2)
    if d1["controller"] == d2["controller"]:
        raise GameError("A swap needs one friendly and one rival Gig (rule 6.6).")
    d1["controller"], d2["controller"] = d2["controller"], d1["controller"]
    d1["order"], d2["order"] = d2["order"], d1["order"]
    _log(state, "Swap: d%d (%d) <-> d%d (%d)" % (d1["sides"], d1["value"], d2["sides"], d2["value"]))
    _event(state, "swap", [d1["id"], d2["id"]])


def a_to_fixer(state, a):
    d = _die(state, a.get("die"))
    _require_gig(d)
    d.update(zone="fixer", controller=d["owner"], value=None, order=0)
    _log(state, "d%d returns to %s's fixer area" % (d["sides"], _name(state, d["owner"])))
    _event(state, "fixer", [d["id"]])
    _check_win(state)   # knockout after time: the rival may have more Gigs now


def must_roll(state):
    """The active player still has to roll in a Gig before ending the turn."""
    return not state["rolledThisTurn"] and bool(fixer(state, state["active"]))


def a_end_turn(state, a):
    if must_roll(state):
        raise GameError("%s must roll in a Gig before ending the turn." % _name(state, state["active"]))
    # Match-end procedure: at the end of the 3rd extra turn, 7+ Gigs wins. Otherwise the game is a draw in Swiss;
    # in knockout, play goes on until one player has more Gigs (checked now and after every action from here on).
    tu = state.get("timeUp")
    if tu and tu.get("lastTurn") and state["turn"] >= tu["lastTurn"] and not tu.get("sudden"):
        leader = next((p for p in (1, 2) if len(gigs(state, p)) >= WIN_GIGS), None)
        if leader:
            state["winner"] = leader
            _log(state, "%s WINS game %d at the end of the last turn with %d Gigs! (%d-%d)" % (
                _name(state, leader), state["match"]["game"], len(gigs(state, leader)), score(state, 1), score(state, 2)))
        elif knockout(state):
            tu["sudden"] = True
            _log(state, "Nobody has 7 Gigs after the last turn - from now on, having MORE Gigs wins.")
            _check_win(state)
        else:
            state["draw"] = True
            _log(state, "Game %d is a DRAW - nobody has 7 Gigs after the last turn." % state["match"]["game"])
        if leader or state["draw"]:
            _end_game(state)
        if game_over(state):
            return
    # Overtime begins after two consecutive turns that began with both fixer areas empty (1.11.1).
    state["emptyStreak"] = state["emptyStreak"] + 1 if state["turnStartedEmpty"] else 0
    if not state["overtime"] and state["emptyStreak"] >= 2:
        state["overtime"] = True
        _log(state, "OVERTIME - 7 Gigs wins immediately.")
        _check_win(state)
        if state["winner"]:
            return
    state["active"] = 3 - state["active"]
    state["turn"] += 1  # every player's turn counts on its own: T1 first player, T2 other player, ...
    state["rolledThisTurn"] = False
    state["turnStartedEmpty"] = not fixer(state, 1) and not fixer(state, 2)
    _log(state, "Turn %d - %s" % (state["turn"], _name(state, state["active"])))
    _event(state, "turn", [])
    _check_win(state, turn_start=True)


def a_toggle_overtime(state, a):
    state["overtime"] = not state["overtime"]
    _log(state, "Overtime %s (manual)." % ("ON" if state["overtime"] else "OFF"))
    _event(state, "overtime", [])
    _check_win(state)  # rule 1.11.2


def a_set_name(state, a):
    p = _player(a.get("player"))
    name = str(a.get("name") or "").strip()[:24] or "Player %d" % p
    state["players"][str(p)]["name"] = name
    _event(state, "name", [])


def a_clear_winner(state, a):
    state["winner"] = None
    state["draw"] = False
    tu = state.get("timeUp")
    between = bool(tu and tu.get("turn") is None)   # time ran out between games
    state["match"]["final"] = between and not knockout(state)   # Swiss: the match is still over
    _log(state, "Result cleared - the game continues.")
    if between and knockout(state) and state.get("first") is not None:
        _start_round_end(state)   # the reopened game has no time left either
    _event(state, "clearWinner", [])


ACTIONS = {
    "newMatch": a_new_match,
    "rematch": a_rematch,
    "nextGame": a_next_game,
    "setFormat": a_set_format,
    "rollOff": a_roll_off,
    "chooseFirst": a_choose_first,
    "rollIn": a_roll_in,
    "adjust": a_adjust,
    "set": a_set,
    "steal": a_steal,
    "swap": a_swap,
    "toFixer": a_to_fixer,
    "endTurn": a_end_turn,
    "toggleOvertime": a_toggle_overtime,
    "setName": a_set_name,
    "clearWinner": a_clear_winner,
    # "undo" is handled by the server (it touches history).
}
