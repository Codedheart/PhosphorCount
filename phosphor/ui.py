"""The always-on-top CRT boss-timer window (Tkinter, stdlib only)."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
import tkinter.font as tkfont
from pathlib import Path

from . import bosses, chanmenu, exchange, sync, themes, updater, winapi
from .config import APP_NAME, Config, data_dir
from .version import VERSION
from .timers import (CH_MAX, SORT_CHANNEL, SORT_TIME, Board, channel_text_ok, fmt_clock,
                     in_cooldown, status_text)

ASSETS = Path(__file__).parent / "assets"
HOLD_SEC = 3.0        # hold the X this long to delete a timer
ALERT_SEC = 8.0       # how long a row flashes when its boss is due
TICK_MS = 200
UPDATE_CHECK_MS = 3600 * 1000           # while open: look for a newer release hourly (just a notice)
MARK_MS = 50                            # how often the channel menu's borders are brought up to date
MARK_UP, MARK_UNKNOWN = "#00C82B", "#FFD000"     # borders there: boss is up / no idea, worth a look
MARK_CLEAR = "#010203"                  # see-through
STARTUP_UPDATE_SEC = 60                 # at launch: give up updating after this long and carry on
PENDING_SEC = 6.0     # how long our own group edits are trusted before the server echoes them

# 8x8 pixel icons, drawn as rectangles so they scale and follow the palette
CROSS = ["##....##",
         "###..###",
         ".######.",
         "..####..",
         "..####..",
         ".######.",
         "###..###",
         "##....##"]
COPY = ["#####...",
        "#...#...",
        "#..#####",
        "#..#...#",
        "#..#...#",
        "####...#",
        "...#...#",
        "...#####"]
CARET = ["#####",
         ".###.",
         "..#.."]
PLUS = ["...##...",
        "...##...",
        "...##...",
        "########",
        "########",
        "...##...",
        "...##...",
        "...##..."]


def _mix(a: str, b: str, t: float) -> str:
    """Blend two #RRGGBB colours (t=0 -> a, t=1 -> b)."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


def _runs(bitmap: list[str], mark: str = "#"):
    """(row, start, length) for each horizontal run of '#', so an icon is a handful of rects."""
    for y, line in enumerate(bitmap):
        x = 0
        while x < len(line):
            if line[x] == mark:
                s = x
                while x < len(line) and line[x] == mark:
                    x += 1
                yield y, s, x - s
            else:
                x += 1


def _timers(n: int, verb: bool = False) -> str:
    """'3 TIMERS' for headers, '3 timers are' for sentences."""
    if verb:
        return "1 timer is" if n == 1 else f"{n} timers are"
    return f"{n} TIMER{'S' if n != 1 else ''}"


def _by_channel(rows) -> dict[tuple, tuple]:
    return {(r.boss, r.channel): (r.killed_at, r.duration) for r in rows}


def _differs(a: tuple, b: tuple) -> bool:
    """Another kill or respawn time, rather than the group's clock being measured again."""
    if a[0] is None or b[0] is None:
        return a != b
    return abs(a[0] - b[0]) > 1.5 or a[1] != b[1]


class App:
    def __init__(self) -> None:
        winapi.set_dpi_aware()
        self.cfg = Config()
        if not bosses.valid(self.cfg.get("boss")):
            self.cfg["boss"] = bosses.DEFAULT
        self.solo_boards = self._load_solo(self.cfg.get("timers"))   # your own timers, per boss
        self.grp_boards: dict[str, Board] | None = None             # a group session's, per boss
        if self.cfg["sort"] not in (SORT_CHANNEL, SORT_TIME):
            self.cfg["sort"] = SORT_CHANNEL

        self.status = ""
        self.status_until = 0.0
        self.blink = False
        self.hover: tuple | None = None          # (kind, uid) under the mouse
        self.hold: tuple[int, float] | None = None   # (uid, started) while X is held
        self.editing: int | None = None          # uid whose channel is being typed
        self.pulse: dict[int, float] = {}        # uid -> until (skull press feedback)
        self.copied: dict[int, float] = {}       # uid -> until (copy press feedback)
        self.alert: dict[int, float] = {}        # uid -> until (boss just became due)
        self.prev_rem: dict[int, float] = {}
        self.order: list[int] = []
        self.offset = 0
        self.hits: list[tuple] = []
        self._drag = None
        self._menu_open = False
        self._rows_shown = -1
        self.upd_q: "queue.Queue[tuple]" = queue.Queue()
        self.update_rel: updater.Release | None = None   # newer release found on GitHub
        self.update_busy: str | None = None              # header text while downloading
        self.dialog: Dialog | None = None
        self._closing = False
        self.grp_q: "queue.Queue[tuple]" = queue.Queue()
        self.group: sync.Session | None = None      # joined group session
        self.grp_state = ""                         # "", "joining", "live", "reconnecting"
        self.pend_keep: dict[tuple, float] = {}     # (boss, channel) -> until: our adds not echoed yet
        self.pend_skip: dict[tuple, float] = {}     # (boss, channel) -> until: our deletes not echoed yet
        self.share: sync.Share | None = None        # a share code of ours that's open
        self.share_boards = None                    # the lists it hands out (solo or that group's)
        self.share_boss: str | None = None          # one boss's timers, or None for all of them
        self.share_sent: dict[tuple, tuple] = {}    # what's under the code now
        self.share_seen = None                      # the room's "updated": changes when somebody takes a copy
        self.share_count = 0
        self.share_news = False                     # a copy was taken while another dialog was open
        self.share_busy = ""                        # header text while a code is made or read
        self.watcher: chanmenu.Watcher | None = None    # finds the game's channel menu, if turned on
        self.marks: Marks | None = None                 # the borders drawn on it
        self._badge_imgs: dict = {}

        self.root = tk.Tk()
        self.root.report_callback_exception = self._log_exc
        self.root.title(APP_NAME)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self._set_alpha()
        self.root.geometry(f"+{self._clamp_pos(int(self.cfg['x']), int(self.cfg['y']))}")
        self._fonts()

        self.canvas = tk.Canvas(self.root, highlightthickness=0, bd=0, cursor="fleur")
        self.canvas.pack(fill="both", expand=True)
        self.entry_var = tk.StringVar()
        vcmd = (self.root.register(channel_text_ok), "%P")
        self.entry = tk.Entry(self.canvas, textvariable=self.entry_var, font=self.f_mid, width=3,
                              relief="flat", bd=0, highlightthickness=0, validate="key", validatecommand=vcmd)
        for seq in ("<Return>", "<KP_Enter>"):
            self.entry.bind(seq, lambda e: self._end_edit(True))
        self.entry.bind("<Escape>", lambda e: self._end_edit(False))
        self.entry.bind("<FocusOut>", lambda e: self._end_edit(True))
        self.entry.bind("<Up>", lambda e: self._nudge_edit(1))
        self.entry.bind("<Down>", lambda e: self._nudge_edit(-1))
        self.entry.bind("<MouseWheel>", lambda e: self._nudge_edit(1 if e.delta > 0 else -1))

        c = self.canvas
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._b1_motion)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Motion>", self._motion)
        c.bind("<Leave>", self._leave)
        c.bind("<Button-3>", self._menu)
        c.bind("<MouseWheel>", lambda e: self._wheel(e, -1 if e.delta > 0 else 1))
        c.bind("<Button-4>", lambda e: self._wheel(e, -1))
        c.bind("<Button-5>", lambda e: self._wheel(e, 1))

        self._layout()
        self.root.after_idle(self._after_mapped)
        self.root.after(TICK_MS, self._tick)
        self.root.after(530, self._blink)
        self.root.after(2000, self._keep_on_top)
        self.root.after(MARK_MS, self._mark_tick)
        self._starting = True              # until the launch-time update check is done
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self._report_last_update()
        self.root.after(200, self._startup_update)

    def _rejoin(self) -> None:
        code = sync.normalize_code(str(self.cfg.get("group_code") or ""))
        if code and self._server():
            self.join_group(code, quiet=True)

    # ---------------------------------------------------------------- setup
    def _after_mapped(self) -> None:
        # Tk creates the real top-level HWND on first map; style it only after that
        self.root.update_idletasks()
        if not self.root.winfo_viewable():
            self.root.after(50, self._after_mapped)
            return
        self._apply_win_styles()

    def _log_exc(self, exc, val, tb) -> None:
        import traceback
        try:
            with (data_dir() / "error.log").open("a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(exc, val, tb)))
        except OSError:
            pass
        self.flash("INTERNAL ERROR - SEE error.log", 8)

    def _clamp_pos(self, x: int, y: int) -> str:
        vs = winapi.virtual_screen()
        if vs:
            l, t, w, h = vs
            x = min(max(x, l), l + w - 120)
            y = min(max(y, t), t + h - 60)
        return f"{x}+{y}"

    def _fonts(self) -> None:
        ttf = ASSETS / "VT323-Regular.ttf"
        if ttf.exists():
            winapi.add_private_font(str(ttf))
        fams = set(tkfont.families(self.root))
        if "VT323" in fams:
            fam, small, mid, big, bold = "VT323", 15, 17, 24, "normal"
        else:
            fam = next((f for f in ("Lucida Console", "Consolas", "Courier New", "DejaVu Sans Mono")
                        if f in fams), "TkFixedFont")
            small, mid, big, bold = 9, 10, 14, "bold"
        self.f_small = tkfont.Font(family=fam, size=small)
        self.f_mid = tkfont.Font(family=fam, size=mid)
        self.f_time = tkfont.Font(family=fam, size=big, weight=bold)

    @property
    def th(self) -> dict:
        return themes.get(self.cfg["theme"])

    def _set_alpha(self) -> None:
        self.root.attributes("-alpha", min(0.99, max(0.3, float(self.cfg["opacity"]))))

    def _apply_win_styles(self, can_focus: bool = False) -> None:
        hwnd = self.root.winfo_id()
        winapi.set_overlay_styles(hwnd, can_focus)
        self._set_alpha()
        winapi.exclude_from_capture(hwnd, bool(self.cfg["hide_from_capture"]))

    def _keep_on_top(self) -> None:
        self.root.after(2000, self._keep_on_top)
        if self._menu_open:
            return
        if self.root.state() != "withdrawn":
            self.root.attributes("-topmost", True)
            self.root.lift()

    # --------------------------------------------------------------- bosses
    @staticmethod
    def _load_solo(rows) -> dict[str, Board]:
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        def boss_of(r):
            return r.get("boss") if bosses.valid(r.get("boss")) else bosses.DEFAULT   # pre-1.5 rows: Mushmom
        return {b: Board.from_list([r for r in rows if boss_of(r) == b]) for b in bosses.IDS}

    @property
    def boss(self) -> str:
        return self.cfg["boss"]

    @property
    def boards(self) -> dict[str, Board]:
        return self.grp_boards if self.grp_boards is not None else self.solo_boards

    @property
    def board(self) -> Board:
        """The list on screen: the selected boss's, solo or group."""
        return self.boards[self.boss]

    def respawn_min(self, boss: str | None = None) -> float:
        per = self.cfg.get("respawn") if isinstance(self.cfg.get("respawn"), dict) else {}
        try:
            return max(1.0, float(per.get(boss or self.boss, self.cfg["respawn_min"])))
        except (TypeError, ValueError):
            return 80.0

    def set_respawn(self, boss: str, mins: int) -> None:
        per = dict(self.cfg.get("respawn") or {})
        per[boss] = mins
        self.set_cfg("respawn", per)

    def set_boss(self, boss: str) -> None:
        if not bosses.valid(boss) or boss == self.boss:
            return
        if self.editing is not None:
            self._end_edit(True)
        self.hold = None
        self.cfg["boss"] = boss
        self.cfg.save()
        self.offset = 0
        self._layout()

    def _wheel(self, e, step: int) -> None:
        if self.hh < e.y < self.y_rows - 2:       # over the boss selector: flip through bosses
            i = bosses.IDS.index(self.boss)
            self.set_boss(bosses.IDS[(i + step) % len(bosses.IDS)])
        else:
            self._scroll(step)

    def _badge_img(self, boss: str, color: str) -> tk.PhotoImage:
        """The boss icon as a small image, for menus."""
        k = (boss, color, self.th["bg"])
        if k not in self._badge_imgs:
            p = max(2, self.px)
            rows = bosses.ICONS[boss]
            shades = self._shades(color, bosses.ACCENTS.get(boss))
            im = tk.PhotoImage(master=self.root, width=len(rows[0]) * p + 4, height=len(rows) * p + 2)
            im.put(self.th["bg"], to=(0, 0, len(rows[0]) * p + 4, len(rows) * p + 2))
            for y, row, in enumerate(rows):
                for x, ch in enumerate(row):
                    if ch in shades:
                        im.put(shades[ch],
                               to=(2 + x * p, 1 + y * p, 2 + (x + 1) * p, 1 + (y + 1) * p))
            self._badge_imgs[k] = im
        return self._badge_imgs[k]

    def choose_boss(self) -> None:
        """Dropdown under the selector: each boss with its badge and how many of its timers are up."""
        th = self.th
        m = tk.Menu(self.root, tearoff=0, bg=th["bg"], fg=th["fg"], activebackground=th["glow"],
                    activeforeground=th["fg"], font=self.f_mid)
        bv = tk.StringVar(value=self.boss)
        now = self.now()
        for b, name in bosses.BOSSES:
            timers = self.boards[b].timers
            up = sum(1 for t in timers if t.running and t.remaining(now) <= 0)
            extra = f"   {len(timers)} timer{'s' if len(timers) != 1 else ''}" if timers else ""
            extra += f", {up} UP" if up else ""
            m.add_radiobutton(label=f" {name}{extra}  ", image=self._badge_img(b, th["late"] if up else th["fg"]),
                              compound="left", value=b, variable=bv, command=lambda b=b: self.set_boss(b))
        self._menu_vars = (bv,)
        x = self.root.winfo_rootx() + self.L
        y = self.root.winfo_rooty() + self.y_rows - 2
        self._menu_open = True
        m.bind("<Unmap>", lambda _e: self._menu_closed())
        winapi.foreground(self.root.winfo_id())
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()
            if winapi.IS_WIN:
                self._menu_closed()

    def save(self) -> None:
        # group timers live on the server; only your own are saved
        self.cfg["timers"] = [dict(r, boss=b) for b, bd in self.solo_boards.items() for r in bd.to_list()]
        self.cfg["group_code"] = self.group.code if self.group else ""
        self.cfg.save()

    # --------------------------------------------------------------- layout
    def _metrics(self) -> None:
        sm, md, tm = self.f_small, self.f_mid, self.f_time
        self.lh_s = sm.metrics("linespace")
        self.lh_m = md.metrics("linespace")
        self.lh_t = tm.metrics("linespace")
        self.px = max(2, round(self.lh_m / 11))
        self.isz = 8 * self.px
        self.L = 10
        self.bw, self.bh = bosses.W * self.px, bosses.H * self.px     # boss icon size
        self.rh = max(self.lh_t, self.bh + 6) + 3
        self.hh = max(self.lh_s, self.isz) + 8
        self.brow = max(self.lh_m, self.bh) + 6                     # boss selector row
        # columns: [Ch. 100] [  -00:00] [boss icon] [copy] [X]
        lab_w = md.measure("Ch. 100")
        time_w = tm.measure("-000:00")
        self.x_time = self.L + lab_w + 6 + time_w             # right edge of the countdown
        self.x_skull = self.x_time + 10
        self.x_copy = self.x_skull + self.bw + 8
        self.x_del = self.x_copy + self.isz + 12
        row_w = self.x_del + self.isz + 10
        head_w = self.L + sm.measure("PHOSPHOR-COUNT █") + 10 + sm.measure("BY TIME") + 8 + self.isz + 10
        sel_w = (self.L + self.bw + 8 + md.measure("ROTTING MUSHMOM ") + 5 * self.px + 14
                 + sm.measure("+88 UP") + 10)
        self.W = max(row_w, head_w, sel_w)
        self.R = self.W - 10

    def _max_rows(self) -> int:
        wa = winapi.work_area(self.root.winfo_id())
        screen_h = (wa[3] - wa[1]) if wa else self.root.winfo_screenheight()
        fit = max(3, (screen_h - 80 - self.hh - self.brow) // self.rh)
        try:
            want = int(self.cfg["max_rows"])
        except (TypeError, ValueError):
            want = 12
        return max(1, min(fit, want))

    def _layout(self) -> None:
        """Size the window for the current number of rows and redraw the static frame."""
        self._metrics()
        c, th = self.canvas, self.th
        n = len(self.board.timers)
        self.nvis = min(n, self._max_rows())
        self._rows_shown = n
        self.offset = max(0, min(self.offset, n - self.nvis))
        self.y_rows = self.hh + self.brow + 5
        H = self.y_rows + max(1, self.nvis) * self.rh + 6
        self.H = H
        W = self.W
        self.root.geometry(f"{W}x{H}")
        c.configure(width=W, height=H, bg=th["bg"])
        c.delete("all")
        c.create_rectangle(1, 1, W - 2, H - 2, outline=th["dim"])
        c.create_rectangle(3, 3, W - 4, H - 4, outline=th["glow"])
        c.create_line(self.L - 2, self.hh + 1, self.R + 2, self.hh + 1, fill=th["glow"], tags=("rule",))
        yb = self.hh + self.brow + 1
        c.create_line(self.L - 2, yb, self.R + 2, yb, fill=th["dim"], tags=("rule",))
        for yy in range(0, H, 3):
            c.create_line(0, yy, W, yy, fill=th["scan"], stipple="" if winapi.IS_WIN else "gray50",
                          tags=("scan",))
        self.entry.configure(bg=th["glow"], fg=th["fg"], insertbackground=th["fg"],
                             selectbackground=th["dim"], selectforeground=th["fg"],
                             disabledbackground=th["glow"], font=self.f_mid)
        self._render()

    # ------------------------------------------------------------- drawing
    def _text(self, x, y, text, font, color, anchor="w", glow=True) -> None:
        c = self.canvas
        if glow:
            for dx, dy in ((-1, 0), (1, 0), (0, 1)):
                c.create_text(x + dx, y + dy, text=text, font=font, anchor=anchor,
                              fill=self.th["glow"], tags=("dyn",))
        c.create_text(x, y, text=text, font=font, anchor=anchor, fill=color, tags=("dyn",))

    def _shades(self, color: str, accent: str | None = None, fade: float = 0.0) -> dict[str, str]:
        """The colour of each mark in an icon (see bosses.py). Without an accent of its own
        everything is drawn in shades of ``color``; ``fade`` sinks the accent into the background."""
        bg, accent = self.th["bg"], accent or color
        return {"#": color, "o": _mix(color, bg, 0.45), "c": _mix(accent, bg, fade),
                "k": _mix(_mix(accent, bg, 0.45), bg, fade), "w": _mix(_mix(accent, "#FFFFFF", 0.65), bg, fade)}

    def _icon(self, bitmap, x, y, color, accent: str | None = None, fade: float = 0.0) -> None:
        p = self.px
        for mark, col in self._shades(color, accent, fade).items():
            for row, start, length in _runs(bitmap, mark):
                # Tk doesn't fill the right and bottom edge itself, so these meet without gaps
                self.canvas.create_rectangle(x + start * p, y + row * p, x + (start + length) * p,
                                             y + (row + 1) * p, fill=col, width=0, tags=("dyn", "icon"))

    def _boss_icon(self, boss: str, x, y, color, state: str = "") -> None:
        """Boss icon; state 'pulse' / 'cooldown' tints its fixed colour to match."""
        accent = bosses.ACCENTS.get(boss)
        if accent and state == "pulse":
            accent = color
        self._icon(bosses.ICONS[boss], x, y, color, accent, fade=0.6 if state == "cooldown" else 0.0)

    def _fit(self, text: str, room: int, font) -> str:
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + "…") > room:
            text = text[:-1]
        return text + "…"

    def _current_order(self, now: float) -> list[int]:
        ids = [t.uid for t in self.board.ordered(self.cfg["sort"], now)]
        if self.editing is not None or self.hold is not None:
            # don't shuffle rows under the mouse / the text box mid-action
            keep = [u for u in self.order if u in ids]
            ids = keep + [u for u in ids if u not in keep]
        self.order = ids
        return ids

    def _render(self) -> None:
        c, th = self.canvas, self.th
        now_w, now_m = self.now(), time.monotonic()
        if len(self.board.timers) != self._rows_shown:
            self._layout()
            return
        c.delete("dyn")
        self.hits = []
        L, R, px, isz = self.L, self.R, self.px, self.isz

        # header: title (or a status message), sort toggle, add button
        hy = 4 + self.hh // 2
        x_plus = R - isz
        self._hit(x_plus - 3, hy - isz // 2 - 3, R + 3, hy + isz // 2 + 3, "add")
        self._icon(PLUS, x_plus, hy - isz // 2, th["fg"] if self.hover == ("add", None) else th["mid"])
        sort_txt = "BY CH" if self.cfg["sort"] == SORT_CHANNEL else "BY TIME"
        x_sort = x_plus - 8
        sw = self.f_small.measure(sort_txt)
        self._hit(x_sort - sw - 3, 4, x_sort + 3, self.hh, "sort")
        self._text(x_sort, hy, sort_txt, self.f_small,
                   th["fg"] if self.hover == ("sort", None) else th["mid"], anchor="e", glow=False)
        room = x_sort - sw - 10 - L
        if now_m < self.status_until:
            self._text(L, hy, self._fit(self.status, room, self.f_small), self.f_small, th["warn"],
                       glow=False)
        elif self.update_busy:
            self._text(L, hy, self._fit(self.update_busy, room, self.f_small), self.f_small, th["warn"],
                       glow=False)
        elif self.share_busy:
            self._text(L, hy, self._fit(self.share_busy, room, self.f_small), self.f_small, th["warn"],
                       glow=False)
        elif self.share:
            txt = self._fit(f"SHARE {self.share.code}", room, self.f_small)
            self._hit(L - 3, 4, L + self.f_small.measure(txt) + 3, self.hh, "share")
            self._text(L, hy, txt, self.f_small,
                       th["fg"] if self.hover == ("share", None) else th["warn"], glow=False)
        elif self.update_rel:
            txt = self._fit(f"UPDATE {self.update_rel.tag} >", room, self.f_small)
            self._hit(L - 3, 4, L + self.f_small.measure(txt) + 3, self.hh, "update")
            self._text(L, hy, txt, self.f_small,
                       th["fg"] if self.hover == ("update", None) else th["warn"], glow=False)
        elif self.group or self.grp_state == "joining":
            if self.grp_state == "live":
                txt, col = f"GROUP {self.group.code}", th["fg"] if self.hover == ("group", None) else th["mid"]
            elif self.grp_state == "joining":
                txt, col = "JOINING GROUP...", th["warn"]
            else:
                txt, col = "RECONNECTING...", th["warn"]
            txt = self._fit(txt, room, self.f_small)
            if self.group:
                self._hit(L - 3, 4, L + self.f_small.measure(txt) + 3, self.hh, "group")
            self._text(L, hy, txt, self.f_small, col, glow=False)
        else:
            self._text(L, hy, f"PHOSPHOR-COUNT {'█' if self.blink else ' '}", self.f_small, th["dim"],
                       glow=False)

        # boss selector: badge + name + caret, and how many timers are up on the other bosses
        by = self.hh + 2 + self.brow // 2
        hov = self.hover == ("boss", None)
        sel_col = th["fg"] if hov else th["mid"]
        self._boss_icon(self.boss, L, by - self.bh // 2, sel_col)
        name = bosses.NAMES[self.boss].upper()
        xn = L + self.bw + 8
        self._text(xn, by, name, self.f_mid, sel_col)
        xc = xn + self.f_mid.measure(name) + 6
        self._icon(CARET, xc, by - px, sel_col)
        self._hit(L - 3, self.hh + 2, xc + 5 * px + 3, self.hh + self.brow, "boss")
        others_up = sum(1 for b, bd in self.boards.items() if b != self.boss
                        for t in bd.timers if t.running and t.remaining(now_w) <= 0)
        if others_up:
            txt = f"+{others_up} UP"
            self._hit(R - self.f_small.measure(txt) - 3, self.hh + 2, R + 3, self.hh + self.brow, "boss")
            self._text(R, by, txt, self.f_small, th["late"], anchor="e", glow=False)

        order = self._current_order(now_w)
        self._check_alerts(now_w, now_m)
        if not order:
            self._text(self.W // 2, self.y_rows + self.rh // 2, "CLICK + TO ADD A CHANNEL",
                       self.f_small, th["dim"], anchor="center", glow=False)
        soon = max(0, float(self.cfg.get("soon_min") or 0)) * 60
        flash_on = int(now_m * 4) % 2 == 0
        for i, uid in enumerate(order[self.offset:self.offset + self.nvis]):
            t = self.board.get(uid)
            y0 = self.y_rows + i * self.rh
            yc = y0 + (self.rh - 3) // 2
            rem = t.remaining(now_w)
            alerting = self.alert.get(uid, 0) > now_m

            # channel label
            hov = self.hover == ("label", uid)
            lab_col = th["fg"] if hov else (th["dim"] if t.fresh else th["mid"])
            lab_w = self.f_mid.measure("Ch. 100")
            self._hit(L - 3, y0, L + lab_w, y0 + self.rh - 3, "label", uid)
            if self.editing == uid:
                self._text(L, yc, "Ch.", self.f_mid, th["fg"])
                self.entry.place(x=L + self.f_mid.measure("Ch. "), y=yc - self.lh_m // 2,
                                 width=self.f_mid.measure("1000"), height=self.lh_m)
            else:
                self._text(L, yc, f"Ch. {t.channel}", self.f_mid, lab_col)

            # countdown
            if rem is None:
                col = th["dim"]
            elif rem <= 0:
                col = th["late"] if not alerting or flash_on else th["fg"]
            elif soon and rem <= soon:
                col = th["warn"]
            else:
                col = th["fg"]
            self._text(self.x_time, yc, fmt_clock(rem), self.f_time, col, anchor="e")

            # boss icon (boss killed: start the timer), copy, and X (hold to delete)
            iy = yc - isz // 2
            self._hit(self.x_skull - 3, y0, self.x_skull + self.bw + 3, y0 + self.rh - 3, "kill", uid)
            state = ""
            if self.pulse.get(uid, 0) > now_m:
                sk, state = th["warn"], "pulse"
            elif in_cooldown(t, now_w, self._cooldown()):
                sk, state = th["dim"], "cooldown"     # locked for a few seconds after a kill
            elif self.hover == ("kill", uid):
                sk = th["fg"]
            else:
                sk = th["mid"]
            self._boss_icon(self.boss, self.x_skull, yc - self.bh // 2, sk, state)
            self._hit(self.x_copy - 3, y0, self.x_copy + isz + 3, y0 + self.rh - 3, "copy", uid)
            if self.copied.get(uid, 0) > now_m:
                cc = th["warn"]
            elif self.hover == ("copy", uid):
                cc = th["fg"]
            else:
                cc = th["mid"]
            self._icon(COPY, self.x_copy, iy, cc)
            held = self.hold is not None and self.hold[0] == uid
            self._hit(self.x_del - 3, y0, self.x_del + isz + 3, y0 + self.rh - 3, "del", uid)
            xc = th["late"] if held else (th["fg"] if self.hover == ("del", uid) else th["dim"])
            self._icon(CROSS, self.x_del, iy, xc)

            # bottom rule doubles as a respawn progress bar / delete progress bar.
            # Tagged "bar" so it's drawn above the scanlines: a 1-pixel line that lands on a
            # scanline row would otherwise vanish.
            yb = y0 + self.rh - 2
            c.create_line(L, yb, R, yb, fill=th["glow"], tags=("dyn", "bar"))
            frac = t.fraction(now_w)
            if held:
                p = min(1.0, (now_m - self.hold[1]) / HOLD_SEC)
                c.create_rectangle(L, yb - 1, L + int((R - L) * p), yb + 1, fill=th["late"], width=0,
                                   tags=("dyn", "bar"))
            elif frac is not None and frac > 0:
                c.create_line(L, yb, L + int((R - L) * frac), yb, fill=th["dim"], tags=("dyn", "bar"))
            elif rem is not None and rem <= 0:
                c.create_line(L, yb, R, yb, fill=th["late"] if (not alerting or flash_on) else th["glow"],
                              tags=("dyn", "bar"))
            if alerting and flash_on:
                c.create_rectangle(L - 5, y0, R + 5, y0 + self.rh - 2, outline=th["late"], tags=("dyn",))

        # scroll indicator when the list is taller than the window
        n = len(order)
        if n > self.nvis > 0:
            top, bot = self.y_rows, self.y_rows + self.nvis * self.rh - 3
            span = bot - top
            a = top + span * self.offset // n
            b = top + span * (self.offset + self.nvis) // n
            c.create_rectangle(self.W - 7, a, self.W - 6, b, fill=th["dim"], width=0, tags=("dyn", "bar"))
        if self.editing is None:
            self.entry.place_forget()
        c.tag_raise("scan")
        c.tag_raise("rule")      # thin lines stay above the scanlines so they never disappear
        c.tag_raise("bar")
        c.tag_raise("icon")      # buttons stay solid so they're easy to read and hit

    def _hit(self, x0, y0, x1, y1, kind, uid=None) -> None:
        self.hits.append((x0, y0, x1, y1, kind, uid))

    def _hit_at(self, x, y) -> tuple | None:
        for x0, y0, x1, y1, kind, uid in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return kind, uid
        return None

    def _check_alerts(self, now_w: float, now_m: float) -> None:
        live = set()
        for boss, t in ((b, t) for b, bd in self.boards.items() for t in bd.timers):
            live.add(t.uid)
            r = t.remaining(now_w)
            if r is None:
                self.prev_rem.pop(t.uid, None)
                continue
            prev = self.prev_rem.get(t.uid)
            if prev is not None and prev > 0 >= r:
                self.alert[t.uid] = now_m + ALERT_SEC
                self.flash(f"{bosses.SHORT[boss]} CH.{t.channel} UP", ALERT_SEC)
            self.prev_rem[t.uid] = r
        for d in (self.prev_rem, self.alert, self.pulse, self.copied):
            for uid in [u for u in d if u not in live]:
                d.pop(uid, None)

    def flash(self, msg: str, seconds: float = 4.0) -> None:
        self.status = msg
        self.status_until = time.monotonic() + seconds

    def _blink(self) -> None:
        self.root.after(530, self._blink)
        self.blink = not self.blink

    def _tick(self) -> None:
        if self._closing:
            return
        try:
            self._drain_updates()
            self._drain_group()
            self._update_share()
            if not self._closing:
                self._render()
        except Exception:
            self._log_exc(*sys.exc_info())
        finally:
            if not self._closing:
                self.root.after(TICK_MS, self._tick)

    # -------------------------------------------------------------- mouse
    def _press(self, e) -> None:
        hit = self._hit_at(e.x, e.y)
        if self.editing is not None and hit != ("label", self.editing):
            self._end_edit(True)
            hit = self._hit_at(e.x, e.y)
        if hit is None:
            self._drag = (e.x, e.y)
            return
        kind, uid = hit
        if kind == "add":
            self.add_timer()
        elif kind == "sort":
            self.set_sort(SORT_TIME if self.cfg["sort"] == SORT_CHANNEL else SORT_CHANNEL)
        elif kind == "label":
            self._start_edit(uid)
        elif kind == "kill":
            self.kill(uid)
        elif kind == "copy":
            self.copy_status(uid)
        elif kind == "update":
            self.offer_update()
        elif kind == "share":
            self.share_dialog()
        elif kind == "group":
            self.group_dialog()
        elif kind == "boss":
            self.choose_boss()
        elif kind == "del":
            self.hold = (uid, time.monotonic())
            self._hold_tick()

    def _b1_motion(self, e) -> None:
        if self._drag:
            self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")
        elif self.hold and self._hit_at(e.x, e.y) != ("del", self.hold[0]):
            self._cancel_hold()

    def _release(self, _e) -> None:
        if self._drag:
            self._drag = None
            if self.root.winfo_viewable():
                self.cfg["x"], self.cfg["y"] = self.root.winfo_rootx(), self.root.winfo_rooty()
            self.cfg.save()
        if self.hold:
            self._cancel_hold()

    def _motion(self, e) -> None:
        hit = self._hit_at(e.x, e.y)
        if hit != self.hover:
            self.hover = hit
            self.canvas.configure(cursor="hand2" if hit else "fleur")
            self._render()

    def _leave(self, _e) -> None:
        if self.hover is not None:
            self.hover = None
            self.canvas.configure(cursor="fleur")
        if self.hold and not self._drag:
            self._cancel_hold()
        self._render()

    def _scroll(self, step: int) -> None:
        n = len(self.board.timers)
        new = max(0, min(self.offset + step, n - self.nvis))
        if new != self.offset:
            if self.editing is not None:
                self._end_edit(True)
            self.offset = new
            self._render()

    # ------------------------------------------------------- hold-to-delete
    def _hold_tick(self) -> None:
        if not self.hold:
            return
        uid, started = self.hold
        if time.monotonic() - started >= HOLD_SEC:
            self.hold = None
            t = self.board.get(uid)
            self.board.remove(uid)
            if t and self.group and not t.fresh:
                self.pend_skip[(self.boss, t.channel)] = time.monotonic() + PENDING_SEC
                self.pend_keep.pop((self.boss, t.channel), None)
                self.group.delete(self.boss, t.channel)
            self.save()
            if t:
                self.flash(f"CH. {t.channel} DELETED", 3)
            self._render()
            return
        self._render()
        self.root.after(30, self._hold_tick)

    def _cancel_hold(self) -> None:
        uid, started = self.hold
        self.hold = None
        if time.monotonic() - started < HOLD_SEC:
            self.flash("HOLD X 3s TO DELETE", 3)
        self._render()

    # ------------------------------------------------------------- actions
    def add_timer(self) -> None:
        t = self.board.add()
        self.save()
        self._layout()
        # jump to the bottom so the new row is visible, then let them type its channel
        self.offset = max(0, len(self.board.timers) - self.nvis)
        self._render()
        self._start_edit(t.uid)

    def kill(self, uid: int) -> None:
        t = self.board.get(uid)
        if t is None:
            return
        if self.group and t.fresh:
            self.flash("SET THE CHANNEL FIRST", 3)
            return
        if not self.board.kill(uid, self.now(), self.respawn_min() * 60, self._cooldown()):
            self.flash(f"CH. {t.channel} JUST RESET", 2)
            return
        if self.group:
            # shown right away; the server stamps the real time (or refuses if someone beat us)
            self.group.kill(self.boss, t.channel, t.duration)
        self.pulse[uid] = time.monotonic() + 0.35
        self.alert.pop(uid, None)
        self.prev_rem.pop(uid, None)
        self.save()
        self._render()

    def move_timers_to(self, dst: str) -> None:
        """Move every timer on this boss's list to another boss (e.g. timed under the wrong one)."""
        src = self.boss
        if dst == src or not bosses.valid(dst) or not self.board.timers:
            return
        if self.editing is not None:
            self._end_edit(True)
        self.hold = None
        moved, skipped = self.board.transfer_to(self.boards[dst])
        if self.group and moved:
            until = time.monotonic() + PENDING_SEC
            for t in moved:
                self.pend_skip[(src, t.channel)] = until
                self.pend_keep.pop((src, t.channel), None)
                self.pend_keep[(dst, t.channel)] = until
            self.group.transfer(src, dst, [(t.channel, t.killed_at, t.duration) for t in moved])
        self.save()
        self.set_boss(dst)               # follow them, so you can see where they went
        msg = f"MOVED TO {bosses.SHORT[dst]}"
        if skipped:
            msg = f"{len(skipped)} KEPT: CH. ALREADY THERE"
        self.flash(msg, 5)
        self._render()

    def ask_clear(self) -> None:
        n = len(self.board.timers)
        if not n:
            return
        who = (f" for everyone in group {self.group.code}" if self.group else "")
        name = bosses.NAMES[self.boss]
        self._dialog(f"CLEAR {name.upper()} TIMERS?",
                     f"REMOVE ALL deletes all {n} {name} row{'s' if n != 1 else ''}{who}.\n"
                     "RESET TIMES keeps the channels and sets every countdown back to --:--.\n\n"
                     "Other bosses' timers aren't touched.",
                     [("REMOVE ALL", lambda: self.clear_all(False)),
                      ("RESET TIMES", lambda: self.clear_all(True)), ("CANCEL", None)])

    def clear_all(self, keep_channels: bool) -> None:
        if self.editing is not None:
            self._end_edit(False)
        self.hold = None
        until = time.monotonic() + PENDING_SEC
        if keep_channels:
            chans = self.board.reset_all()
            if self.group and chans:
                self.group.reset_all(self.boss, chans)
            self.alert.clear()
            self.prev_rem.clear()
            self.flash(f"{bosses.SHORT[self.boss]} TIMERS RESET", 3)
        else:
            chans = self.board.clear()
            if self.group:
                for ch in chans:
                    self.pend_skip[(self.boss, ch)] = until
                    self.pend_keep.pop((self.boss, ch), None)
                self.group.clear_all(self.boss, chans)
            self.offset = 0
            self.flash(f"{bosses.SHORT[self.boss]} CLEARED", 3)
        self.save()
        self._layout()

    def _cooldown(self) -> float:
        if self.group:
            return float(sync.COOLDOWN_SEC)   # the server enforces this one
        try:
            return max(0.0, float(self.cfg.get("kill_cooldown_sec", 10)))
        except (TypeError, ValueError):
            return 10.0

    def copy_status(self, uid: int) -> None:
        """Put e.g. 'Shade Ch. 25 is ready in 12 minutes.' on the clipboard, ready to paste in chat."""
        t = self.board.get(uid)
        if t is None:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(status_text(t, self.now(), bosses.NAMES[self.boss]))
        self.root.update_idletasks()
        self.copied[uid] = time.monotonic() + 0.6
        self.flash(f"COPIED CH. {t.channel}", 2)
        self._render()

    def set_sort(self, mode: str) -> None:
        self.cfg["sort"] = mode
        self.cfg.save()
        self._render()

    def set_cfg(self, key: str, value, relayout: bool = False) -> None:
        self.cfg[key] = value
        self.cfg.save()
        if key == "opacity":
            self._set_alpha()
        if key == "hide_from_capture":
            self._apply_win_styles()
            if self.marks:
                self.marks.style()
        if relayout:
            self._layout()
        else:
            self._render()

    # ------------------------------------------------- kill times by hand
    def ask_kill_times(self) -> None:
        if self.dialog:
            self.dialog.close()
        self.dialog = KillTimesDialog(self)

    def _clock_offset(self) -> float:
        """The lists' clock minus this PC's: zero, except in a group (those run on the server's)."""
        return self.group.offset if self.group else 0.0

    def put_timers(self, rows: list[exchange.Row]) -> None:
        """Add timers that are already running, replacing whatever is on their channels."""
        if not rows:
            return
        if self.editing is not None:
            self._end_edit(True)
        self.hold = None
        for uid in exchange.apply(rows, self.boards, self._clock_offset()):
            self.alert.pop(uid, None)
            self.prev_rem.pop(uid, None)            # already up: it's red, but it doesn't just now flash
        if self.group:
            until = time.monotonic() + PENDING_SEC
            for r in rows:
                self.pend_keep[(r.boss, r.channel)] = until
                self.pend_skip.pop((r.boss, r.channel), None)
            self.group.put_timers([(r.boss, r.channel, r.killed_at, r.duration) for r in rows])
        self.save()
        if not any(r.boss == self.boss for r in rows):
            self.set_boss(rows[0].boss)             # show where they went
        self._layout()

    # ----------------------------------------------------- export / import
    def _rows(self, boss: str | None = None, boards=None) -> list[exchange.Row]:
        """The timers on the lists in use (one boss's, or everyone's), in this PC's clock."""
        off = self._clock_offset()
        return [exchange.Row(b, t.channel, None if t.killed_at is None else t.killed_at - off, t.duration)
                for b, bd in (boards or self.boards).items() if boss in (None, b)
                for t in bd.timers if not t.fresh]

    def _ask_scope(self, verb: str, then) -> None:
        """Just this boss's timers or everyone's? Only asked if there's a difference."""
        n, everything = len(self._rows(self.boss)), len(self._rows())
        if not everything:
            self.flash("NO TIMERS TO EXPORT", 4)
        elif n in (0, everything):
            then(self.boss if n else None)
        else:
            boss = self.boss
            self._dialog(f"{verb} WHICH TIMERS?",
                         f"You have {bosses.NAMES[boss]} on screen, and timers for other bosses too.",
                         [(f"{bosses.SHORT[boss]} ({n})", lambda: then(boss)),
                          (f"ALL BOSSES ({everything})", lambda: then(None)), ("CANCEL", None)])

    def export_clipboard(self, boss: str | None) -> None:
        rows = self._rows(boss)
        self.root.clipboard_clear()
        self.root.clipboard_append(exchange.to_text(rows, time.time()))
        self.root.update_idletasks()
        self.flash(f"COPIED {_timers(len(rows))}", 4)

    def import_clipboard(self) -> None:
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""                               # empty, or a picture
        got = exchange.from_text(text, time.time(), self.boss, lambda b: self.respawn_min(b) * 60)
        notes = []
        if got.bad:
            lines = [f"  {b if len(b) <= 60 else b[:57] + '...'}" for b in got.bad[:6]]
            if len(got.bad) > 6:
                lines.append(f"  and {len(got.bad) - 6} more")
            notes.append(f"{_timers(len(got.bad), True)} incomplete and couldn't be read:\n" + "\n".join(lines))
        if got.missing:
            notes.append(f"The text starts with \"{got.expected} timers\", but {got.missing} of them "
                         f"{'is' if got.missing == 1 else 'are'} missing. Was all of it copied?")
        if not got.rows:
            self._dialog("NO TIMERS TO IMPORT", "\n\n".join(
                notes or ["Whatever was copied last doesn't have any timers in it.\n\nAsk for the text from "
                          "Export timers > Clipboard, copy all of it, then try again."]), [("OK", None)])
            return
        if not got.has_zone and any(r.killed_at is not None for r in got.rows):
            notes.append("The text didn't say which time zone it's in, so the times were read as yours.")
        self.ask_import(got.rows, notes)

    def ask_import(self, rows: list[exchange.Row], notes=(), done=None) -> None:
        """Bring timers in. Asks first if some would replace times you already have running."""
        plan = exchange.plan(rows, self.boards, self._clock_offset())
        if not plan.conflicts:
            self._import(rows, plan.new, notes, done)
            return
        now, off = time.time(), self._clock_offset()
        lines = []
        for r in plan.conflicts[:6]:
            mine = self.boards[r.boss].owner_of(r.channel)
            lines.append(f"  {bosses.NAMES[r.boss]} Ch. {r.channel}: yours {fmt_clock(mine.remaining(now + off))}, "
                         f"theirs {fmt_clock(r.killed_at + r.duration - now)}")
        if len(plan.conflicts) > 6:
            lines.append(f"  and {len(plan.conflicts) - 6} more")
        n, new = len(plan.conflicts), len(plan.new)
        body = (f"You already have a different time on {n} channel{'s' if n != 1 else ''}:\n" + "\n".join(lines)
                + (f"\n\n{_timers(new, True)} on {'a channel' if new == 1 else 'channels'} you don't have yet." if new else "")
                + "".join(f"\n\n{x}" for x in notes))
        # worked out again when they answer: the lists can change while this is open
        def go(replace: bool) -> None:
            p = exchange.plan(rows, self.boards, self._clock_offset())
            self._import(rows, p.new + (p.conflicts if replace else []), (), done)
        self._dialog(f"IMPORT {_timers(len(rows))}", body,
                     [("REPLACE MINE", lambda: go(True)),
                      (f"ONLY ADD {new} NEW" if new else "KEEP MINE", lambda: go(False)), ("CANCEL", None)], wide=True)

    def _import(self, rows, chosen, notes, done) -> None:
        self.put_timers(chosen)
        n = len(chosen)
        self.flash(f"IMPORTED {_timers(n)}" if n else "NOTHING NEW TO IMPORT", 5)
        if done:
            done()
        if notes:
            self._dialog(f"IMPORTED {n} TIMER{'S' if n != 1 else ''}", "\n\n".join(notes), [("OK", None)],
                         wide=True)

    # --------------------------------------------------------- share codes
    def ask_share(self) -> None:
        if not (self.share or self.share_busy or self._need_server()):
            self._ask_scope("SHARE", self.start_share)

    def start_share(self, boss: str | None) -> None:
        if self.share or self.share_busy:
            return
        server, rows = self._server(), self._rows(boss)
        self.share_boss, self.share_boards = boss, self.boards
        self.share_sent = _by_channel(rows)
        self.share_busy = "MAKING A CODE..."
        timers = [(r.boss, r.channel, r.killed_at, r.duration) for r in rows]

        def work():
            try:
                self.grp_q.put(("shared", sync.Share.open(server, self.grp_q.put, timers), None))
            except sync.SyncError as e:
                self.grp_q.put(("sharefail", None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def ask_share_code(self) -> None:
        if not (self.share_busy or self._need_server()):
            self._dialog("IMPORT FROM A SHARE CODE", "Type the 6-letter code from whoever is sharing their timers.",
                         [("IMPORT", self.fetch_share), ("CANCEL", None)], entry=True)

    def fetch_share(self, text: str) -> None:
        code = sync.normalize_code(text or "")
        if not code:
            self.flash("THAT'S NOT A SHARE CODE", 4)
            return
        server = self._server()
        self.share_busy = "GETTING TIMERS..."

        def work():
            try:
                self.grp_q.put(("fetched", None, sync.fetch_timers(server, code), code))
            except sync.SyncError as e:
                self.grp_q.put(("sharefail", None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _share_result(self, kind: str, share, what, code: str = "") -> None:
        """A code was made for us, or somebody else's was read."""
        self.share_busy = ""
        if kind == "sharefail":
            self.flash(what, 5)
        elif kind == "shared":
            self.share, self.share_seen, self.share_count = share, None, 0
            share.start()
            self.share_dialog()
        elif not what:
            self.flash("NO TIMERS UNDER THAT CODE", 5)
        else:
            server = self._server()

            def thank():
                try:
                    sync.confirm_share(server, code)
                except sync.SyncError:
                    pass                            # the timers are here; the host just isn't told
            self.ask_import([exchange.Row(*r) for r in what],
                            done=lambda: threading.Thread(target=thank, daemon=True).start())

    def _share_event(self, kind: str, what) -> None:
        if kind == "state":
            if what is None:
                self.stop_share("SHARING ENDED")
                return
            seen = what.get("updated")
            if self.share_seen is not None and seen != self.share_seen:
                self.share_count += 1
                self.flash("SHARE COMPLETE", 6)
                if self.dialog and self.dialog.tag != "share":
                    self.share_news = True          # don't throw away what they're typing
                else:
                    self.share_dialog()
            self.share_seen = seen
        elif kind == "error":
            self.flash(what, 4)

    def _update_share(self) -> None:
        """While a code is open it hands out the list as it is now, not as it was."""
        if not self.share:
            return
        if self.share_news and not self.dialog:
            self.share_dialog()
        if self.share_boards is not self.boards:
            return                                  # joined or left a group since: leave it as it was
        now = _by_channel(self._rows(self.share_boss))
        was = self.share_sent
        changed = [k for k, v in now.items() if k not in was or _differs(v, was[k])]
        gone = [k for k in was if k not in now]
        if changed or gone:
            self.share_sent = now
            self.share.change(gone, [(*k, *now[k]) for k in changed])

    def share_dialog(self) -> None:
        if not self.share:
            return
        self.share_news = False
        code, n = self.share.code, self.share_count
        spaced = f"{code[:3]} {code[3:]}"
        what = f"your {bosses.NAMES[self.share_boss]} timers" if self.share_boss else "your timers"
        if n:
            self._dialog("SHARE COMPLETE",
                         f"{n} {'person has' if n == 1 else 'people have'} copied {what}.\n\n"
                         f"Keep the code {spaced} open if someone else wants them too.",
                         [("STOP SHARING", self.stop_share), ("KEEP SHARING", None),
                          ("COPY CODE", self.copy_share_code)], tag="share")
        else:
            self._dialog("SHARING YOUR TIMERS",
                         f"Code:  {spaced}\n\nFriends right-click, pick Import timers > Share code and type it. "
                         f"They get a copy of {what}; nobody can change yours.\n\n"
                         "You'll be told here when someone has them.",
                         [("COPY CODE", self.copy_share_code), ("STOP SHARING", self.stop_share),
                          ("HIDE", None)], tag="share")

    def copy_share_code(self) -> None:
        if self.share:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.share.code)
            self.root.update_idletasks()
            self.flash(f"COPIED CODE {self.share.code}", 3)

    def stop_share(self, msg: str = "STOPPED SHARING") -> None:
        if not self.share:
            return
        self.share.close()
        self.share, self.share_boards, self.share_news = None, None, False
        if self.dialog and self.dialog.tag == "share":
            self.dialog.close()
        self.flash(msg, 4)

    # ------------------------------------- borders on the game's channel menu
    def due_channels(self) -> list[int]:
        """Channels on the list on screen whose boss is back up."""
        return self.board.due(self.now())

    def toggle_marks(self) -> None:
        on = not self.cfg["mark_channels"]
        self.set_cfg("mark_channels", on)
        self.flash("OPEN THE CHANNEL MENU TO SEE THEM" if on else "CHANNEL BORDERS OFF", 5)

    def _mark_tick(self) -> None:
        if self._closing:
            return
        try:
            # with nothing timed for this boss every channel is unknown, which tells you nothing
            known = self.board.timed() if self.cfg["mark_channels"] else set()
            if known and self.watcher is None:
                titles = self.cfg.get("game_titles")
                self.watcher = chanmenu.Watcher(winapi.Eyes(titles if isinstance(titles, list) else []))
            if self.watcher:
                self.watcher.want(bool(known))
                menu = self.marks.menu if self.marks else None
                while not self.watcher.out.empty():
                    menu = self.watcher.out.get_nowait()
                if self.marks is None and menu:
                    self.marks = Marks(self)
                if self.marks:
                    self.marks.show(menu if known else None, self.due_channels(), known)
        except Exception:
            self._log_exc(*sys.exc_info())
        finally:
            if not self._closing:
                self.root.after(MARK_MS, self._mark_tick)

    # --------------------------------------------------- channel editing
    def _start_edit(self, uid: int) -> None:
        t = self.board.get(uid)
        if t is None:
            return
        self.editing = uid
        self.entry_var.set(str(t.channel))
        self._render()
        if self.editing != uid:
            return
        # our window normally never takes focus (so clicks don't pull focus off the game);
        # allow it just while typing
        self._apply_win_styles(can_focus=True)
        winapi.foreground(self.root.winfo_id())
        self.root.focus_force()
        self.entry.focus_force()
        self.entry.select_range(0, "end")
        self.entry.icursor("end")

    def _nudge_edit(self, step: int) -> str:
        try:
            v = int(self.entry_var.get() or 0) + step
        except ValueError:
            v = 0
        self.entry_var.set(str(max(0, min(CH_MAX, v))))
        self.entry.icursor("end")
        return "break"

    def _end_edit(self, commit: bool) -> str:
        uid = self.editing
        if uid is None:
            return "break"
        self.editing = None          # first, so the FocusOut that follows is ignored
        text = self.entry_var.get().strip()
        if commit and text:
            t = self.board.get(uid)
            was_fresh, old = (t.fresh, t.channel) if t else (True, 0)
            err = self.board.set_channel(uid, int(text))
            if err:
                self.flash(err, 4)
            else:
                if self.group and t and (was_fresh or old != t.channel):
                    until = time.monotonic() + PENDING_SEC
                    b = self.boss
                    self.pend_keep[(b, t.channel)] = until
                    self.pend_skip.pop((b, t.channel), None)
                    if was_fresh:
                        self.group.create(b, t.channel, self.respawn_min() * 60)
                    else:
                        self.pend_skip[(b, old)] = until
                        self.group.move(b, old, t.channel, t.killed_at, t.duration)
                self.save()
        self.entry.place_forget()
        self.canvas.focus_set()
        self._apply_win_styles(can_focus=False)
        self._render()
        return "break"

    # -------------------------------------------------------------- updates
    @staticmethod
    def _version_label() -> str:
        return f"v{VERSION}" if updater.parse_version(VERSION) else "(from source)"

    def _report_last_update(self) -> None:
        try:
            result = updater.take_result()
        except OSError:
            return
        if result == "ok":
            self.flash(f"UPDATED TO {self._version_label().upper()}", 6)
        elif result == "fail":
            self.flash("UPDATE FAILED - OLD VERSION KEPT", 8)

    # ---------------------------------------------------------------- updates
    # At launch, before anything starts, a newer release is downloaded and
    # installed straight away (the app restarts into it). After that it never
    # installs by itself: later checks only show a notice, so nothing you're
    # in the middle of is cut short by an update.
    def _startup_update(self) -> None:
        where = updater.app_dir()
        if not (self.cfg.get("auto_update", True) and updater.parse_version(VERSION) and where
                and updater.location_problem(where) is None):
            self._begin()
            return
        self.update_busy = "CHECKING FOR UPDATES..."
        self.root.after(STARTUP_UPDATE_SEC * 1000, self._startup_timeout)
        stage = updater.staging_dir()

        def work():
            try:
                rel = updater.latest_release()
                if not rel or not updater.is_newer(rel.version, updater.parse_version(VERSION)):
                    self.upd_q.put(("startup", None))
                    return
                if not rel.asset_url:
                    self.upd_q.put(("startup", rel))          # still building: offer it later
                    return
                stage.mkdir(parents=True, exist_ok=True)
                z = updater.download(rel, stage / updater.ASSET, progress=lambda f: self.upd_q.put(("progress", f)))
                self.upd_q.put(("startup_ready", updater.extract(z, stage / "new"), rel))
            except Exception:
                self.upd_q.put(("startup", None))
        threading.Thread(target=work, daemon=True, name="phosphor-startup-update").start()

    def _startup_timeout(self) -> None:
        if self._starting:
            self._begin()

    def _begin(self) -> None:
        """Launch-time update is settled: start working, and look for updates hourly."""
        if not self._starting or self._closing:
            return
        self._starting = False
        self.update_busy = None
        self._rejoin()
        self.root.after(UPDATE_CHECK_MS, self._auto_check)

    def _auto_check(self) -> None:
        self.root.after(UPDATE_CHECK_MS, self._auto_check)
        # from source there's nothing to install; `git pull` updates instead
        if self.cfg.get("auto_update", True) and updater.parse_version(VERSION) and not self.update_busy:
            self.check_updates(manual=False)

    def check_updates(self, manual: bool) -> None:
        if manual:
            self.flash("CHECKING FOR UPDATES...", 10)

        def work():
            try:
                self.upd_q.put(("checked", updater.latest_release(), manual, None))
            except Exception as e:
                self.upd_q.put(("checked", None, manual, str(e) or "UPDATE CHECK FAILED"))
        threading.Thread(target=work, daemon=True).start()

    def _drain_updates(self) -> None:
        while True:
            try:
                msg = self.upd_q.get_nowait()
            except queue.Empty:
                return
            kind = msg[0]
            if kind == "startup":
                if msg[1]:
                    self.update_rel = msg[1]
                self._begin()
            elif kind == "startup_ready":
                if self._starting:
                    self._install(msg[1], msg[2])
                    if self._closing:
                        return
                    self._begin()                      # install failed: carry on with this version
                else:
                    self.update_rel = msg[2]
            elif kind == "checked":
                _k, rel, manual, err = msg
                mine = updater.parse_version(VERSION)
                if err:
                    if manual:
                        self.flash(err.upper(), 5)
                elif rel and mine and updater.is_newer(rel.version, mine):
                    self.update_rel = rel
                    if manual:
                        self.status_until = 0
                        self.offer_update()
                elif manual:
                    if not mine:
                        self.flash(f"LATEST IS {rel.tag} - GIT PULL" if rel else "NO RELEASES YET", 6)
                    else:
                        self.flash(f"UP TO DATE ({self._version_label().upper()})", 4)
            elif kind == "progress":
                self.update_busy = f"DOWNLOADING {int(msg[1] * 100)}%"
            elif kind == "ready":
                self._install(msg[1], msg[2])
            elif kind == "failed":
                self.update_busy = None
                if self._starting:
                    self._begin()
                self.flash(f"UPDATE FAILED: {msg[1]}", 8)

    def offer_update(self) -> None:
        rel = self.update_rel
        if rel is None or self.update_busy:
            return
        where = updater.app_dir()
        if where is None:
            self._dialog("UPDATE AVAILABLE",
                         f"{rel.tag} is out. You're running Phosphor Count from source, so update "
                         "it with `git pull` in the repo folder (or download the zip).",
                         [("DOWNLOAD PAGE", lambda: webbrowser.open(rel.page_url)), ("OK", None)])
            return
        problem = updater.location_problem(where)
        if problem:
            self._dialog("CAN'T UPDATE HERE", problem,
                         [("DOWNLOAD MANUALLY", lambda: webbrowser.open(rel.page_url)), ("OK", None)])
            return
        if not rel.asset_url:
            self._dialog("UPDATE AVAILABLE", f"{rel.tag} is out but has no {updater.ASSET} yet. "
                         "It may still be building - try again in a few minutes.",
                         [("DOWNLOAD PAGE", lambda: webbrowser.open(rel.page_url)), ("OK", None)])
            return
        self._dialog(f"UPDATE {rel.tag} AVAILABLE",
                     f"You have {self._version_label()}. Phosphor Count will download the update, "
                     "close, swap in the new files and reopen.\n\nYour timers are saved separately "
                     "and keep counting.",
                     [("INSTALL", self._start_download), ("WHAT'S NEW", lambda: webbrowser.open(rel.page_url)),
                      ("LATER", None)])

    def _start_download(self) -> None:
        rel = self.update_rel
        if rel is None or self.update_busy:
            return
        self.update_busy = "DOWNLOADING 0%"
        stage = updater.staging_dir()

        def work():
            try:
                stage.mkdir(parents=True, exist_ok=True)
                z = updater.download(rel, stage / updater.ASSET,
                                     progress=lambda f: self.upd_q.put(("progress", f)))
                self.upd_q.put(("progress", 1.0))
                new = updater.extract(z, stage / "new")
                self.upd_q.put(("ready", new, rel))
            except updater.UpdateError as e:
                self.upd_q.put(("failed", str(e)))
            except Exception as e:
                self.upd_q.put(("failed", type(e).__name__.upper()))
        threading.Thread(target=work, daemon=True).start()

    def _install(self, new, rel) -> None:
        self.update_busy = "INSTALLING..."
        try:
            bat = updater.write_helper(updater.staging_dir(), updater.app_dir(), new, rel.tag,
                                       os.getpid())
            updater.launch_helper(bat)
        except Exception as e:
            self.update_busy = None
            msg = str(e) if isinstance(e, updater.UpdateError) else type(e).__name__.upper()
            self.flash(f"UPDATE FAILED: {msg}", 8)
            return
        self.quit()          # the helper waits for us to exit, then swaps files and restarts us

    def open_data_folder(self) -> None:
        """Where timers, settings and error.log live (%APPDATA%\\PhosphorCount)."""
        folder = str(data_dir())
        try:
            if winapi.IS_WIN:
                os.startfile(folder)
            else:
                webbrowser.open(Path(folder).as_uri())
        except OSError:
            self.flash("COULDN'T OPEN SETTINGS FOLDER", 4)

    # --------------------------------------------------------------- group
    def now(self) -> float:
        """Wall-clock seconds; in a group, the server's clock (everyone sees the same countdown)."""
        return self.group.now() if self.group else time.time()

    def _server(self) -> str:
        return str(self.cfg.get("group_server") or sync.DEFAULT_SERVER or "").strip()

    def _need_server(self) -> bool:
        if self._server():
            return False
        self._dialog("GROUPS NOT SET UP",
                     "This copy of Phosphor Count doesn't have a group server yet.\n\n"
                     "Whoever builds it adds a free Firebase database (see the README, "
                     "\"Group sessions\"), then group sessions work in every copy.",
                     [("OK", None)])
        return True

    def ask_host(self) -> None:
        """Start clean, or bring your own timers along (only asked if you have some)."""
        if self._need_server() or self.grp_state == "joining":
            return
        mine = [t for bd in self.solo_boards.values() for t in bd.timers if not t.fresh]
        if not mine:
            self.host_group(bring=False)
            return
        n = len(mine)
        self._dialog("HOST A GROUP SESSION",
                     f"Start the group with an empty list, or copy your {n} current "
                     f"timer{'s' if n != 1 else ''} (all bosses) into it so everyone starts from yours?\n\n"
                     "Your own list stays as it is either way and comes back when you leave.",
                     [(f"BRING MY {n}", lambda: self.host_group(bring=True)),
                      ("START CLEAN", lambda: self.host_group(bring=False)), ("CANCEL", None)])

    def host_group(self, bring: bool = False) -> None:
        if self._need_server() or self.grp_state == "joining":
            return
        self.grp_state = "joining"
        server = self._server()
        # copies, taken now on the Tk thread: (boss, channel, killed_at, duration)
        timers = [(b, t.channel, t.killed_at, t.duration) for b, bd in self.solo_boards.items()
                  for t in bd.timers if not t.fresh] if bring else None

        def work():
            try:
                s = sync.Session.host(server, self.grp_q.put, timers=timers)
                self.grp_q.put(("joined", s, True))
            except sync.SyncError as e:
                self.grp_q.put(("joinfail", None, str(e), False))
        threading.Thread(target=work, daemon=True).start()
        self._render()

    def ask_join(self) -> None:
        if self._need_server():
            return
        self._dialog("JOIN A GROUP SESSION", "Type the 6-letter code from whoever is hosting.",
                     [("JOIN", lambda code: self.join_group(code)), ("CANCEL", None)], entry=True)

    def join_group(self, text: str, quiet: bool = False) -> None:
        code = sync.normalize_code(text or "")
        if not code:
            self.flash("THAT'S NOT A GROUP CODE", 4)
            return
        if self.grp_state == "joining" or (self.group and self.group.code == code):
            return
        self.grp_state = "joining"
        server = self._server()

        def work():
            try:
                self.grp_q.put(("joined", sync.Session.join(server, code, self.grp_q.put), False))
            except sync.SyncError as e:
                self.grp_q.put(("joinfail", None, str(e), quiet))
        threading.Thread(target=work, daemon=True).start()
        self._render()

    def _enter_group(self, s: sync.Session, hosted: bool) -> None:
        if self.group:
            self.group.stop()
        if self.editing is not None:
            self._end_edit(False)
        self.hold = None
        self.group, self.grp_state = s, "joining"     # "live" once the stream connects
        self.grp_boards = {b: Board() for b in bosses.IDS}
        self.pend_keep.clear()
        self.pend_skip.clear()
        self.offset = 0
        s.start()
        self.save()
        self._layout()
        if hosted:
            self.group_dialog(hosted=True)
        else:
            self.flash(f"JOINED {s.code}", 4)

    def leave_group(self, msg: str = "LEFT GROUP") -> None:
        if not self.group:
            return
        self.group.stop()
        self.group, self.grp_state = None, ""
        if self.editing is not None:
            self._end_edit(False)
        self.hold = None
        self.grp_boards = None
        self.offset = 0
        self.save()
        self._layout()
        self.flash(msg, 5)

    def confirm_end_group(self) -> None:
        if not self.group:
            return
        self._dialog("END SESSION FOR EVERYONE?",
                     f"This deletes group {self.group.code} and its timers for everyone in it. "
                     "To just stop following it yourself, use Leave instead.",
                     [("END IT", self._end_group), ("CANCEL", None)])

    def _end_group(self) -> None:
        if self.group:
            self.group.end_for_everyone()

    def copy_group_code(self) -> None:
        if self.group:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.group.code)
            self.root.update_idletasks()
            self.flash(f"COPIED CODE {self.group.code}", 3)

    def group_dialog(self, hosted: bool = False) -> None:
        if not self.group:
            return
        code = self.group.code
        spaced = f"{code[:3]} {code[3:]}"
        body = (f"Code:  {spaced}\n\nFriends pick Join a group session and type this code. "
                "Everyone sees the same timers; the first skull press counts."
                if hosted else
                f"Code:  {spaced}\n\nYou're in a shared session. Your own timers come back "
                "when you leave.")
        self._dialog("GROUP SESSION STARTED" if hosted else f"GROUP {code}", body,
                     [("COPY CODE", self.copy_group_code), ("LEAVE", self.leave_group), ("OK", None)])

    def _drain_group(self) -> None:
        now_m = time.monotonic()
        for d in (self.pend_keep, self.pend_skip):
            for ch in [c for c, until in d.items() if until < now_m]:
                d.pop(ch)
        changed = False
        while True:
            try:
                msg = self.grp_q.get_nowait()
            except queue.Empty:
                break
            kind, s = msg[0], msg[1]
            if kind in ("shared", "sharefail", "fetched"):
                self._share_result(*msg)
                continue
            if self.share is not None and s is self.share:
                self._share_event(kind, msg[2])
                continue
            if kind == "joined":
                self._enter_group(s, msg[2])
                continue
            if kind == "joinfail":
                self.grp_state = "live" if self.group else ""
                if msg[3]:                   # quiet rejoin at startup: just drop it
                    self.cfg["group_code"] = ""
                    self.cfg.save()
                    if "EXPIRED" in msg[2] or "NO SESSION" in msg[2]:
                        self.flash("LAST SESSION IS OVER", 4)
                    else:
                        self.flash(msg[2], 5)
                else:
                    self.flash(msg[2], 5)
                continue
            if s is not self.group:
                continue                     # from a session we already left
            if kind == "status":
                self.grp_state = msg[2]
            elif kind == "state":
                room = msg[2]
                if room is None:
                    self.leave_group("SESSION ENDED")
                    return
                remote = sync.timers_from_room(room)          # {boss: {channel: (killed_at, duration)}}
                # our own echo arrived: stop shielding those channels
                for b, ch in list(self.pend_keep):
                    if ch in remote[b]:
                        self.pend_keep.pop((b, ch))
                for b, ch in list(self.pend_skip):
                    if ch not in remote[b]:
                        self.pend_skip.pop((b, ch))
                removed = []
                for b, bd in self.grp_boards.items():
                    removed += bd.sync_from(remote[b], {c for bb, c in self.pend_keep if bb == b},
                                            {c for bb, c in self.pend_skip if bb == b})
                if self.editing in removed:
                    self._end_edit(False)
                if self.hold and self.hold[0] in removed:
                    self.hold = None
                changed = True
            elif kind == "rejected":
                _k, _s, what, target = msg
                if target:
                    self.pend_keep.pop(target, None)
                if what == "kill" and target:
                    b, ch = target
                    self.flash(f"CH. {ch} JUST RESET" if b == self.boss else f"{bosses.SHORT[b]} CH.{ch} JUST RESET", 3)
                else:
                    self.flash("CHANGE REFUSED", 3)
            elif kind == "error":
                self.flash(msg[2], 4)
        if changed:
            self._render()

    def _dialog(self, title: str, body: str, buttons, entry: bool = False, tag: str = "",
                wide: bool = False) -> None:
        if self.dialog:
            self.dialog.close()
        self.dialog = Dialog(self, title, body, buttons, entry=entry, wide=wide)
        self.dialog.tag = tag

    def quit(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self.watcher:
            self.watcher.stop()
        if self.group:
            self.group.stop()        # leave the room as it is; we rejoin it next start
        if self.share:
            self.share.close()       # a code nobody is behind any more
        if self.editing is not None:
            self._end_edit(True)
        if self.root.winfo_viewable():
            self.cfg["x"], self.cfg["y"] = self.root.winfo_rootx(), self.root.winfo_rooty()
        self.save()
        self.root.destroy()

    # ---------------------------------------------------------------- menu
    def _menu(self, e) -> None:
        if self.editing is not None:
            self._end_edit(True)
        th = self.th
        mk = dict(tearoff=0, bg=th["bg"], fg=th["fg"], activebackground=th["glow"],
                  activeforeground=th["fg"], font=self.f_small)
        m = tk.Menu(self.root, **mk)
        m.add_command(label="Add timer", command=self.add_timer)
        m.add_command(label="Add kill times...", command=self.ask_kill_times)
        m.add_command(label="Clear all timers...", command=self.ask_clear,
                      state="normal" if self.board.timers else "disabled")
        m.add_separator()
        subi = tk.Menu(m, **mk)
        subi.add_command(label="Clipboard", command=self.import_clipboard)
        subi.add_command(label="Share code...", command=self.ask_share_code)
        m.add_cascade(label="Import timers", menu=subi)
        sube = tk.Menu(m, **mk)
        sube.add_command(label="Clipboard", command=lambda: self._ask_scope("COPY", self.export_clipboard))
        if self.share:
            sube.add_command(label=f"Share code {self.share.code}...", command=self.share_dialog)
            sube.add_command(label="Stop sharing", command=self.stop_share)
        else:
            sube.add_command(label="Share code...", command=self.ask_share)
        m.add_cascade(label="Export timers", menu=sube,
                      state="normal" if self.share or self._rows() else "disabled")
        m.add_separator()
        sv = tk.StringVar(value=self.cfg["sort"])
        m.add_radiobutton(label="Sort by channel", value=SORT_CHANNEL, variable=sv,
                          command=lambda: self.set_sort(SORT_CHANNEL))
        m.add_radiobutton(label="Sort by time left", value=SORT_TIME, variable=sv,
                          command=lambda: self.set_sort(SORT_TIME))
        m.add_separator()

        subb = tk.Menu(m, **mk)
        bv = tk.StringVar(value=self.boss)
        for b, name in bosses.BOSSES:
            subb.add_radiobutton(label=f" {name}  ", image=self._badge_img(b, th["fg"]), compound="left",
                                 value=b, variable=bv, command=lambda b=b: self.set_boss(b))
        m.add_cascade(label=f"Boss: {bosses.NAMES[self.boss]}", menu=subb)
        subm = tk.Menu(m, **mk)
        for b, name in bosses.BOSSES:
            if b != self.boss:
                subm.add_command(label=f" {name}  ", image=self._badge_img(b, th["fg"]), compound="left",
                                 command=lambda b=b: self.move_timers_to(b))
        m.add_cascade(label=f"Move these {bosses.NAMES[self.boss]} timers to", menu=subm,
                      state="normal" if self.board.timers else "disabled")
        sub = tk.Menu(m, **mk)
        cur = int(self.respawn_min())
        rv = tk.IntVar(value=cur)
        sub.add_command(label=f"{bosses.NAMES[self.boss]}, applies to the next kill", state="disabled")
        for mins in sorted({15, 30, 45, 60, 80, 90, 120, 180, cur}):
            sub.add_radiobutton(label=f"{mins} min", value=mins, variable=rv,
                                command=lambda v=mins, b=self.boss: self.set_respawn(b, v))
        m.add_cascade(label=f"Respawn time ({cur} min)", menu=sub)

        sub2 = tk.Menu(m, **mk)
        wv = tk.IntVar(value=int(self.cfg.get("soon_min") or 0))
        for mins, lbl in ((0, "Off"), (1, "1 min"), (2, "2 min"), (5, "5 min"), (10, "10 min")):
            sub2.add_radiobutton(label=lbl, value=mins, variable=wv,
                                 command=lambda v=mins: self.set_cfg("soon_min", v))
        m.add_cascade(label="Highlight when almost up", menu=sub2)

        sub3 = tk.Menu(m, **mk)
        ov = tk.DoubleVar(value=round(float(self.cfg["opacity"]), 2))
        for p in (0.5, 0.65, 0.8, 0.9, 0.99):
            sub3.add_radiobutton(label=f"{int(round(p * 100))}%", value=p, variable=ov,
                                 command=lambda p=p: self.set_cfg("opacity", p))
        m.add_cascade(label="Opacity", menu=sub3)

        sub4, tv = self._palette_menu(m)
        m.add_cascade(label="Color palette", menu=sub4)
        gv = tk.BooleanVar(value=self.cfg["mark_channels"])
        m.add_checkbutton(label="Mark channels in the game's menu", variable=gv, command=self.toggle_marks)
        hv = tk.BooleanVar(value=self.cfg["hide_from_capture"])
        m.add_checkbutton(label="Hide from screen capture", variable=hv,
                          command=lambda: self.set_cfg("hide_from_capture", not self.cfg["hide_from_capture"]))
        m.add_separator()
        m.add_separator()
        if self.group:
            m.add_command(label=f"Group {self.group.code}: copy code", command=self.copy_group_code)
            m.add_command(label="Leave group session", command=self.leave_group)
            m.add_command(label="End session for everyone...", command=self.confirm_end_group)
        else:
            m.add_command(label="Host a group session...", command=self.ask_host)
            m.add_command(label="Join a group session...", command=self.ask_join)
        m.add_separator()
        if self.update_rel:
            m.add_command(label=f"Install update {self.update_rel.tag}...", command=self.offer_update)
        m.add_command(label="Check for updates", command=lambda: self.check_updates(manual=True))
        av = tk.BooleanVar(value=bool(self.cfg.get("auto_update", True)))
        m.add_checkbutton(label="Check for updates automatically", variable=av,
                          command=lambda: self.set_cfg("auto_update", not self.cfg.get("auto_update", True)))
        m.add_command(label="Open settings folder", command=self.open_data_folder)
        m.add_command(label=f"Phosphor Count {self._version_label()}", state="disabled")
        m.add_separator()
        m.add_command(label="Exit", command=self.quit)
        self._menu_vars = (sv, rv, wv, ov, tv, hv, av, bv, gv)   # keep references alive

        x, y = self._menu_pos(m, e.x_root, e.y_root)
        self._menu_open = True
        m.bind("<Unmap>", lambda _e: self._menu_closed())
        winapi.foreground(self.root.winfo_id())       # so a click elsewhere closes the menu
        try:
            m.tk_popup(x, y)                          # blocks on Windows until the menu closes
        finally:
            m.grab_release()
            if winapi.IS_WIN:
                self._menu_closed()

    def _menu_closed(self) -> None:
        self.root.after(300, lambda: setattr(self, "_menu_open", False))

    def _menu_pos(self, m: tk.Menu, cx: int, cy: int) -> tuple[int, int]:
        """Open the menu beside the window rather than on top of it."""
        m.update_idletasks()
        mw, mh = m.winfo_reqwidth(), m.winfo_reqheight()
        ox, oy = self.root.winfo_rootx(), self.root.winfo_rooty()
        ow, oh = self.root.winfo_width(), self.root.winfo_height()
        wa = winapi.work_area(self.root.winfo_id()) or (
            0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        left, top, right, bottom = wa
        gap = 4
        if ox + ow + gap + mw <= right:
            x = ox + ow + gap
        elif ox - gap - mw >= left:
            x = ox - gap - mw
        else:
            x = min(max(cx, left), right - mw)
            y = oy + oh + gap if oy + oh + gap + mh <= bottom else max(top, oy - gap - mh)
            return int(x), int(y)
        y = min(max(cy - 10, top), bottom - mh)
        return int(x), int(max(top, y))

    def _palette_menu(self, parent):
        th = self.th
        sub = tk.Menu(parent, tearoff=0, bg=th["bg"], fg=th["fg"], activebackground=th["glow"],
                      activeforeground=th["fg"], font=self.f_small)
        tv = tk.StringVar(value=self.cfg["theme"])
        self._swatches = []
        group = None
        for key, name, grp, col in themes.PALETTES:
            if grp != group:
                group = grp
                sub.add_command(label=f"-- {grp.upper()} --", state="disabled", font=self.f_small)
            sw = self._swatch(col)
            self._swatches.append(sw)
            # each entry is drawn in its own palette, so the list previews itself
            sub.add_radiobutton(label=f" {name}  ", image=sw, compound="left", value=key, variable=tv,
                                font=self.f_mid, background=col["bg"], foreground=col["fg"],
                                activebackground=col["glow"], activeforeground=col["fg"],
                                selectcolor=col["fg"],
                                command=lambda k=key: self.set_cfg("theme", k, relayout=True))
        return sub, tv

    def _swatch(self, col: dict) -> tk.PhotoImage:
        """Small chip: palette background with its text colours as bars (the same in every Phosphor app)."""
        h = max(12, self.f_mid.metrics("linespace") - 6)
        w = h * 3
        im = tk.PhotoImage(master=self.root, width=w, height=h)
        im.put(col["dim"], to=(0, 0, w, h))
        im.put(col["bg"], to=(1, 1, w - 1, h - 1))
        bars = (col["fg"], col["mid"], col["warn"])
        bw = (w - 4 * 3) // 3
        for i, c in enumerate(bars):
            x0 = 3 + i * (bw + 3)
            im.put(c, to=(x0, 3, x0 + bw, h - 3))
        return im

    def run(self) -> None:
        self.root.mainloop()


class Marks:
    """Borders over the game's CHANGE CHANNEL menu: green around the channels whose boss is up,
    thinner yellow around the ones nobody has timed.

    A see-through window the size of the menu's grid. It never takes a click or the focus, and
    with nothing drawn on it there's nothing to see, so it isn't hidden and shown (that could pull
    the focus off the game)."""

    def __init__(self, app: App) -> None:
        self.app, self.menu, self.drawn = app, None, None
        self.win = w = tk.Toplevel(app.root, bg=MARK_CLEAR)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        if winapi.IS_WIN:
            w.attributes("-transparentcolor", MARK_CLEAR)
        w.geometry("1x1+0+0")
        self.canvas = tk.Canvas(w, bg=MARK_CLEAR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        w.update_idletasks()
        self.style()

    def style(self) -> None:
        winapi.set_ghost_styles(self.win.winfo_id())
        winapi.exclude_from_capture(self.win.winfo_id(), bool(self.app.cfg["hide_from_capture"]))

    def show(self, menu: chanmenu.Menu | None, due: list[int], known: set[int]) -> None:
        self.menu = menu
        want = (menu, tuple(due), frozenset(known)) if menu else None
        if want == self.drawn:
            return
        self.drawn = want
        c = self.canvas
        c.delete("all")
        if menu is None:
            return
        x0, y0, x1, y1 = menu.bounds()
        self.win.geometry(f"{x1 - x0}x{y1 - y0}+{x0}+{y0}")
        self.win.attributes("-topmost", True)
        self.win.lift()
        unknown = [ch for ch in range(1, menu.channels + 1) if ch not in known]
        thin = max(1, int(menu.scale * 1.5))         # leaves a gap, so neighbours don't run together
        # green last: neighbours share the gap between them, and green is the one to notice
        for ch, color, b in [(c, MARK_UNKNOWN, thin) for c in unknown] + [(c, MARK_UP, menu.border) for c in due]:
            at = menu.button(ch)
            if at is None:
                continue
            l, t, r, d = at[0] - x0, at[1] - y0, at[2] - x0, at[3] - y0
            # four bars rather than one outlined box: they stay exactly off the button's grey
            for box in ((l - b, t - b, r + b, t), (l - b, d, r + b, d + b), (l - b, t, l, d), (r, t, r + b, d)):
                c.create_rectangle(*box, fill=color, width=0)


class Dialog:
    """Small CRT-styled message box beside the main window (no white system dialogs)."""

    tag = ""

    def __init__(self, app: App, title: str, body: str, buttons, entry: bool = False,
                 wide: bool = False) -> None:
        self.app = app
        self.var = None
        th = app.th
        inner = self._open(title, body, wide)
        if entry:
            self.var = tk.StringVar()
            e = tk.Entry(inner, textvariable=self.var, font=app.f_time, width=8, relief="flat", bd=0,
                         bg=th["glow"], fg=th["fg"], insertbackground=th["fg"],
                         highlightthickness=1, highlightbackground=th["dim"], highlightcolor=th["fg"])
            e.pack(anchor="w", pady=(0, 10))
            first = next((a for _l, a in buttons if a), None)
            e.bind("<Return>", lambda _e: self._click(first))
            e.bind("<Escape>", lambda _e: self.close())
            self.entry = e
        self._button_row(inner, [(label, lambda a=action: self._click(a)) for label, action in buttons])
        self._show(self.entry if entry else None)

    def _open(self, title: str, body: str, wide: bool = False) -> tk.Frame:
        app = self.app
        th = app.th
        self.win = w = tk.Toplevel(app.root, bg=th["dim"], padx=1, pady=1)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        inner = tk.Frame(w, bg=th["bg"], padx=12, pady=10, highlightthickness=1,
                         highlightbackground=th["glow"])
        inner.pack(fill="both", expand=True)
        width = max(280, app.f_small.measure("M") * 58 if wide else app.f_mid.measure("M") * 34)
        tk.Label(inner, text=title, bg=th["bg"], fg=th["warn"], font=app.f_mid, anchor="w",
                 justify="left").pack(fill="x")
        tk.Label(inner, text=body, bg=th["bg"], fg=th["fg"], font=app.f_small, anchor="w",
                 justify="left", wraplength=width).pack(fill="x", pady=(6, 10))
        return inner

    def _button_row(self, inner, buttons) -> list[tk.Label]:
        th = self.app.th
        row = tk.Frame(inner, bg=th["bg"])
        row.pack(fill="x")
        out = []
        for label, action in buttons:
            b = tk.Label(row, text=f"[ {label} ]", bg=th["bg"], fg=th["mid"], font=self.app.f_small,
                         cursor="hand2")
            b.pack(side="left", padx=(0, 10))
            b.bind("<Enter>", lambda e, b=b: b.configure(fg=th["fg"], bg=th["glow"]))
            b.bind("<Leave>", lambda e, b=b: b.configure(fg=th["mid"], bg=th["bg"]))
            b.bind("<Button-1>", lambda e, a=action: a())
            out.append(b)
        return out

    def _show(self, focus=None) -> None:
        w = self.win
        w.bind("<Escape>", lambda e: self.close())
        w.update_idletasks()
        self._place()
        if focus is not None:
            w.after(50, lambda: (winapi.foreground(w.winfo_id()), w.focus_force(), focus.focus_force()))

    def _place(self) -> None:
        root, w = self.app.root, self.win
        dw, dh = w.winfo_reqwidth(), w.winfo_reqheight()
        ox, oy, ow = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width()
        wa = winapi.work_area(root.winfo_id()) or (0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        left, top, right, bottom = wa
        x = ox + ow + 6 if ox + ow + 6 + dw <= right else max(left, ox - 6 - dw)
        y = min(max(oy, top), bottom - dh)
        w.geometry(f"+{int(x)}+{int(y)}")

    def _click(self, action) -> None:
        text = self.var.get() if self.var is not None else None
        self.close()
        if action:
            action(text) if text is not None else action()

    def close(self) -> None:
        if self.win.winfo_exists():
            self.win.destroy()
        if self.app.dialog is self:
            self.app.dialog = None


class KillTimesDialog(Dialog):
    """Kill times somebody wrote down before opening the app: a boss, a channel and a clock time per
    row. Each row says when that boss is up as it's typed, and nothing is added until they're all in."""

    MIN_ROWS, SHOWN = 3, 8

    def __init__(self, app: App) -> None:
        self.app, self.var = app, None
        self.rows: list[dict] = []
        self.inner = self._open("ADD KILL TIMES", "", wide=True)
        self.info = self.inner.winfo_children()[1]
        th = app.th
        self.view = tk.Canvas(self.inner, bg=th["bg"], highlightthickness=0, bd=0)
        self.view.pack(fill="x", pady=(0, 4))
        self.grid = tk.Frame(self.view, bg=th["bg"])
        self.view.create_window(0, 0, window=self.grid, anchor="nw")
        for col, text in enumerate(("BOSS", "CH.", "KILLED AT", "BACK UP AT")):
            tk.Label(self.grid, text=text, bg=th["bg"], fg=th["dim"], font=app.f_small, anchor="w").grid(
                row=0, column=col, sticky="w", padx=(0, 12))
        # the widest answer, so the window doesn't change size while you type
        self.grid.grid_columnconfigure(3, minsize=app.f_small.measure("12:00 PM, REPLACES -000:00") + 4)
        self.note = tk.Label(self.inner, text="", bg=th["bg"], fg=th["late"], font=app.f_small, anchor="w")
        self.note.pack(fill="x", pady=(0, 6))
        self.ok, _cancel = self._button_row(self.inner, [("ADD TIMERS", self.submit), ("CANCEL", self.close)])
        for _ in range(self.MIN_ROWS):
            self._add_row()
        self.refresh()
        self._show(self.rows[0]["ch_box"])
        self._tick()

    # ------------------------------------------------------------- rows
    def _add_row(self) -> dict:
        app, th = self.app, self.app.th
        i = len(self.rows) + 1
        r: dict = {"boss": self.rows[-1]["boss"] if self.rows else app.boss,
                   "ch": tk.StringVar(), "time": tk.StringVar()}
        b = r["badge"] = tk.Label(self.grid, bg=th["bg"], fg=th["mid"], font=app.f_mid, compound="left",
                                  cursor="hand2", anchor="w")
        b.grid(row=i, column=0, sticky="w", padx=(0, 12), pady=2)
        b.bind("<Button-1>", lambda e: self._pick_boss(r))
        box = dict(relief="flat", bd=0, bg=th["glow"], fg=th["fg"], insertbackground=th["fg"], font=app.f_mid,
                   selectbackground=th["dim"], selectforeground=th["fg"],
                   highlightthickness=1, highlightbackground=th["dim"], highlightcolor=th["fg"])
        ok = (self.win.register(channel_text_ok), "%P")
        r["ch_box"] = tk.Entry(self.grid, textvariable=r["ch"], width=4, validate="key", validatecommand=ok, **box)
        r["time_box"] = tk.Entry(self.grid, textvariable=r["time"], width=11, **box)
        r["ch_box"].grid(row=i, column=1, sticky="w", padx=(0, 12))
        r["time_box"].grid(row=i, column=2, sticky="w", padx=(0, 12))
        r["says"] = tk.Label(self.grid, bg=th["bg"], fg=th["mid"], font=app.f_small, anchor="w")
        r["says"].grid(row=i, column=3, sticky="w")
        for box_ in (r["ch_box"], r["time_box"]):
            for seq in ("<Return>", "<KP_Enter>"):
                box_.bind(seq, lambda e, x=box_: self._next(x))
            box_.bind("<FocusIn>", lambda e, x=box_: self._see(x))
            box_.bind("<<Paste>>", lambda e, r=r: self._paste(r))
            box_.bind("<MouseWheel>", lambda e: self.view.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.rows.append(r)
        self._set_boss(r, r["boss"])
        for v in ("ch", "time"):
            r[v].trace_add("write", lambda *_a: self.refresh())
        return r

    def _set_boss(self, r: dict, boss: str) -> None:
        r["boss"] = boss
        r["badge"].configure(image=self.app._badge_img(boss, self.app.th["mid"]), text=f" {bosses.SHORT[boss]}")

    def _pick_boss(self, r: dict) -> None:
        app, th = self.app, self.app.th
        m = tk.Menu(self.win, tearoff=0, bg=th["bg"], fg=th["fg"], activebackground=th["glow"],
                    activeforeground=th["fg"], font=app.f_mid)

        def pick(boss):
            self._set_boss(r, boss)
            for x in self.rows[self.rows.index(r) + 1:]:
                if self._blank(x):
                    self._set_boss(x, boss)          # the rows still to fill follow the last choice
            self.refresh()
        for b, name in bosses.BOSSES:
            m.add_command(label=f" {name}  ", image=app._badge_img(b, th["fg"]), compound="left",
                          command=lambda b=b: pick(b))
        app._menu_open = True
        m.bind("<Unmap>", lambda _e: app._menu_closed())
        w = r["badge"]
        try:
            m.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())
        finally:
            m.grab_release()
            if winapi.IS_WIN:
                app._menu_closed()

    @staticmethod
    def _blank(r: dict) -> bool:
        return not (r["ch"].get().strip() or r["time"].get().strip())

    def _next(self, box) -> str:
        """Enter goes to the next box, and there's always one more row."""
        boxes = [x for r in self.rows for x in (r["ch_box"], r["time_box"])]
        i = boxes.index(box) + 1
        if i < len(boxes):
            boxes[i].focus_set()
            boxes[i].select_range(0, "end")
        return "break"

    def _paste(self, r: dict) -> str | None:
        """A whole list pasted at once ('25 4:34 PM' on each line) fills a row per line."""
        try:
            text = self.win.clipboard_get()
        except tk.TclError:
            return None
        lines = exchange.notes(text) if "\n" in text.strip() else []
        if not lines:
            return None                              # an ordinary paste into this box
        i = self.rows.index(r)
        for boss, ch, when in lines[:200]:
            while i < len(self.rows) and not self._blank(self.rows[i]):
                i += 1
            row = self.rows[i] if i < len(self.rows) else self._add_row()
            if boss:
                self._set_boss(row, boss)
            row["ch"].set(ch)
            row["time"].set(when)
        return "break"

    # ----------------------------------------------------------- reading
    def _read(self, r: dict, now: float) -> tuple[exchange.Row | None, str]:
        """(the timer, '') or (None, what's missing)."""
        ch, when = r["ch"].get().strip(), r["time"].get().strip()
        if when:
            killed, problem = exchange.resolve_kill(when, now)
            if killed is None:
                return None, problem
        if not ch:
            return None, "WHICH CHANNEL?"
        if not when:
            return None, "KILLED WHEN?"
        if any(x is not r and x["boss"] == r["boss"] and x["ch"].get().strip().isdigit()
               and int(x["ch"].get()) == int(ch) for x in self.rows):
            return None, f"CH. {int(ch)} IS HERE TWICE"
        return exchange.Row(r["boss"], int(ch), killed, self.app.respawn_min(r["boss"]) * 60), ""

    def refresh(self) -> None:
        app, th, now = self.app, self.app.th, time.time()
        if not self.rows[-1]["says"].winfo_exists():
            return
        if not self._blank(self.rows[-1]):
            self._add_row()
        good = 0
        for r in self.rows:
            if self._blank(r):
                r["says"].configure(text="")
                continue
            row, problem = self._read(r, now)
            if row is None:
                typing = self.win.focus_get() in (r["ch_box"], r["time_box"])
                r["says"].configure(text=problem, fg=th["dim"] if typing else th["late"])
                continue
            good += 1
            up = row.killed_at + row.duration
            text = exchange.fmt_time(up)
            mine = app.boards[row.boss].owner_of(row.channel)
            if mine is not None and mine.running:
                text += f", REPLACES {fmt_clock(mine.remaining(app.now()))}"
                color = th["warn"]
            else:
                text += f", UP FOR {fmt_clock(now - up)}" if up <= now else f", {fmt_clock(up - now)} LEFT"
                color = th["late"] if up <= now else th["fg"]
            r["says"].configure(text=text, fg=color)
        self.ok.configure(text=f"[ ADD {_timers(good)} ]" if good else "[ ADD TIMERS ]")
        self.note.configure(text="")
        used = list(dict.fromkeys(r["boss"] for r in self.rows if not self._blank(r))) or [self.rows[0]["boss"]]
        self.info.configure(text=f"When did each boss die, by your clock? It's {exchange.fmt_time(now)} now.\n"
                            "You can also paste a list, one per line, like 25 4:34 PM.\n\nRespawn: "
                            + ", ".join(f"{bosses.NAMES[b]} {app.respawn_min(b):g} min" for b in used))
        self._size()

    def _size(self) -> None:
        self.grid.update_idletasks()
        w, h = self.grid.winfo_reqwidth(), self.grid.winfo_reqheight()
        line = self.rows[0]["badge"].winfo_reqheight() + 4
        shown = min(h, h - (len(self.rows) - self.SHOWN) * line)
        self.view.configure(width=w, height=shown, scrollregion=(0, 0, w, h), yscrollincrement=line)

    def _see(self, box) -> None:
        """Keep the row being typed in view when the list is longer than the window."""
        self.grid.update_idletasks()
        top, h = box.winfo_y(), self.grid.winfo_reqheight()
        seen, shown = self.view.canvasy(0), int(self.view.cget("height"))
        if top - 4 < seen:
            self.view.yview_moveto(max(0, top - 4) / h)
        elif top + box.winfo_reqheight() + 4 > seen + shown:
            self.view.yview_moveto((top + box.winfo_reqheight() + 6 - shown) / h)

    def _tick(self) -> None:
        if self.win.winfo_exists():
            note = self.note.cget("text")
            self.refresh()
            self.note.configure(text=note)
            self.win.after(1000, self._tick)

    def submit(self) -> None:
        now = time.time()
        read = [self._read(r, now) for r in self.rows if not self._blank(r)]
        if not read:
            self.note.configure(text="NOTHING TO ADD YET")
            return
        bad = sum(1 for row, _p in read if row is None)
        if bad:
            self.win.focus_set()                     # so unfinished rows show in red
            self.refresh()
            self.note.configure(text=f"{_timers(bad)} NOT FINISHED. FIX OR EMPTY THE ROW.")
            return
        rows = [row for row, _p in read]
        self.close()
        self.app.put_timers(rows)
        self.app.flash(f"ADDED {_timers(len(rows))}", 4)
