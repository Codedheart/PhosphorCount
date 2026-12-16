"""The bosses you can keep timers for, and their row icons.

Icons are simple, generic pixel art: three mushrooms that differ by cap colour, a ghost, a
leafless tree and a hermit crab. In the bitmaps '#' is drawn in the palette's colour (it follows
hover / pressed / cooldown states) and 'c' (a mushroom cap, the crab's shell) is drawn in a fixed
colour, so those icons can be told apart in every palette.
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

_MUSHROOM = ["...ccccc...",
             ".ccccccccc.",
             "ccccccccccc",
             "ccccccccccc",
             ".ccccccccc.",
             "....###....",
             "....###....",
             "....###....",
             "...#####..."]

_GHOST = ["...#####...",
          "..#######..",
          ".##.###.##.",
          ".##.###.##.",
          ".#########.",
          ".#########.",
          ".#########.",
          ".#########.",
          ".#.##.##.#."]

_TREE = ["#....#....#",
         ".#..#.#..#.",
         "..#.#.#.#..",
         "...##.##...",
         "....###....",
         ".....#.....",
         ".....#.....",
         ".....#.....",
         "...#####..."]

_HERMIT_CRAB = [".....ccc...",           # spiral shell on its back
                "...cc...cc.",
                "..c..ccc..c",
                "..c.c..c..c",
                "#.c.c.cc..c",           # eye
                "##.c.....c.",           # claw
                "###.ccccc..",
                "######.....",           # body
                ".#.#.#.#..."]           # legs

ICONS: dict[str, list[str]] = {"mm": _MUSHROOM, "zm": _MUSHROOM, "rm": _MUSHROOM,
                               "sh": _GHOST, "st": _TREE, "kc": _HERMIT_CRAB}
# fixed colours for the 'c' pixels: mushroom caps and the crab's shell
CAPS: dict[str, str] = {"mm": "#FF8A1E", "zm": "#9C9C9C", "rm": "#3D9BFF", "kc": "#D9B26F"}
