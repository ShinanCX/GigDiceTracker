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


def new_game(names=None):
    """A fresh game in the setup step: nobody can act until `chooseFirst` picks the first player."""
    names = names or {"1": "Player 1", "2": "Player 2"}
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
        "dice": dice,
        "first": None,               # 1 | 2 | None (= setup: not chosen yet)
        "firstRandom": False,
        "active": None,
        "turn": 1,
        "rolledThisTurn": False,
        "overtime": False,
        "turnStartedEmpty": False,   # did the current turn begin with both fixer areas empty?
        "emptyStreak": 0,            # consecutive such turns (rule 1.11.1)
        "winner": None,              # 1 | 2 | None
        "counter": 0,
        "event": {"n": 0, "type": "newGame", "dice": []},
        "log": [],
    }
    _log(state, "New game - choose who goes first.")
    return state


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
    if state["winner"]:
        return
    if state["overtime"]:  # rule 1.11: 7+ Gigs at any time
        for p in (1, 2):
            if len(gigs(state, p)) >= WIN_GIGS:
                state["winner"] = p
    elif turn_start and len(gigs(state, state["active"])) >= WIN_GIGS:  # rule 1.10
        state["winner"] = state["active"]
    if state["winner"]:
        _log(state, "%s WINS with %d Gigs!" % (_name(state, state["winner"]),
                                              len(gigs(state, state["winner"]))))
        _event(state, "win", [])


# ---------------------------------------------------------------- actions

def apply(state, a):
    kind = a.get("type")
    handler = ACTIONS.get(kind)
    if not handler:
        raise GameError("Unknown action %r." % kind)
    if state["winner"] and kind not in ("newGame", "setName", "clearWinner"):
        raise GameError("The game is over - undo, clear the winner or start a new game.")
    if state.get("first") is None and kind not in ("chooseFirst", "setName"):
        raise GameError("Choose who goes first.")
    handler(state, a)


def a_choose_first(state, a):
    if state.get("first") is not None:
        raise GameError("The first player has already been chosen - start a new game to change it.")
    choice = a.get("player")
    rnd = choice == "random"
    p = random.choice((1, 2)) if rnd else _player(choice)
    state.update(first=p, active=p, firstRandom=rnd, turn=1)
    _log(state, "%s goes first%s." % (_name(state, p), " (random)" if rnd else ""))
    _event(state, "first", [])


def a_roll_in(state, a):
    d = _die(state, a.get("die"))
    if d["zone"] != "fixer":
        raise GameError("d%d is not in the fixer area." % d["sides"])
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
    if d["owner"] == state["active"]:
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


def a_end_turn(state, a):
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
    _log(state, "Winner cleared.")
    _event(state, "clearWinner", [])


ACTIONS = {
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
    # "newGame" and "undo" are handled by the server (they touch history).
}
