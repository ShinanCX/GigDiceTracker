# Gig Dice Tracker

A live Gig dice tracker for the Cyberpunk TCG. The OBS overlay and the control panel update in real time.
It's written in pure Python (3.8+) and needs no dependencies. The rules it uses are in [GIG_DICE_RULES.md](GIG_DICE_RULES.md).

## Run

```sh
python server.py                 # http://localhost:8080
PORT=9000 CONTROL_KEY=secret python server.py
```

Or with Docker:

```sh
docker build -t gigdice .
docker run -d --name gigdice -p 8080:8080 -e CONTROL_KEY=secret -v gigdice-data:/data --restart unless-stopped gigdice
```

| Env var | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | HTTP port |
| `HOST` | `0.0.0.0` | Bind address |
| `CONTROL_KEY` | *(empty)* | If set, actions need this key. Open `/control?key=<key>` once and the browser remembers it. **Set this on a public server.** |
| `STATE_FILE` | `./data/state.json` | The game is saved here and survives restarts |

## Windows .exe (for streamers without Python)

Build it on a PC that has Python:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

The script installs PyInstaller into its own venv in `%LOCALAPPDATA%\GigDiceTracker-build`, outside the project so OneDrive can't lock it. It then creates `dist\GigDiceTracker.exe`, a single file.
Hand over only that file.

Using the exe:
- **Double-click** it. A console window shows the addresses and the control panel opens in the browser. Close the window to stop the tracker.
- **In OBS:** add a Browser source with `http://localhost:8080/overlay` (1920×1080). Add the control panel as a custom browser dock with `http://localhost:8080/control`.
- **Default access:** the exe only listens on this PC, so nobody else can control it. The game is saved in `%LOCALAPPDATA%\GigDiceTracker`, so the exe can sit anywhere (Downloads, Desktop, …).
- **Options:** put these on a shortcut (Properties → Target) or use them on the command line:
  - `--lan` lets other devices in the network connect, e.g. a phone as the control panel. The console shows the phone address.
  - `--key SECRET` sets a control key. It is recommended with `--lan`, and it enables the player links for remote play.
  - `--port 9000` uses another port, if 8080 is taken.
  - `--no-browser` doesn't open the control panel on start.

Windows SmartScreen or an antivirus may warn about the exe, because it is unsigned. This is common for PyInstaller builds.
Click **More info → Run anyway**.

## Pages

- `/control`: the control panel, laid out for a phone. A new match starts with choosing the stage with a switch (**Swiss** or **Knockout**), optionally ticking **Untimed**, and then tapping **Best of 1** or **Best of 3**. In a Best of 3, **Next game** appears after each game, and from game 2 on the loser of the previous game chooses who goes first, with no roll-off. The overlay shows the format, game number, score and win pips. In knockout, the higher seed chooses who goes first in game 1, and the host enters that choice. In Swiss, game 1 starts with a **d20 roll-off**: each player rolls a d20, and ties roll again. The higher roll chooses who goes first. The overlay shows both d20s rolling, then announces the choice. Nothing can be rolled in until a choice is made. Tap a fixer die to roll it in. It rolls straight away, and **Undo** takes back a wrong tap. Tap a Gig to change its value, steal it, swap it, or send it back to the fixer area. **End turn** and **Undo** are in the top bar. Names, overtime and New game are in the ⋯ menu.
- `/overlay`: OBS browser source. The background is transparent. Suggested size: 1920×300.
  - `?player=1` or `?player=2` shows one panel only. Use two browser sources to place each player freely.
  - `&align=right` mirrors a single panel.
  - `&fixer=0` hides the fixer row. `&scale=1.3` changes the size. `&opacity=0.8` sets how see-through the panel backgrounds are, from 0 to 1 (default 0.94). `&bg=1` adds a dark backdrop for previewing.

## Player links (remote play)

With `CONTROL_KEY` set, the host (the control key) opens the control panel's **⋯ menu → Share player links**.
That section has one link for each player. A player who opens their link can only play their own side:
- roll in their own fixer dice and end their own turn
- set or adjust any Gig, the rival's included (card effects)
- steal the rival's Gigs, swap, send their own Gigs back to the fixer, and do the roll-off
- choose who goes first, when it's their choice
- set their own name
- pause the clock and stop the sideboard timer
- undo their own last action, as long as nothing happened after it

These stay with the host:
- choosing the format
- Next game and New match
- clearing a result
- forcing overtime
- undoing anything

Every pause is logged with who pressed it. The player links change with every **New match**, so old links stop working.
After a finished match, **Rematch** starts a new match with the same format, names and player links.

Right-clicking a Gig (long-press on phones) steals it right away. The host can do this on either side; a player only on the rival's Gigs.
The browser remembers one key per site: if you're the host and want to try a player link, open it in a private window.

## Match timer

The times and the round-end procedure follow the official [Tournament Rules](https://cyberpunktcg.com/tournament-rules), section 3.4.5 (as of 3 December 2026).

| Stage | Best of 1 | Best of 3 (whole match) |
|---|---|---|
| Swiss | 30 min | 50 min |
| Knockout (single elimination) | 55 min | 75 min |

- **Untimed:** tick this when choosing the format, e.g. for finals at regionals. There is no match clock and no round-end procedure, so games are played to a normal win. The sideboard timer still runs. Rematch keeps the setting.
- The clock starts when game 1 begins and keeps running between games.
- The clock is shown in the control panel, with **Pause/Resume**, and in the overlay's centre column. `/overlay?show=timer` shows only the clock.
- **Match-end procedure:** when time runs out, the current turn is finished, then 3 more turns are played. At the end of the last turn, a player with 7+ Gigs wins the game. Otherwise a Swiss game is a draw. The normal win at the start of a turn and overtime still apply during these turns.
- **Knockout has no draws:** if nobody has 7+ Gigs at the end of the last turn, play goes on until one player has more Gigs than the other. The tracker checks this right at the end of that turn and after every action from then on. If time is up and the match stands 1–1, the deciding game is still played: its first turn counts as the current turn, followed by the 3 extra turns. The rules don't cover that case, so a judge may decide differently.
- In Swiss, once time is up, there are no further games, and the match is decided on standing. For example, 1–0 followed by a draw means the player on 1 wins the match. An equal standing is a match draw. If time runs out between games, the match ends on the current standing.
- Undo never turns the clock back.
- **Sideboard timer (3 minutes, information only).** In a Best of 1 it runs before the match, from choosing the format until the first player is chosen. In a Best of 3 it runs after each game until **Next game**. It's shown in the control panel, with a **Stop** button, and as a yellow badge in the overlay. The match clock keeps running while players sideboard.

## Reverse proxy (nginx)

Live updates use Server-Sent Events on `/events`. Proxy it without buffering:

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_read_timeout 1h;
}
```

## Rules it enforces

- Only the player whose turn it is can roll in a Gig, once per turn. **End turn** stays locked until they have, unless their fixer area is already empty.
- The d20 is always rolled in last. Values stay between 1 and the die's number of sides, and an adjustment to the current value is rejected.
- At the start of a turn, a player with 7+ Gigs wins.
- Overtime starts after two consecutive turns in which both fixer areas began empty. From then on, 7+ Gigs wins immediately.
- Street Cred is the sum of a player's Gig values, or "–" (Null) when they have no Gigs. Value-pairs are marked with ◆.
- Stolen dice keep their original owner's colour and show a `P1` or `P2` tag.
