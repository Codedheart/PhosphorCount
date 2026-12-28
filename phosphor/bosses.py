"""The bosses you can keep timers for, and their row icons.

Icons are simple, generic pixel art in the same style as Phosphor Tools' app icons: lit from the
top left, shaded on the right. Each has its own outline, so no two depend on colour to be told
apart. Marks in the bitmaps:

  '#' the palette's colour (it follows hover / pressed / cooldown states)   'o' the same in shade
  'c' the boss's own fixed colour, see ACCENTS                              'k' the same in shade
  'w' a highlight on it                                                     '.' empty

Red is left out on purpose: in this app it means "overdue".
"""
from __future__ import annotations

# (id, name) in menu order. ids are used in config.json and as group-session keys: don't change them.
BOSSES: list[tuple[str, str]] = [
    ("mm", "Mushmom"),
    ("zm", "Zombie Mushmom"),
    ("st", "Stumpy"),
    ("sh", "Shade"),
    ("rm", "Rotting Mushmom"),
    ("kc", "King Clang"),
]
IDS = [b for b, _n in BOSSES]
NAMES = dict(BOSSES)
DEFAULT = "mm"
# short enough for the header status line ("Z.MUSHMOM CH.25 UP")
SHORT = {"mm": "MUSHMOM", "zm": "Z.MUSHMOM", "st": "STUMPY", "sh": "SHADE", "rm": "R.MUSHMOM", "kc": "K.CLANG"}


def valid(boss) -> bool:
    return boss in NAMES


W, H = 11, 9     # icon grid: 11 x 9 pixels

_SPOTTED = ["...ccccc...",        # round cap with pale spots
            ".cwwcccccc.",
            "ccwwcccwcck",
            "cccccccccck",
            "cwcccwwccck",
            ".kkkkwwkkk.",
            "....##o....",
            "....##o....",
            "...####o..."]

_CRACKED = ["...ccc.cc..",        # split, broken cap on a crooked stem
            ".ccccc.ccc.",
            "ccccc.cccck",
            "cccccc.cc..",
            "ccccc.cck..",
            ".kkkk.kkkk.",
            "....##o....",
            "...##o.....",
            "..####o...."]

_DRIPPING = ["....ccc....",       # cap melting over its edge
             "..cwwccck..",
             ".cwccccccck",
             ".cccccccckk",
             "ccccccccckk",
             "ckcckkcckck",
             "c.ck##ck.ck",
             "k.c.##k..ck",
             "..k###o...k"]

_STUMP = ["..#######..",          # cut top with a ring, bark, roots
          ".##ooooo##.",
          ".#oo###oo#.",
          ".##ooooo##.",
          ".c#######k.",
          ".cckccckck.",
          ".cckcckkck.",
          "ccckcckkckk",
          "ck.ck.ck.kk"]

_GHOST = ["...#####...",          # hollow eyes, ragged hem
          "..#######o.",
          ".#..##..#oo",
          ".#..##..#oo",
          ".########oo",
          ".########oo",
          ".#######ooo",
          ".#######ooo",
          ".#.##.##.o."]

_CRAB = ["....ccc....",           # raised claws, shell on its back
         "##.cwwck.##",
         "#.cwcccck.#",
         "##ckkkcck##",
         ".#ckcckck#.",
         "..kkkkkkk..",
         ".########o.",
         "#.######o.o",
         "#.#.#.o.o.o"]

ICONS: dict[str, list[str]] = {"mm": _SPOTTED, "zm": _CRACKED, "rm": _DRIPPING,
                               "st": _STUMP, "sh": _GHOST, "kc": _CRAB}
# fixed colours for the 'c' / 'k' / 'w' pixels: mushroom caps, bark and the crab's shell
ACCENTS: dict[str, str] = {"mm": "#FF8A1E", "zm": "#9C9C9C", "rm": "#3D9BFF", "st": "#B9793F", "kc": "#D9B26F"}
