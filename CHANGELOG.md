# Changelog

## 0.5.0 (2026-12-28)

- macOS: a menu bar item with a volume slider, a switch for each kind of alert, and a test alert. A change takes effect at once and is kept in `~/.config/civ6-turn-announcer/menu.ini`. It is drawn with the system's own libraries through the Python standard library, so there is still nothing else to install. `--no-menu-bar` (or `menu-bar = no`) leaves it out.
- Each kind of alert can be switched off: `--skip new-turn`, `--skip two-left`, `--skip one-left`, `--skip only-you`, or `new-turn = no` and so on under `[options]`. An alert that is off is still printed, marked "(off)".
- What has been checked: the menu's switches and slider were pressed through AppKit on macOS 27 and each saved its choice; the running program picked the change up; the slider row was drawn off screen and looked at. The open menu has not yet been looked at on a screen.

## 0.4.3 (2026-12-28)

- `--volume PERCENT` (or `volume = PERCENT` under `[options]` in the settings file) sets how loud the voice and the chimes are, in percent of the computer's own volume, which is left alone. With `--remote`, the other Macs speak at the same setting. macOS tested; the Windows and Linux forms are written but not tested.

## 0.4.2 (2026-12-27)

- On the computer hosting a loaded game, "you" could be taken to be the last player in the host's list of players until you made a move; the host's player list no longer counts as your own command.
- If the game's player list disappears while the program runs (a saved game loaded in the same game session), the previous game's players are dropped and this game's are learned from their turns.
- A player name cut off by the game's line-length limit is no longer used.

## 0.4.1 (2026-12-27)

- Games loaded from a save now work. Such a game writes no player list to `GameCore.log`, so 0.4.0 found no human players and stayed silent. The program now also learns who the people are from `net_message_debug.log`: the host lists each one when the game loads, and only people complete turns. A player who had left before the game was loaded, whose slot a computer player took over, is not counted.
- Player names are also read from the game setup a loaded game sends (`NetGameConfig`), when the log includes them; the game cuts that line off, so some players may still be numbered.

## 0.4.0 (2026-11-26)

- One Mac for the whole household: `--remote PLAYER=user@host` (or a `[remote]` section in the settings file) speaks each player's alerts on that player's own Mac over ssh. A player who runs the program on their own Mac is left to their own copy.

## 0.3.0 (2026-11-25)

- macOS: `--install-login-item` starts it at login and keeps it running, listed in System Settings, Login Items as "Civ VI Turn Announcer"; `--uninstall-login-item` removes it; `--system` does either for every user of the computer.
- macOS: a computer-wide settings file, `/Library/Application Support/civ6-turn-announcer/config.ini`, used by a user who has none of their own.

## 0.2.0 (2026-11-25)

Made to be left running.

- Waits for a game when none has been started, where 0.1 stopped with an error.
- Silent in a game with fewer than two human players, unless `--single-player` is given. This changes 0.1, which announced turns in single-player games.
- Settings file `~/.config/civ6-turn-announcer/config.ini` for spoken names and options; `--config FILE` to use another.
- Homebrew: `brew services start johntrandall/tap/civ6-turn-announcer`.

## 0.1.1 (2026-11-25)

- Published to PyPI and to the `johntrandall/tap` Homebrew tap; the README install lines now use them. No change to behavior.

## 0.1.0 (2026-11-25)

First release.

- Announces a new turn, "X and you are left" when you are one of the last two players, and "Only you are left" when everybody is waiting for you.
- Three modes: `announce` (spoken), `sfx` (chimes), and `silent` (terminal only).
- Spoken names for players with `--name PLAYER=SPOKEN`.
- `--everyone`, `--notify`, `--state`, `--replay`, and `--test`.
- Tested on macOS with the Steam edition in a live four-player game. Windows and Linux support is written but not tested.
