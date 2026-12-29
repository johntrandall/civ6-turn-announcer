"""Spoken turn alerts for live multiplayer Civilization VI, read from the game's own log files.

The game writes every player's turn state to ``net_message_debug.log`` while a multiplayer game runs.
This module follows that file and tells you three things: a new turn started, you are one of the last
two players still playing, and you are the last one everybody is waiting for.

The module has two halves:

* ``Tracker`` is pure logic. Feed it log lines; it returns ``Event`` objects. It does no input or output,
  so it is what the tests exercise.
* Everything else finds the log folder, follows the file, and turns events into speech, a chime, or a
  desktop notification on the current operating system.
"""

from __future__ import annotations

import argparse
import configparser
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

__version__ = "0.7.0"

MESSAGE_LOG = "net_message_debug.log"
PLAYER_LIST_LOG = "GameCore.log"

# Lines in net_message_debug.log.
_TURN_ACTIVE = re.compile(r"Player (\d+) set TurnActive ([01]),")
_GAME_TURN = re.compile(r"Game Turn: (\d+)")
_END_OF_TURN = "Turn Phase: End of Game Turn"
_PLAYER_NAME = re.compile(r"m_playerID\((\d+)\).*NETWORK_NAME=Char\{([^@}]+)")
# Only people complete turns; the host also lists each person once, at load, as PlayerSnapshotStatus.
_HUMAN_COMMAND = re.compile(
    r"GameCore (?:SEND|RECV \(\d+\)): (?:PlayerTurnComplete|GameTurnComplete|PlayerTurnUnready|PlayerSnapshotStatus): ePlayer=(\d+)"
)
# The game setup, one entry per player: PLAYER_<n>=TypedVariantMap(PLAYER_ID=Int(<n>), ... NETWORK_NAME=Char{name@...}
_CONFIG_ENTRY = re.compile(r"PLAYER_(\d+)=TypedVariantMap\(")
_NETWORK_NAME = re.compile(r"NETWORK_NAME=Char\{([^@}]+)")
# Only this computer's own player produces SEND lines, so they identify who "you" are.
# The host also SENDs PlayerSnapshotStatus for every player when a saved game loads, so that one is not "you".
_LOCAL_SEND = re.compile(r"GameCore SEND: (?!PlayerSnapshotStatus)\w+: (?:ePlayer|Unit=\d+, Owner)=(\d+)")
# Lines in GameCore.log.
_SLOT_STATUS = re.compile(r"Player (\d+): .*SlotStatus - (\w+)")

NEW_TURN = "new_turn"
TWO_LEFT = "two_left"
ONE_LEFT = "one_left"
ONLY_YOU = "only_you"
KINDS = (NEW_TURN, TWO_LEFT, ONE_LEFT, ONLY_YOU)


def kind_key(kind: str) -> str:
    """The name of a kind of alert on the command line and in the settings files: new-turn, two-left, ..."""
    return kind.replace("_", "-")


@dataclass(frozen=True)
class Event:
    """One thing worth telling the player."""

    kind: str  # NEW_TURN, TWO_LEFT, ONE_LEFT or ONLY_YOU
    text: str  # as shown, with in-game player names
    speech: str  # as spoken, with the spoken-name list applied
    target: Optional[str] = None  # None: for this computer's player. A player name: for that player's computer.


@dataclass
class Tracker:
    """Turns log lines into events.

    ``humans`` is the set of player numbers that are people, not computer players; only their turn state
    counts. ``everyone`` also reports the last two and the last one after this computer's player has
    finished (by default a finished player hears nothing until the next turn). Nothing is reported for a
    game with fewer than two humans unless ``single_player`` is set, so the program can be left running.

    The humans come from the player list in GameCore.log when the game wrote one (``humans_from_list``).
    A game loaded from a save writes no such list, so until one appears a player counts as a human once
    net_message_debug.log shows them completing a turn or listed by the host as PlayerSnapshotStatus;
    computer players do neither.
    """

    humans: set = field(default_factory=set)
    humans_from_list: bool = False
    spoken_names: dict = field(default_factory=dict)
    everyone: bool = False
    single_player: bool = False
    remote_players: set = field(default_factory=set)  # player names announced to on their own computers
    local_player: Optional[int] = None
    names: dict = field(default_factory=dict)
    active: dict = field(default_factory=dict)
    turn: Optional[int] = None
    _awaiting_start: set = field(default_factory=set)
    _new_turn_pending: bool = False
    _last_report: str = ""
    _last_remote: dict = field(default_factory=dict)

    def label(self, player: int) -> str:
        return self.names.get(player, f"Player {player}")

    def _spoken(self, player: int) -> str:
        label = self.label(player)
        return self.spoken_names.get(label, label)

    def still_playing(self) -> list:
        return sorted(player for player in self.humans if self.active.get(player) == 1)

    def feed(self, line: str) -> list:
        """Process one log line and return the events it causes (usually none)."""
        match = _TURN_ACTIVE.search(line)
        if match:
            events = self._turn_active(int(match.group(1)), int(match.group(2)))
            return events if (self.single_player or len(self.humans) >= 2) else []
        if _END_OF_TURN in line:
            # The next time each human goes active is the start of a new turn,
            # not somebody taking a finished turn back.
            self._new_turn_pending = True
            self._awaiting_start = set(self.humans)
            return []
        match = _GAME_TURN.search(line)
        if match:
            self.turn = int(match.group(1))
            return []
        match = _HUMAN_COMMAND.search(line)
        if match and not self.humans_from_list:
            # No player list (a game loaded from a save): only people complete turns.
            self.humans.add(int(match.group(1)))
        match = _LOCAL_SEND.search(line)
        if match:
            self.local_player = int(match.group(1))
            return []
        if "NetPlayerInfo" in line:
            match = _PLAYER_NAME.search(line)
            if match:
                self.names[int(match.group(1))] = match.group(2)
        elif "NetGameConfig" in line:
            # A loaded game sends every player's setup in one line; people's entries carry their network name.
            starts = [(m.start(), int(m.group(1))) for m in _CONFIG_ENTRY.finditer(line)]
            for index, (start, player) in enumerate(starts):
                end = starts[index + 1][0] if index + 1 < len(starts) else len(line)
                name = _NETWORK_NAME.search(line, start, end)
                # The game cuts this line off at about 32 KB; a name that runs to the cut is partial, so skip it.
                if name and name.end() < len(line.rstrip("\r\n")):
                    self.names.setdefault(player, name.group(1))
        return []

    def _turn_active(self, player: int, value: int) -> list:
        if player not in self.humans:
            return []
        self.active[player] = value
        if value == 1 and player in self._awaiting_start:
            # Start of a turn: every human goes active in one burst. Announce the turn once.
            self._awaiting_start.discard(player)
            if self._new_turn_pending:
                self._new_turn_pending = False
                self._last_report = ""
                self._last_remote = {}
                text = f"Turn {self.turn}" if self.turn is not None else "New turn"
                events = [Event(NEW_TURN, text, text)]
                for other in sorted(self.humans):
                    if other != self.local_player and self.label(other) in self.remote_players:
                        events.append(Event(NEW_TURN, text, text, target=self.label(other)))
                return events
            return []
        return self._report_left() + self._report_remote()

    def _report_remote(self) -> list:
        """The same last-two and last-one reports, from the point of view of each remote player."""
        still = self.still_playing()
        if len(still) not in (1, 2):
            return []
        events = []
        for player in still:
            label = self.label(player)
            if player == self.local_player or label not in self.remote_players:
                continue
            if len(still) == 1:
                kind, message = ONLY_YOU, "Only you are left"
            else:
                other = still[0] if still[1] == player else still[1]
                kind, message = TWO_LEFT, f"{self._spoken(other)} and you are left"
            if message != self._last_remote.get(player):
                self._last_remote[player] = message
                events.append(Event(kind, message, message, target=label))
        return events

    def _report_left(self) -> list:
        still = self.still_playing()
        if len(still) not in (1, 2):
            return []  # silent while three or more are playing, so the first finisher is not announced
        local_is_left = self.local_player in still
        if not local_is_left and not self.everyone:
            return []
        others = [player for player in still if player != self.local_player]
        if local_is_left and not others:
            kind, text, speech = ONLY_YOU, "Only you are left", "Only you are left"
        elif local_is_left:
            kind = TWO_LEFT
            text = f"{self.label(others[0])} and you are left"
            speech = f"{self._spoken(others[0])} and you are left"
        elif len(others) == 2:
            kind = TWO_LEFT
            text = f"{self.label(others[0])} and {self.label(others[1])} are left"
            speech = f"{self._spoken(others[0])} and {self._spoken(others[1])} are left"
        else:
            kind = ONE_LEFT
            text = f"{self.label(others[0])} is left"
            speech = f"{self._spoken(others[0])} is left"
        if text == self._last_report:
            return []  # somebody took a turn back and the same people are left again
        self._last_report = text
        return [Event(kind, text, speech)]


def read_humans(player_list_log: Path) -> set:
    """Player numbers whose slot is a person, from the player lists the game writes to GameCore.log.

    The game writes the list several times while a game is set up; the last status of each slot wins.
    """
    status = {}
    try:
        with open(player_list_log, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                match = _SLOT_STATUS.search(line)
                if match:
                    status[int(match.group(1))] = match.group(2)
    except OSError:
        return set()
    return {player for player, slot in status.items() if slot == "Human"}


def candidate_log_folders() -> list:
    """Where the game keeps its Logs folder, most likely first, for the current operating system."""
    home = Path.home()
    game = "Sid Meier's Civilization VI"
    system = platform.system()
    if system == "Darwin":
        support = home / "Library" / "Application Support" / game
        return [support / "Firaxis Games" / game / "Logs", support / "Logs"]
    if system == "Windows":
        folders = []
        for documents in (home / "Documents", home / "OneDrive" / "Documents"):
            for name in (game, f"{game} (Epic)"):
                folders.append(documents / "My Games" / name / "Logs")
        return folders
    return [
        home / ".local" / "share" / "aspyr-media" / game / "Logs",
        home / ".local" / "share" / "aspyr-media" / game / "Firaxis Games" / game / "Logs",
    ]


def find_log_folder(explicit: Optional[str]) -> Path:
    if explicit:
        folder = Path(explicit).expanduser()
        if not (folder / MESSAGE_LOG).exists():
            raise SystemExit(f"No {MESSAGE_LOG} in {folder}.")
        return folder
    candidates = candidate_log_folders()
    for folder in candidates:
        if (folder / MESSAGE_LOG).exists():
            return folder
    looked = "\n  ".join(str(folder) for folder in candidates)
    raise SystemExit(
        f"Could not find {MESSAGE_LOG}. Start a multiplayer game first, or pass --logs FOLDER.\n"
        f"Looked in:\n  {looked}"
    )


def wait_for_log_folder(explicit: Optional[str], tick=None) -> Path:
    """Like find_log_folder, but waits for the game to write its log instead of stopping.

    This is what lets the program run all the time, started at login, before any game exists.
    """
    said = False
    while True:
        try:
            return find_log_folder(explicit)
        except SystemExit:
            if not said:
                print(f"No {MESSAGE_LOG} yet. Waiting for a multiplayer game to start.", flush=True)
                said = True
            for _ in range(20):
                if tick:
                    tick()  # keeps the menu bar item going while there is no game yet
                time.sleep(0.25)


SYSTEM_CONFIG = Path("/Library/Application Support/civ6-turn-announcer/config.ini")


def default_config_path() -> Path:
    """The user's settings file; on macOS a computer-wide one is used when the user has none."""
    user = Path.home() / ".config" / "civ6-turn-announcer" / "config.ini"
    if not user.exists() and platform.system() == "Darwin" and SYSTEM_CONFIG.exists():
        return SYSTEM_CONFIG
    return user


def load_config(path: Path) -> tuple:
    """Read the optional settings file: [names], [options], and [remote] sections.

    Returns (names, options, remote). A missing file gives three empty dictionaries.
    """
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # player names are case-sensitive
    try:
        with open(path, encoding="utf-8") as handle:
            parser.read_file(handle)
    except OSError:
        return {}, {}, {}
    names = dict(parser["names"]) if parser.has_section("names") else {}
    options = dict(parser["options"]) if parser.has_section("options") else {}
    remote = dict(parser["remote"]) if parser.has_section("remote") else {}
    return names, options, remote


def _truthy(value: str) -> bool:
    return value.strip().lower() in ("1", "yes", "true", "on")


def _falsy(value: str) -> bool:
    return value.strip().lower() in ("0", "no", "false", "off")


def menu_choices_path() -> Path:
    """Where the menu bar item keeps what was chosen there. Written by the program, not by hand."""
    return Path.home() / ".config" / "civ6-turn-announcer" / "menu.ini"


def load_menu_choices(path: Path) -> tuple:
    """What was chosen in the menu bar: (volume, {kind: on}). A missing or unreadable file gives (None, {})."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, configparser.Error):
        return None, {}
    chosen = dict(parser["menu"]) if parser.has_section("menu") else {}
    try:
        volume = _volume(chosen["volume"]) if "volume" in chosen else None
    except argparse.ArgumentTypeError:
        volume = None
    kinds = {}
    for kind in KINDS:
        value = chosen.get(kind_key(kind), "")
        if _truthy(value) or _falsy(value):
            kinds[kind] = _truthy(value)
    return volume, kinds


def save_menu_choices(path: Path, volume: Optional[float], skip: Iterable[str]) -> None:
    """Write the menu bar choices in one step, so a reader never sees half a file."""
    skip = set(skip)
    lines = ["# Chosen in the civ6-turn-announcer menu bar item. The program rewrites this file.", "[menu]"]
    if volume is not None:
        lines.append(f"volume = {volume:g}")
    lines += [f"{kind_key(kind)} = {'no' if kind in skip else 'yes'}" for kind in KINDS]
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(partial, path)


def apply_menu_choices(arguments, choices: tuple, starting: bool = False) -> None:
    """Put the menu bar choices over the settings. At the start the command line still wins; a choice made in the
    menu while the program runs wins over everything, being the latest thing the person asked for."""
    volume, kinds = choices
    if volume is not None and not (starting and arguments.volume_given):
        arguments.volume = volume
    for kind, on in kinds.items():
        if starting and kind in arguments.skip_given:
            continue
        (arguments.skip.discard if on else arguments.skip.add)(kind)


def apply_config(arguments) -> None:
    """Fill in whatever the command line left unset from the settings file. The command line wins."""
    path = Path(arguments.config).expanduser() if arguments.config else default_config_path()
    names, options, remote = load_config(path)
    arguments.volume_given = arguments.volume is not None
    arguments.skip_given = {kind for kind in KINDS if kind_key(kind) in arguments.skip}
    arguments.skip = set(arguments.skip_given)
    arguments.skip.update(kind for kind in KINDS if _falsy(options.get(kind_key(kind), "")))
    if _falsy(options.get("menu-bar", "")):
        arguments.no_menu_bar = True
    arguments.name = list(names.items()) + list(arguments.name)
    arguments.remote = list(remote.items()) + list(arguments.remote)
    if arguments.mode is None:
        mode = options.get("mode", "announce").strip().lower()
        arguments.mode = mode if mode in ("announce", "sfx", "silent") else "announce"
    for flag, key in (("everyone", "everyone"), ("notify", "notify"), ("single_player", "single-player")):
        if not getattr(arguments, flag) and _truthy(options.get(key, "")):
            setattr(arguments, flag, True)
    if arguments.logs is None and options.get("logs"):
        arguments.logs = options["logs"]
    if arguments.volume is None and options.get("volume", "").strip():
        try:
            arguments.volume = _volume(options["volume"])
        except argparse.ArgumentTypeError as error:
            print(f"{path}: volume = {options['volume'].strip()} ignored: {error}", file=sys.stderr, flush=True)
    apply_menu_choices(arguments, load_menu_choices(menu_choices_path()), starting=True)


# --- the macOS app ------------------------------------------------------------------------------------
#
# On a Mac the program is an ordinary menu bar app, "Civ VI Turn Announcer", which the user opens and quits.
# The app is a small folder this program writes; it is not downloaded, so macOS does not hold it back.
#
# Its executable is a small native program (launcher.m, compiled when the app is installed). It shows the menu
# bar item and starts this program as its child. The menu bar item has to be native: from macOS 26, an item
# made by a "framework" build of Python (Homebrew's, python.org's) is never drawn, with no error anywhere.
# It is also what makes macOS list the item and the login item under the app's name.

APP_NAME = "Civ VI Turn Announcer"
BUNDLE_ID = "io.github.johntrandall.civ6-turn-announcer"
QUIT_STATUS = 86  # how the menu bar item says "the user chose Quit" when it ends
_LSREGISTER = (
    "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
)
_SYSTEM_AGENT = Path("/Library/LaunchAgents") / f"{BUNDLE_ID}.plist"


def app_places() -> list:
    """Where the app may be: for every user of the computer, then for this user only."""
    return [Path("/Applications") / f"{APP_NAME}.app", Path.home() / "Applications" / f"{APP_NAME}.app"]


def find_app() -> Optional[Path]:
    for app in app_places():
        if (app / "Contents" / "Info.plist").exists():
            return app
    return None


def user_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.plist"


def app_files(command: str, app: Path, native: bool = True) -> dict:
    """The app's files that are plain text, as {path: bytes}. Pure, so it can be tested.

    native: the app's executable is the compiled launcher, which shows the menu bar item itself.
    """
    quoted = command.replace("'", "'\\''")
    menu = " --native-menu-bar" if native else ""
    info = {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleExecutable": "civ6-turn-announcer-launcher",
        "CFBundleIconFile": "AppIcon",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": __version__,
        "CFBundleVersion": __version__,
        "CFBundleInfoDictionaryVersion": "6.0",
        "LSUIElement": True,  # a menu bar app: no Dock icon, no menu of its own
        "LSMinimumSystemVersion": "11.0",
        "Civ6TurnAnnouncerCommand": command,  # read by the launcher, which asks the command for its settings
    }
    launch = (
        "#!/bin/sh\n"
        "# Started by the app. Output goes to the user's Logs folder.\n"
        'mkdir -p "$HOME/Library/Logs"\n'
        f"exec '{quoted}' --app{menu} >> \"$HOME/Library/Logs/civ6-turn-announcer.log\" 2>&1\n"
    )
    return {
        app / "Contents" / "Info.plist": plistlib.dumps(info),
        app / "Contents" / "Resources" / "launch.sh": launch.encode("utf-8"),
    }


def login_agent(app: Path) -> bytes:
    """The launch agent that opens the app once at login. It does not keep it running: Quit means quit."""
    return plistlib.dumps(
        {
            "Label": BUNDLE_ID,
            "ProgramArguments": ["/usr/bin/open", "-g", str(app)],
            "AssociatedBundleIdentifiers": [BUNDLE_ID],
            "RunAtLoad": True,
            "LimitLoadToSessionType": "Aqua",
        }
    )


def _compile_launcher(target: Path) -> bool:
    """Compile launcher.m into the app. False when this Mac has no compiler; the app then uses a shell script."""
    source = Path(__file__).with_name("launcher.m")
    try:
        # Without the developer tools, /usr/bin/cc only puts an "install the tools" window on the screen.
        tools = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True).stdout.strip()
        if not tools or not Path(tools).exists() or not source.exists():
            return False
        for architectures in (["-arch", "arm64", "-arch", "x86_64"], []):
            command = ["/usr/bin/cc", "-Os", "-fobjc-arc", "-framework", "Cocoa", *architectures]
            command += ["-mmacosx-version-min=11.0", "-o", str(target), str(source)]
            if subprocess.run(command, capture_output=True).returncode == 0:
                return True
    except OSError:
        pass
    return False


def _launchctl(*arguments: str) -> int:
    return subprocess.run(["launchctl", *arguments], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode


def write_app(app: Path, command: str) -> bool:
    """Write the app folder. Returns whether the launcher was compiled (and so the app is listed by name)."""
    executable = app / "Contents" / "MacOS" / "civ6-turn-announcer-launcher"
    executable.parent.mkdir(parents=True, exist_ok=True)
    partial = executable.with_name(executable.name + ".partial")
    compiled = _compile_launcher(partial)
    for path, content in app_files(command, app, native=compiled).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o755 if path.suffix == ".sh" else 0o644)
    for name in ("AppIcon.icns", "MenuBarIcon.png"):
        picture = Path(__file__).with_name(name)
        if picture.exists():
            shutil.copyfile(picture, app / "Contents" / "Resources" / name)
    if not compiled:
        partial.write_text('#!/bin/sh\nexec /bin/sh "$(dirname "$0")/../Resources/launch.sh"\n', encoding="utf-8")
    partial.chmod(0o755)
    os.replace(partial, executable)
    # Sign the app for this Mac only. An app folder that was copied or restored (Migration Assistant, Time Machine)
    # carries Finder attributes that make signing fail, and an older signature may be left from a version whose
    # executable was a script: clear both first.
    shutil.rmtree(app / "Contents" / "_CodeSignature", ignore_errors=True)
    subprocess.run(["xattr", "-cr", str(app)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if shutil.which("codesign"):
        signing = subprocess.run(["codesign", "--force", "--sign", "-", str(app)], capture_output=True, text=True)
        if signing.returncode != 0:
            print(f"Could not sign {app}: {signing.stderr.strip()}", file=sys.stderr)
    if os.path.exists(_LSREGISTER):
        subprocess.run([_LSREGISTER, "-f", str(app)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return compiled


def _own_command(command: Optional[str]) -> str:
    command = command or shutil.which("civ6-turn-announcer")
    if not command:
        raise SystemExit("Could not find the civ6-turn-announcer command on PATH. Pass --command /full/path/to/it.")
    return str(Path(command).absolute())


def install_app(command: Optional[str]) -> int:
    if platform.system() != "Darwin":
        raise SystemExit("--install-app is for macOS. On other systems, run the command in a terminal.")
    command = _own_command(command)
    everyone, mine = app_places()
    app = everyone if os.access(everyone if everyone.exists() else everyone.parent, os.W_OK) else mine
    try:
        compiled = write_app(app, command)
    except PermissionError as error:
        raise SystemExit(f"{error}\nCould not write {app}.")
    # Coming from a version before 0.6.0: stop the old job that macOS kept restarting, drop a second copy of
    # the app, and turn the old login item into the new kind, which only opens the app.
    if os.getuid() != 0:
        _launchctl("bootout", f"gui/{os.getuid()}/{BUNDLE_ID}")
    if app == everyone and (mine / "Contents" / "Info.plist").exists():
        shutil.rmtree(mine, ignore_errors=True)
    if user_agent_path().exists():
        set_start_at_login(True)
    print(f"Installed {app}")
    print(f'Open "{APP_NAME}" from Applications, Launchpad, or Spotlight; its icon appears in the menu bar.')
    print('Its menu has "Start at login" (on the first time it runs) and "Quit".')
    if not compiled:
        print("This Mac has no compiler, so the app could not get its own menu bar program. The alerts work, but")
        print("from macOS 26 the menu bar icon will not appear. Install Apple's command line tools")
        print("(xcode-select --install) and run this command again.")
    print("Its output goes to ~/Library/Logs/civ6-turn-announcer.log")
    return 0


def uninstall_app() -> int:
    if platform.system() != "Darwin":
        raise SystemExit("--uninstall-app is for macOS.")
    set_start_at_login(False)
    removed = []
    for app in app_places():
        if app.exists():
            try:
                shutil.rmtree(app)
                removed.append(str(app))
            except PermissionError as error:
                raise SystemExit(f"{error}\nRemoving {app} needs sudo.")
    print(f"Removed {', '.join(removed)}" if removed else "The app was not installed.")
    print("If it is running, choose Quit from its menu.")
    return 0


def start_at_login_state() -> str:
    """"on", "off", or "computer" when it is set for every user of this Mac (which one user cannot change)."""
    if user_agent_path().exists():
        return "on"
    return "computer" if _SYSTEM_AGENT.exists() else "off"


def set_start_at_login(on: bool) -> bool:
    """Switch this user's "Start at login". Returns whether it is on afterwards."""
    path = user_agent_path()
    if on:
        app = find_app()
        if app is None:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(login_agent(app))
        return True
    if path.exists():
        path.unlink()
    _launchctl("bootout", f"gui/{os.getuid()}/{BUNDLE_ID}")
    return False


def _first_run_marker() -> Path:
    return Path.home() / ".config" / "civ6-turn-announcer" / "start-at-login-offered"


class AlreadyRunning(Exception):
    pass


def begin_app_run() -> object:
    """What the app does when opened: make sure it is the only copy, and on its first run for this user
    switch "Start at login" on. Returns the lock, which must be kept for as long as the program runs."""
    import fcntl

    folder = Path.home() / ".config" / "civ6-turn-announcer"
    folder.mkdir(parents=True, exist_ok=True)
    lock = open(folder / "app.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise AlreadyRunning()
    app = find_app()
    try:
        if app is not None and os.access(app, os.W_OK):
            with open(app / "Contents" / "Info.plist", "rb") as handle:
                installed = plistlib.load(handle).get("CFBundleShortVersionString")
            if installed != __version__ and shutil.which("civ6-turn-announcer"):
                write_app(app, _own_command(None))  # the command was upgraded: bring the app's own files along
    except (OSError, ValueError, SystemExit):
        pass
    marker = _first_run_marker()
    if not marker.exists():
        if start_at_login_state() == "off":
            set_start_at_login(True)
        marker.write_text("Start at login was switched on once, the first time the app ran. This file stops it being done again.\n")
    return lock


# --- alerts -----------------------------------------------------------------------------------------

_MAC_SOUNDS = {NEW_TURN: "Glass", TWO_LEFT: "Tink", ONE_LEFT: "Pop", ONLY_YOU: "Sosumi"}


def _run_detached(command: list) -> None:
    """Start a command and do not wait for it; a missing program is not an error worth stopping for."""
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def _volume(value: str) -> float:
    """A loudness in percent of the computer's own volume: above 0, up to 100. A trailing % is allowed."""
    try:
        percent = float(str(value).strip().rstrip("%"))
    except ValueError:
        raise argparse.ArgumentTypeError("use a number of percent from 1 to 100, for example --volume 25")
    if not 0 < percent <= 100:
        raise argparse.ArgumentTypeError("use a number of percent from 1 to 100, for example --volume 25")
    return percent


def _mac_speech(text: str, volume: Optional[float]) -> str:
    """The text for the Mac's say command; a volume goes in as its own speech command, ahead of the words."""
    return text if volume is None else f"[[volm {volume / 100:.2f}]] {text}"


def speak_command(text: str, volume: Optional[float], system: str, program: Optional[str] = None) -> list:
    """The command that speaks text on this kind of computer. Volume is percent of the computer's own volume."""
    if system == "Darwin":
        return ["say", _mac_speech(text, volume)]
    if system == "Windows":
        loudness = "" if volume is None else f"$voice.Volume = {round(volume)}; "
        script = (
            "Add-Type -AssemblyName System.Speech; "
            f"$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; {loudness}$voice.Speak($args[0])"
        )
        return ["powershell", "-NoProfile", "-Command", script, text]
    if volume is None:
        return [program, text]
    if program == "spd-say":
        return [program, "-i", str(round(volume * 2 - 100)), text]  # spd-say counts from -100 to 100
    return [program, "-a", str(round(volume)), text]  # espeak: 100 is its normal loudness


def speak(text: str, volume: Optional[float] = None) -> None:
    system = platform.system()
    if system in ("Darwin", "Windows"):
        _run_detached(speak_command(text, volume, system))
    else:
        for program in ("spd-say", "espeak-ng", "espeak"):
            if shutil.which(program):
                _run_detached(speak_command(text, volume, system, program))
                return
        sys.stdout.write("\a")


def chime(kind: str, volume: Optional[float] = None) -> None:
    system = platform.system()
    if system == "Darwin":
        loudness = [] if volume is None else ["-v", f"{volume / 100:.2f}"]
        _run_detached(["afplay"] + loudness + [f"/System/Library/Sounds/{_MAC_SOUNDS.get(kind, 'Glass')}.aiff"])
    elif system == "Windows":
        import winsound  # only exists on Windows

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION if kind == ONLY_YOU else winsound.MB_OK)
    else:
        sys.stdout.write("\a")
        sys.stdout.flush()


def notify(text: str) -> None:
    """A desktop notification. macOS only; elsewhere the terminal line is the visible record."""
    if platform.system() == "Darwin":
        safe = text.replace("\\", "").replace('"', "")
        _run_detached(["osascript", "-e", f'display notification "{safe}" with title "Civilization VI"'])


_SAFE_HOST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]*$")


def remote_command(text: str, volume: Optional[float] = None) -> str:
    """What runs on the other computer: speak, unless that player runs this program there themselves.

    The [r] keeps the check from matching its own command line.
    """
    safe = _mac_speech(re.sub(r"[^A-Za-z0-9 _.,:()-]", "", text), volume)
    return f"pgrep -f 'civ6_turn_announce[r]' >/dev/null || say '{safe}'"


def speak_remote(host: str, text: str, volume: Optional[float] = None) -> None:
    """Speak on another Mac over ssh, without waiting. Needs key-based Remote Login to that Mac."""
    if not _SAFE_HOST.match(host):
        return
    command = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
    ssh_folder = Path.home() / ".ssh"
    if ssh_folder.is_dir():
        # Keep one connection open per computer, so each alert does not pay for a new login.
        command += ["-o", "ControlMaster=auto", "-o", f"ControlPath={ssh_folder}/civ6-%C", "-o", "ControlPersist=15m"]
    _run_detached(command + [host, remote_command(text, volume)])


def deliver(
    event: Event,
    mode: str,
    notification: bool,
    remote_hosts: Optional[dict] = None,
    volume: Optional[float] = None,
    skip: Iterable[str] = (),
) -> None:
    if event.target is not None:
        host = (remote_hosts or {}).get(event.target)
        if host:
            print(f"{time.strftime('%H:%M:%S')}  to {event.target} on {host}: {event.text}", flush=True)
            if mode != "silent":
                speak_remote(host, event.speech, volume)
        return
    if event.kind in skip:
        # A kind of alert switched off on this computer: keep the line as a record, make no sound.
        print(f"{time.strftime('%H:%M:%S')}  {event.text}  (off)", flush=True)
        return
    print(f"{time.strftime('%H:%M:%S')}  {event.text}", flush=True)
    if mode == "announce":
        speak(event.speech, volume)
    elif mode == "sfx":
        chime(event.kind, volume)
    if notification:
        notify(event.text)


# --- the menu bar item (macOS) ------------------------------------------------------------------------


def wants_menu_bar(arguments) -> bool:
    """A menu bar item needs a Mac with somebody at its screen; over ssh there is no menu bar to put it in."""
    return platform.system() == "Darwin" and not arguments.no_menu_bar and "SSH_CONNECTION" not in os.environ


def python_cannot_draw_menu_bar(framework: Optional[str] = None, mac_version: Optional[str] = None) -> bool:
    """From macOS 26, a menu bar item made by a "framework" build of Python is never drawn.

    Such a build (Homebrew's, python.org's) starts itself a second time through a small stub, and macOS no
    longer draws items for a process started that way. Nothing fails and nothing is logged. A Python that is
    not a framework build (uv's, for one) draws it, and so does the app, whose menu bar item is native.
    """
    framework = getattr(sys, "_framework", "") if framework is None else framework
    version = platform.mac_ver()[0] if mac_version is None else mac_version
    major = version.split(".")[0]
    return bool(framework) and major.isdigit() and int(major) >= 26


def print_menu_state(arguments) -> int:
    """What the app's own menu bar program needs to draw its menu, as key=value lines."""
    print(f"volume={arguments.volume if arguments.volume is not None else 100:g}")
    for kind in KINDS:
        print(f"{kind_key(kind)}={'no' if kind in arguments.skip else 'yes'}")
    print(f"everyone={'yes' if arguments.everyone else 'no'}")
    print(f"mode={arguments.mode}")
    print(f"start-at-login={start_at_login_state()}")
    print(f"version={__version__}")
    return 0


class QuitRequested(KeyboardInterrupt):
    """The person chose Quit in the menu bar, or the app that started this program has gone."""


class MenuBar:
    """Keeps the menu bar item running and picks up what is chosen there.

    The item is a second process: it is drawn through the system's own libraries, and a fault in that
    code must not be able to stop the alerts. It writes each choice to a small file; this side reads it.
    """

    def __init__(self, arguments, command_line: list, spawn: bool = True):
        self.arguments = arguments
        self.spawn = spawn  # False when the app's own program shows the item; then this only reads its choices
        self.command = [sys.executable, "-m", "civ6_turn_announcer", *command_line, "--menu-bar-process"]
        self.path = menu_choices_path()
        self.process = None
        self.starts = 0
        self.last_start = 0.0
        self.seen = self._stamp()

    def _stamp(self) -> Optional[int]:
        try:
            return os.stat(self.path).st_mtime_ns
        except OSError:
            return None

    def poll(self) -> None:
        now = time.monotonic()
        if self.process is not None and self.process.poll() == QUIT_STATUS:
            raise QuitRequested()
        if self.spawn and (self.process is None or self.process.poll() is not None) and self.starts < 5:
            if self.starts == 0 or now - self.last_start > 60:
                self.starts += 1
                self.last_start = now
                try:
                    # The open pipe is how the item notices this program has gone: it then closes itself.
                    self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE)
                except OSError:
                    self.process = None
        stamp = self._stamp()
        if stamp != self.seen:
            self.seen = stamp
            if stamp is not None:
                apply_menu_choices(self.arguments, load_menu_choices(self.path))
                volume = "full" if self.arguments.volume is None else f"{self.arguments.volume:g}%"
                off = ", ".join(kind_key(kind) for kind in KINDS if kind in self.arguments.skip) or "none"
                print(f"{time.strftime('%H:%M:%S')}  menu bar: volume {volume}; alerts off: {off}", flush=True)

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()


# --- following the log --------------------------------------------------------------------------------


def read_lines(handle) -> Iterable[str]:
    """Complete lines available now; a half-written last line is left for the next call."""
    while True:
        position = handle.tell()
        line = handle.readline()
        if not line:
            return
        if not line.endswith(b"\n"):
            handle.seek(position)
            return
        yield line.decode("utf-8", errors="replace")


def new_tracker(folder: Path, arguments) -> Tracker:
    listed = read_humans(folder / PLAYER_LIST_LOG)
    tracker = Tracker(
        humans=listed,
        humans_from_list=bool(listed),
        spoken_names=dict(arguments.name),
        everyone=arguments.everyone,
        single_player=arguments.single_player,
        remote_players=set(dict(arguments.remote)),
    )
    if arguments.player is not None:
        tracker.local_player = arguments.player
    return tracker


def catch_up(handle, tracker: Tracker, fixed_player: Optional[int]) -> None:
    """Read what the game already wrote, silently, to learn names, the turn, and who is playing now."""
    for line in read_lines(handle):
        tracker.feed(line)
        if fixed_player is not None:
            tracker.local_player = fixed_player


def describe(tracker: Tracker) -> str:
    lines = [f"turn {tracker.turn if tracker.turn is not None else '?'}"]
    for player in sorted(tracker.humans):
        state = {1: "playing", 0: "finished"}.get(tracker.active.get(player), "unknown")
        you = "  (you)" if player == tracker.local_player else ""
        lines.append(f"player {player}  {tracker.label(player)}  {state}{you}")
    if not tracker.humans:
        lines.append("no human players found yet")
    return "\n".join(lines)


def watch(folder: Path, arguments, tick=None) -> None:
    path = folder / MESSAGE_LOG
    tracker = new_tracker(folder, arguments)
    handle = open(path, "rb")
    catch_up(handle, tracker, arguments.player)
    print(f"Watching {path}")
    print(describe(tracker))
    print("Stop with Ctrl+C.", flush=True)
    try:
        while True:
            if tick:
                tick()
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            if size < handle.tell():
                # The game started again and began a new log: forget everything and start over.
                handle.close()
                handle = open(path, "rb")
                tracker = new_tracker(folder, arguments)
                catch_up(handle, tracker, arguments.player)
            for line in read_lines(handle):
                if not tracker.humans or _END_OF_TURN in line:
                    # The player list is written once the game is set up, after this program may have started.
                    listed = read_humans(folder / PLAYER_LIST_LOG)
                    if listed:
                        tracker.humans = listed
                        tracker.humans_from_list = True
                    elif tracker.humans_from_list and _END_OF_TURN in line:
                        # The list went away (GameCore.log rewritten, e.g. a save loaded in the same game session):
                        # drop the old game's players and learn this game's from their turn commands again.
                        tracker.humans = set()
                        tracker.humans_from_list = False
                for event in tracker.feed(line):
                    deliver(event, arguments.mode, arguments.notify, dict(arguments.remote), arguments.volume, arguments.skip)
                if arguments.player is not None:
                    tracker.local_player = arguments.player
            time.sleep(0.25)
    except KeyboardInterrupt:
        print()
    finally:
        handle.close()


def replay(folder: Path, arguments) -> None:
    """Print every event the existing log would have produced, without sound. Useful for checking a setup."""
    tracker = new_tracker(folder, arguments)
    with open(folder / MESSAGE_LOG, "rb") as handle:
        for line in read_lines(handle):
            for event in tracker.feed(line):
                where = f"to {event.target}: " if event.target else ""
                print(f"{where}{event.text}    [spoken: {event.speech}]")
            if arguments.player is not None:
                tracker.local_player = arguments.player


def _name_pair(value: str) -> tuple:
    if "=" not in value:
        raise argparse.ArgumentTypeError("use PLAYER=SPOKEN, for example --name xX_Trajan_Xx=Dave")
    player, spoken = value.split("=", 1)
    return player.strip(), spoken.strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="civ6-turn-announcer",
        description="Spoken turn alerts for live multiplayer Civilization VI: a new turn, "
        "the last two players, and the last player everybody is waiting for.",
    )
    parser.add_argument(
        "--mode",
        choices=("announce", "sfx", "silent"),
        default=None,
        help="announce: speak each alert (default). sfx: play a chime. silent: only print.",
    )
    parser.add_argument(
        "--name",
        action="append",
        default=[],
        type=_name_pair,
        metavar="PLAYER=SPOKEN",
        help="say SPOKEN in place of the in-game player name PLAYER; repeat for each player",
    )
    parser.add_argument(
        "--remote",
        action="append",
        default=[],
        type=_name_pair,
        metavar="PLAYER=HOST",
        help="also speak PLAYER's alerts on the Mac HOST over ssh (user@host), unless PLAYER runs this program there; repeat for each player",
    )
    parser.add_argument(
        "--volume",
        type=_volume,
        default=None,
        metavar="PERCENT",
        help="how loud the voice and the chimes are, in percent of the computer's own volume, 1 to 100 (default: 100)",
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        choices=[kind_key(kind) for kind in KINDS],
        metavar="KIND",
        help="leave out one kind of alert: new-turn, two-left, one-left or only-you; repeat for more",
    )
    parser.add_argument(
        "--no-menu-bar",
        action="store_true",
        help="macOS: do not show the menu bar item that sets the volume and switches kinds of alert on and off",
    )
    parser.add_argument("--menu-bar-process", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--everyone",
        action="store_true",
        help="also report the last two and the last one after you have finished your own turn",
    )
    parser.add_argument(
        "--single-player",
        action="store_true",
        help="also announce turns in a game with only one human player (off by default, so it can run all the time)",
    )
    parser.add_argument(
        "--config",
        metavar="FILE",
        help="settings file with [names] and [options] sections (default: ~/.config/civ6-turn-announcer/config.ini)",
    )
    parser.add_argument("--notify", action="store_true", help="also show a desktop notification (macOS only)")
    parser.add_argument("--logs", metavar="FOLDER", help="the game's Logs folder, if it is not found automatically")
    parser.add_argument(
        "--player",
        type=int,
        metavar="NUMBER",
        help="your player number, if it is not worked out automatically (see --state)",
    )
    parser.add_argument("--state", action="store_true", help="print the players and who is still playing, then exit")
    parser.add_argument("--replay", action="store_true", help="print the alerts the current log would have produced, then exit")
    parser.add_argument("--test", action="store_true", help="make one test alert in the chosen mode, then exit")
    parser.add_argument(
        "--install-app",
        action="store_true",
        help=f'macOS: put the menu bar app "{APP_NAME}" in Applications, to open like any other app',
    )
    parser.add_argument("--uninstall-app", action="store_true", help="macOS: remove the app and its login item")
    parser.add_argument(
        "--start-at-login",
        choices=("on", "off"),
        help="macOS: open the app when you log in, or stop doing so (also a switch in the app's menu)",
    )
    parser.add_argument("--command", metavar="PATH", help="with --install-app: the command the app starts, if it is not on PATH")
    parser.add_argument("--install-login-item", action="store_true", help=argparse.SUPPRESS)  # before 0.6.0
    parser.add_argument("--uninstall-login-item", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--system", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--app", action="store_true", help=argparse.SUPPRESS)  # given by the app when it starts this
    parser.add_argument("--native-menu-bar", action="store_true", help=argparse.SUPPRESS)  # the app shows the item itself
    parser.add_argument("--menu-state", action="store_true", help=argparse.SUPPRESS)  # asked by the app's menu bar program
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Optional[list] = None) -> int:
    command_line = list(sys.argv[1:] if argv is None else argv)
    arguments = build_parser().parse_args(command_line)
    arguments.command_line = command_line
    if arguments.install_app or arguments.install_login_item:
        # --install-login-item is the name from before 0.6.0, when the app was only a login item.
        status = install_app(arguments.command)
        if arguments.install_login_item or arguments.start_at_login == "on":
            set_start_at_login(True)
            print('"Start at login" is on.')
        return status
    if arguments.uninstall_app or arguments.uninstall_login_item:
        return uninstall_app()
    if arguments.start_at_login:
        if platform.system() != "Darwin":
            raise SystemExit("--start-at-login is for macOS.")
        if arguments.start_at_login == "on" and find_app() is None:
            raise SystemExit("The app is not installed yet. Run: civ6-turn-announcer --install-app")
        on = set_start_at_login(arguments.start_at_login == "on")
        print(f'"Start at login" is {"on" if on else "off"}.')
        return 0
    lock = None
    if arguments.app and not arguments.menu_bar_process:
        try:
            lock = begin_app_run()
        except AlreadyRunning:
            return 0  # opened a second time: the first copy carries on
    apply_config(arguments)
    if arguments.menu_bar_process:
        from civ6_turn_announcer import _menubar

        return _menubar.run(arguments, menu_choices_path())
    if arguments.menu_state:
        return print_menu_state(arguments)
    if arguments.test:
        deliver(Event(NEW_TURN, "Test alert", "Test alert"), arguments.mode, arguments.notify, volume=arguments.volume)
        return 0
    if not (arguments.state or arguments.replay):
        menu_bar = None
        if arguments.native_menu_bar:
            menu_bar = MenuBar(arguments, arguments.command_line, spawn=False)
        elif wants_menu_bar(arguments):
            if python_cannot_draw_menu_bar():
                print("No menu bar item: this macOS does not draw one made by this build of Python.", flush=True)
                print("For the menu bar item, install the app: civ6-turn-announcer --install-app", flush=True)
            menu_bar = MenuBar(arguments, arguments.command_line, spawn=not python_cannot_draw_menu_bar())

        def tick() -> None:
            if arguments.app and os.getppid() == 1:
                raise QuitRequested()  # the app that started this has gone
            if menu_bar:
                menu_bar.poll()

        try:
            watch(wait_for_log_folder(arguments.logs, tick), arguments, tick)
        except KeyboardInterrupt:
            pass
        finally:
            if menu_bar:
                menu_bar.stop()
            if lock:
                lock.close()
        return 0
    folder = find_log_folder(arguments.logs)
    if arguments.state:
        tracker = new_tracker(folder, arguments)
        with open(folder / MESSAGE_LOG, "rb") as handle:
            catch_up(handle, tracker, arguments.player)
        print(describe(tracker))
        return 0
    replay(folder, arguments)
    return 0
