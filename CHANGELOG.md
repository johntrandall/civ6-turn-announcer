# Changelog

## 0.8.1 (2026-12-29)

- **Fixed: the program stopped when the game started** (0.6.0 to 0.8.0). Civilization VI removes its log files when it starts and writes `net_message_debug.log` again when a game begins. On the pass after the file went, the program tried to open it again and ended with `FileNotFoundError`; the menu bar item went with it, and nothing brought it back until the next login. It now keeps running and starts over with the new log when it appears. Before 0.6.0 a launch agent restarted the program, which hid this.

## 0.8.0 (2026-12-29)

- **Speak for all players**: a switch in the menu, `--all-players`, or `all-players = yes` under `[options]`. For one computer that the whole room hears: every alert names the players ("Priya and Dave are left", "Dave is left"), the computer's own player included, and none says "you". Nothing passes between computers; each one's game log already records every player's turns.
- **Removed: `--remote` and the `[remote]` section**, which made one Mac speak on the others over ssh. It needed keys and Remote Login on every Mac, gave those Macs no menu or volume, and had never been run through a full game. Starting with `--remote` now stops with a message saying what to use; a `[remote]` section is ignored with a warning.

## 0.7.0 (2026-12-29)

- **Fixed: the menu bar icon never appeared on macOS 26 and later** (0.5.0 to 0.6.2). The item was made by Python, and from macOS 26 an item made by a "framework" build of Python (Homebrew's, python.org's) is not drawn: the program runs, nothing is logged, and no icon shows. The checks made for those versions pressed the menu's items by program and never looked at a screen, so they passed. The app now has a small native program of its own (`launcher.m`, compiled by `--install-app`) that shows the menu bar item; a person has seen it on macOS 27.
- **About** in the menu: the version, what the program is, and a link to this repository.
- Run from a terminal without the app, the program now says so when it cannot show a menu bar item, in place of silently showing none.
- `--install-app` on a Mac without Apple's command line tools says that the app will have no menu bar icon from macOS 26, and how to get one.

## 0.6.2 (2026-12-29)

- New icons: the menu bar item is "CIV" in a megaphone with sound coming out, and the app's icon is the same mark in gold on blue. Both are original drawings (`tools/draw-icons.swift`).

## 0.6.1 (2026-12-29)

- Fixed: installing the app over an older copy could leave it with a broken signature, silently. A folder that had been copied or restored (Migration Assistant, Time Machine) carries Finder attributes that make signing fail. The installer now clears them and the old signature first, and says so if signing still fails.

## 0.6.0 (2026-12-29)

On a Mac it is now an ordinary menu bar app that you open and quit.

- `--install-app` puts "Civ VI Turn Announcer" in Applications, with an icon. Open it like any other app; opening it again does nothing; **Quit** in its menu stops it. It can be opened in the middle of a game.
- **Start at login** is a switch in the menu (and `--start-at-login on|off`). The app switches it on the first time it runs and leaves it alone after that.
- This replaces the login item of 0.3.0, which macOS restarted whenever it stopped. `--install-login-item` still works and now installs the app with "Start at login" on. A computer-wide `/Library/LaunchAgents` file from `--install-login-item --system` has to be deleted by hand.
- The app's executable is a small compiled launcher that stays in charge of the program, so macOS records the app as the owner of the menu bar item (checked on macOS 27.2 in Control Center's own records, with a Python it had not seen before). Where macOS had already seen that Python show a menu bar item, System Settings, Menu Bar keeps calling it "Python".
- The menu bar item is shown as soon as the program starts, not only once a game has been found.
- Fixed: the volume slider's row in the menu was marked as switched off, which may have kept the slider from being dragged in 0.5.0.
- What has been checked on macOS 27.2: installing the app, opening it twice (one copy), the first-run "Start at login", every menu item pressed through AppKit, Quit, and stopping the app from outside. The open menu has still not been looked at on a screen.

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
