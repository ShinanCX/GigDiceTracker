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

## Pages

- `/control`: the control panel, laid out for a phone. Every new game starts in a setup step: pick **"<name> starts"** or **🎲 Random**. The overlay announces the choice, and nothing can be rolled until a choice is made. Tap a fixer die to roll it in. It rolls straight away, and **Undo** takes back a wrong tap. Tap a Gig to change its value, steal it, swap it, or send it back to the fixer area. **End turn** and **Undo** are in the top bar. Names, overtime and New game are in the ⋯ menu.
- `/overlay`: OBS browser source. The background is transparent. Suggested size: 1920×300.
  - `?player=1` or `?player=2` shows one panel only. Use two browser sources to place each player freely.
  - `&align=right` mirrors a single panel.
  - `&fixer=0` hides the fixer row. `&scale=1.3` changes the size. `&opacity=0.8` sets how see-through the panel backgrounds are, from 0 to 1 (default 0.94). `&bg=1` adds a dark backdrop for previewing.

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

- The d20 is always rolled in last. Values stay between 1 and the die's number of sides, and an adjustment to the current value is rejected.
- At the start of a turn, a player with 7+ Gigs wins.
- Overtime starts after two consecutive turns in which both fixer areas began empty. From then on, 7+ Gigs wins immediately.
- Street Cred is the sum of a player's Gig values, or "–" (Null) when they have no Gigs. Value-pairs are marked with ◆.
- Stolen dice keep their original owner's colour and show a `P1` or `P2` tag.
