# Phosphor Count

A small always-on-top **boss respawn timer** for **MapleStory Classic**, with one countdown per channel. It
never touches the game or presses keys for you.

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" width="800" alt="Demo of Phosphor Count: starting a timer, a boss coming back up, switching bosses and sharing timers with a group"></a>
  <br>
  <a href="docs/demo.mp4">Watch it in full quality</a>
</p>

## Download

1. Get **`PhosphorCount-windows.zip`** from the [latest release](../../releases/latest).
2. Right-click it and choose **Extract All…**. Keep the folder somewhere like Documents or the Desktop.
3. Double-click **`PhosphorCount.exe`**. If Windows says "Windows protected your PC", click **More info**,
   then **Run anyway**.

## At a glance

<p align="center">
  <a href="docs/infographic.png"><img src="docs/infographic.png" width="640" alt="How to read a Phosphor Count timer, what each button does, and how to host a group session. The same information is written out on this page."></a>
</p>

## Controls

| | |
|---|---|
| **+** | Add a timer, then type its channel |
| **Ch.** number | Click to change the channel |
| Boss icon | The boss died. Starts the countdown |
| Copy icon | Copy that timer's status to paste in chat |
| **X** | Hold for 3 seconds to delete the timer |
| Boss name | Switch boss. Each one keeps its own timers |
| **BY CH / BY TIME** | Sort by channel or by time left |
| Right-click | Respawn time, colors, opacity and everything else |

- A timer turns yellow in its last 5 minutes, then flashes and counts up in red once the boss is up.
- **+1 UP** next to the boss name means a different boss is up.
- The respawn time is **80 minutes** unless you change it with right-click > **Respawn time**.
- Timers keep counting while the app is closed.

**Bosses:** Mushmom, Zombie Mushmom, Stumpy, Shade, Rotting Mushmom and King Clang.

## See who's up in the game's channel menu

Right-click > **Mark channels in the game's menu**, then open **CHANGE CHANNEL** in the game. The channels get
a border, so you can see where to go next:

- **Green:** the timer has run out, so the boss should be up.
- **Yellow:** no time on it, so nobody knows. Worth a look if you're passing by.
- **No border:** still counting down.

- It marks the boss you have on screen in Phosphor Count. Switch boss and the borders switch too.
- The borders disappear when you close the menu, and you can click right through them.
- **This is off until you turn it on**, because it has to look at the screen to find the menu. It only looks while
  the game is in front and you have a timer running for that boss. Nothing is saved or sent anywhere.

## Group sessions

Hunt with friends on one shared set of timers. There's nothing to set up and no account to make.

- **To host:** right-click > **Host a group session...** and send your friends the 6-letter code.
- **To join:** right-click > **Join a group session...** and type the code.

Everyone sees the same list, and changes show up for the whole group within about a second. If several people
press the boss icon at once, only the first one counts. Your own timers come back when you leave.

Anyone with the code can change the timers, so only share it with your group.

## Add kill times you wrote down

Right-click > **Add kill times...** to turn a list of kills into running timers.

<p align="center">
  <img src="docs/add_kill_times.png" width="640" alt="The Add kill times window with four rows filled in: Mushmom on channels 25 and 7, Shade on channels 31 and 32. Each row shows the kill time, when the boss is back up and how long is left.">
</p>

1. Pick the boss, then type the channel and when it died by your own clock, like `4:34 PM`.
2. Check **BACK UP AT** to see when it respawns. Red means it's already up.
3. Press **ADD TIMERS** when they're all in.

You can also paste a whole list into any box, one kill per line, like `25 4:34 PM`.

## Send your timers to a friend

This gives your friend their own copy. To keep sharing one list, use a group session instead.

| | You | Your friend |
|---|---|---|
| **As text** | Right-click > **Export timers > Clipboard**, then paste it in a chat | Copies the text, then right-click > **Import timers > Clipboard** |
| **With a code** | Right-click > **Export timers > Share code...** and send the code | Right-click > **Import timers > Share code...** and types it |

- Times are converted to your friend's time zone.
- If they already have a time on the same channel, they choose which one to keep.
- You're told when someone has used your code. It works until you stop sharing or close the app.

## Good to know

- **Updates** install themselves when you start the app. Your timers and settings are kept.
- **Building your own version?** See [running your own group server](docs/group-server.md).

## Credits

VT323 font by Peter Hull, SIL Open Font License.
