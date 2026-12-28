# Phosphor Count

A small always-on-top **boss respawn timer** with the same CRT-terminal look and 18 color palettes
as [Phosphor XP](https://github.com/Codedheart/PhosphorXP). One countdown per channel. It's just a
timer: it never reads the screen or touches the game.

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" width="800" alt="Demo of Phosphor Count: starting a timer, a boss coming back up, switching bosses and sharing timers with a group"></a>
  <br>
  <a href="docs/demo.mp4">Watch it in full quality</a>
</p>

## Download (no Python needed)

**[⬇ Download the latest version](../../releases/latest)**, then grab **`PhosphorCount-windows.zip`**
under *Assets*. Right-click it, **Extract All…**, then double-click **`PhosphorCount.exe`**. If Windows
says "Windows protected your PC", click **More info**, then **Run anyway**.

## At a glance

<p align="center">
  <a href="docs/infographic.png"><img src="docs/infographic.png" width="640" alt="How to read a Phosphor Count timer, what each button does, and how to host a group session. The same information is written out below."></a>
</p>

## Bosses

The row under the header picks which boss you're timing: **Mushmom**, **Zombie Mushmom**,
**Stumpy**, **Shade**, **Rotting Mushmom** or **King Clang**. Click it for a dropdown (it shows how many timers each
boss has and how many are up), or scroll the mouse wheel over it to flip through them.

- Each boss has its own list, so Ch. 25 can have a Mushmom timer and a Shade timer at once.
- The kill button on every row is that boss's icon, so you can tell at a glance which list
  you're in: an orange, grey or blue mushroom (Mushmom, Zombie Mushmom, Rotting Mushmom),
  a ghost (Shade), a leafless tree (Stumpy) or a hermit crab (King Clang).
- Alerts work for every boss, not just the one on screen. **+n UP** on the right of the boss row
  counts timers that are up on the other bosses.
- **Respawn time** (right-click) is set per boss.
- Timed them under the wrong boss? Right-click > **Move these ... timers to** moves the whole
  list to another boss, countdowns and all (in a group, for everyone).
- **Clear all timers...** and the copied status line (`Shade Ch. 25 is ready in 12 minutes.`)
  apply to the boss on screen.

## How it works

| | |
|---|---|
| **+** | Add a timer. It appears at the bottom as **Ch. 0** with the number ready to type |
| **Ch. 0** (click it) | Edit the channel number in place: type 0-100, **Enter** to save, **Esc** to cancel. Up/Down arrows or the mouse wheel step it by one |
| **Boss icon** | The boss died: start (or restart) the respawn countdown |
| **Copy** (two pages) | Copy a status line to paste in chat: `Ch. 25 is ready in 12 minutes.` or `Ch. 10 is overtime by 45 seconds.` (seconds under a minute, otherwise minutes) |
| **X** (hold 3 s) | Delete the timer. A red bar fills while you hold; let go early to cancel |
| **BY CH / BY TIME** | Toggle sorting: by channel number, or by time left (most time left at the top, overdue at the bottom, not-started after that) |
| Drag empty space | Move the window |
| Right-click > **Clear all timers...** | **REMOVE ALL** deletes every row; **RESET TIMES** keeps the channels and sets them all back to `--:--`. In a group session this applies for everyone |
| Right-click | Menu: respawn time, warning highlight, opacity, color palette, hide from screen capture, check for updates, open settings folder, exit |
| Mouse wheel | Scroll when you have more timers than fit (12 rows by default) |

- Timers don't start on their own. Press the boss icon when the boss dies.
- When a countdown reaches zero, the row flashes and the header says **CH. n BOSS IS UP**. It then
  keeps counting in red (`-00:01`, `-00:02`…) until you press the boss icon again.
- The respawn time defaults to **80 minutes**. Changing it in the menu applies to the next kill, so
  timers already running keep their length.
- In its last 5 minutes a timer turns the palette's warning color (change or turn off in the menu).
- A new timer stays at the bottom until you give it a channel, then it sorts into place.
- Only one timer per channel: picking a channel that's already listed shows **CH. n IN USE**.
- Clicking the window never takes focus from the game, except while you're typing a channel number.
- Timers keep running while the app is closed. They're saved with your settings in
  `%APPDATA%\PhosphorCount\config.json`.

## Group sessions

Hunt with friends on one shared set of timers.

- Right-click > **Host a group session...**. If you already have timers, choose **BRING MY n**
  to copy them into the group, or **START CLEAN** for an empty list. You get a 6-letter code like `ZEC 43W`.
- Friends right-click > **Join a group session...** and type the code.
- Everyone sees the same list. Adding, editing, killing and deleting all sync within about a second.
- **First kill press wins.** The server only accepts a kill if that timer wasn't reset in the
  last 10 seconds, so if several people press it at once, one counts and the rest see
  **CH. n JUST RESET**.
- Kill times come from the server's clock, so everyone's countdown matches even if a PC clock is off.
- Your own timers are put aside while you're in a group (bringing them copies them) and come
  back unchanged when you leave.
- **Leave group session** just stops following it. **End session for everyone** deletes it.
  A session nobody touched for 12 hours can't be joined any more.
- If you close the app while in a session, it rejoins that session next time (if it's still going).
- Anyone with the code can change the timers, so only share it with your group.

### Setting up the group server (once, free)

Group sessions use a free Firebase Realtime Database. Only the person who builds the app does this.

1. Go to [console.firebase.google.com](https://console.firebase.google.com), sign in with a Google
   account and **Create a project** (any name, e.g. `phosphor-count`). Analytics isn't needed.
2. In the project, open **Build > Realtime Database > Create Database**. Pick a location near your
   group and choose **Start in locked mode**.
3. Open the **Rules** tab, replace everything with the contents of
   [`firebase-rules.json`](firebase-rules.json), and click **Publish**.
4. Copy the database URL from the **Data** tab, e.g.
   `https://phosphor-count-default-rtdb.firebaseio.com`, and put it in `DEFAULT_SERVER` in
   `phosphor/sync.py`. Builds made after that have group sessions built in.
   To try it before rebuilding, set `"group_server"` to that URL in your `config.json`.

The free plan allows 100 people connected at once and far more data than timers will ever use.

## Updates

When the downloaded app starts, it checks GitHub first. If there's a newer release it installs
it right away (download, check, close, swap in the new files, reopen) before it rejoins your group;
your timers are saved and come back. While it's running it only looks once an hour and never
installs by itself: the header shows **UPDATE v1.x >**, and the update goes in next time you start
it (or click it, then **INSTALL**). If anything goes wrong it puts the
old version back. Right-click has **Check for updates** and an option to turn automatic checks off.

Timers and settings are stored in `%APPDATA%\PhosphorCount`, not in the app folder, so updates
never touch them.

The app has to be able to change its own folder, so keep it somewhere you own, like
**Documents** or the **Desktop**. If it's in Program Files (or was opened straight from inside the
zip) it tells you that and where to move it instead of trying.

Releasing: push a tag like `v1.3`. The version shown in the app comes from that tag.

## Run from source

Needs Python 3.10+ from [python.org](https://www.python.org/downloads/) (standard library only, no
packages). Double-click **`run.bat`**. The first run fetches the VT323 font; without it the app
falls back to Lucida Console.

## Build the no-Python zip

- **On GitHub:** push a tag like `v1.0`, and the *Build Windows release* workflow attaches
  `PhosphorCount-windows.zip` to a new Release. *Actions > Build Windows release > Run workflow*
  makes a test build without releasing.
- **Locally:** double-click **`build.bat`**.

Tests: `python -m pytest -q tests`

## Credits

VT323 font by Peter Hull, SIL Open Font License (downloaded at build time).
