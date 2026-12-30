"""Tests of the turn logic, fed with log lines in the format the game writes.

The lines are synthetic (invented player names and ids) but copy the shape of a real four-human
simultaneous-turns game recorded on macOS on 2026-11-25.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from civ6_turn_announcer import (  # noqa: E402
    NEW_TURN,
    ONE_LEFT,
    ONLY_YOU,
    TWO_LEFT,
    Tracker,
    read_humans,
)

STAMP = "[2026-11-25 19:55:21]\t"


def name_line(player, name):
    return (
        f"{STAMP}Net RECV ({player}) :NetPlayerInfo : m_playerID({player}), fromCloud(0), TEAM=Int(-1), "
        f"PLAYER_ID=Int({player}), NETWORK_NAME=Char{{{name}@7656119000000000{player}}}, READY_STATUS=Bool(true)"
    )


def active(player, value):
    return f"{STAMP}Player {player} set TurnActive {value}, TurnActiveCount: 1"


def local_send(player):
    return f"{STAMP}GameCore SEND: PlayerTurnComplete: ePlayer={player}, eReason=0xb6fa1284"


END_OF_TURN = f"{STAMP}Turn Phase: End of Game Turn"


def game_turn(number):
    return f"{STAMP}Game Turn: {number}"


def start_turn(tracker, number, players=(0, 1, 2, 3), computer_players=(4, 5)):
    """The lines the game writes between two turns: end of turn, computer players, then every human at once."""
    events = []
    lines = [END_OF_TURN]
    for player in computer_players:
        lines += [active(player, 1), active(player, 0)]
    lines.append(game_turn(number))
    lines += [active(player, 1) for player in players]
    for line in lines:
        events += tracker.feed(line)
    return events


_HOME = None


def setUpModule():
    """Give the tests a home folder of their own, so a menu bar choice on this computer cannot change a result."""
    global _HOME
    import os
    import tempfile

    _HOME = (tempfile.TemporaryDirectory(), os.environ.get("HOME"))
    os.environ["HOME"] = _HOME[0].name


def tearDownModule():
    import os

    folder, before = _HOME
    if before is None:
        os.environ.pop("HOME", None)
    else:
        os.environ["HOME"] = before
    folder.cleanup()


def four_player_tracker(**options):
    tracker = Tracker(humans={0, 1, 2, 3}, **options)
    for player, name in enumerate(["Alba", "Bruno", "Chidi", "Dana"]):
        tracker.feed(name_line(player, name))
    tracker.feed(local_send(3))  # this computer plays Dana
    return tracker


def kinds(events):
    return [event.kind for event in events]


def texts(events):
    return [event.text for event in events]


class NewTurn(unittest.TestCase):
    def test_new_turn_is_announced_once_with_its_number(self):
        tracker = four_player_tracker()
        events = start_turn(tracker, 12)
        self.assertEqual(texts(events), ["Turn 12"])
        self.assertEqual(kinds(events), [NEW_TURN])

    def test_computer_players_are_ignored(self):
        tracker = four_player_tracker()
        start_turn(tracker, 12)
        self.assertEqual(tracker.feed(active(4, 1)), [])
        self.assertEqual(tracker.feed(active(4, 0)), [])
        self.assertEqual(tracker.still_playing(), [0, 1, 2, 3])


class LastPlayers(unittest.TestCase):
    def test_first_finisher_is_silent(self):
        tracker = four_player_tracker()
        start_turn(tracker, 12)
        self.assertEqual(tracker.feed(active(1, 0)), [])

    def test_you_and_one_other_then_only_you(self):
        tracker = four_player_tracker(spoken_names={"Alba": "Al"})
        start_turn(tracker, 12)
        tracker.feed(active(1, 0))
        events = tracker.feed(active(2, 0))
        self.assertEqual(texts(events), ["Alba and you are left"])
        self.assertEqual(events[0].speech, "Al and you are left")
        self.assertEqual(kinds(events), [TWO_LEFT])
        events = tracker.feed(active(0, 0))
        self.assertEqual(texts(events), ["Only you are left"])
        self.assertEqual(kinds(events), [ONLY_YOU])

    def test_nothing_after_you_have_finished(self):
        tracker = four_player_tracker()
        start_turn(tracker, 12)
        events = []
        for player in (3, 1, 2, 0):
            events += tracker.feed(active(player, 0))
        self.assertEqual(events, [])

    def test_everyone_option_reports_after_you_have_finished(self):
        tracker = four_player_tracker(everyone=True)
        start_turn(tracker, 12)
        tracker.feed(active(3, 0))
        events = tracker.feed(active(1, 0))
        self.assertEqual(texts(events), ["Alba and Chidi are left"])
        events = tracker.feed(active(0, 0))
        self.assertEqual(texts(events), ["Chidi is left"])
        self.assertEqual(kinds(events), [ONE_LEFT])

    def test_taking_a_turn_back_does_not_repeat_the_same_report(self):
        tracker = four_player_tracker()
        start_turn(tracker, 12)
        tracker.feed(active(1, 0))
        self.assertEqual(texts(tracker.feed(active(2, 0))), ["Alba and you are left"])
        self.assertEqual(tracker.feed(active(2, 1)), [])  # Chidi takes the turn back: three playing, silent
        self.assertEqual(tracker.feed(active(2, 0)), [])  # and finishes again: same two as before, silent

    def test_a_different_pair_after_a_turn_is_taken_back_is_reported(self):
        tracker = four_player_tracker()
        start_turn(tracker, 12)
        tracker.feed(active(1, 0))
        tracker.feed(active(2, 0))
        tracker.feed(active(2, 1))
        self.assertEqual(texts(tracker.feed(active(0, 0))), ["Chidi and you are left"])

    def test_next_turn_starts_clean(self):
        tracker = four_player_tracker()
        start_turn(tracker, 12)
        for player in (1, 2, 0, 3):
            tracker.feed(active(player, 0))
        self.assertEqual(texts(start_turn(tracker, 13)), ["Turn 13"])
        tracker.feed(active(1, 0))
        self.assertEqual(texts(tracker.feed(active(2, 0))), ["Alba and you are left"])

    def test_two_player_game_reports_only_you(self):
        tracker = Tracker(humans={0, 1})
        tracker.feed(name_line(0, "Alba"))
        tracker.feed(name_line(1, "Bruno"))
        tracker.feed(local_send(1))
        self.assertEqual(texts(start_turn(tracker, 5, players=(0, 1))), ["Turn 5"])
        self.assertEqual(texts(tracker.feed(active(0, 0))), ["Only you are left"])

    def test_single_player_game_is_silent_by_default(self):
        tracker = Tracker(humans={0})
        tracker.feed(local_send(0))
        self.assertEqual(start_turn(tracker, 5, players=(0,)), [])
        self.assertEqual(tracker.feed(active(0, 0)), [])

    def test_single_player_option_announces_turns(self):
        tracker = Tracker(humans={0}, single_player=True)
        tracker.feed(local_send(0))
        self.assertEqual(texts(start_turn(tracker, 5, players=(0,))), ["Turn 5"])
        self.assertEqual(tracker.feed(active(0, 0)), [])

    def test_unnamed_player_falls_back_to_a_number(self):
        tracker = Tracker(humans={0, 1, 2}, local_player=2)
        start_turn(tracker, 3, players=(0, 1, 2))
        self.assertEqual(texts(tracker.feed(active(0, 0))), ["Player 1 and you are left"])


class AllPlayers(unittest.TestCase):
    """One computer speaking for the whole room: everybody is named, nobody is "you"."""

    def test_the_last_two_and_the_last_one_are_named(self):
        tracker = four_player_tracker(all_players=True, spoken_names={"Dana": "Dee"})
        self.assertEqual(texts(start_turn(tracker, 12)), ["Turn 12"])
        self.assertEqual(tracker.feed(active(1, 0)), [])  # three still playing
        events = tracker.feed(active(0, 0))  # Chidi and Dana (this computer's player) are left
        self.assertEqual((kinds(events), texts(events)), ([TWO_LEFT], ["Chidi and Dana are left"]))
        self.assertEqual(events[0].speech, "Chidi and Dee are left")
        events = tracker.feed(active(2, 0))
        self.assertEqual((kinds(events), texts(events)), ([ONE_LEFT], ["Dana is left"]))
        self.assertEqual(events[0].speech, "Dee is left")

    def test_it_speaks_after_this_computers_player_has_finished(self):
        tracker = four_player_tracker(all_players=True)
        start_turn(tracker, 12)
        tracker.feed(active(3, 0))  # Dana, this computer's player, finishes first
        self.assertEqual(texts(tracker.feed(active(0, 0))), ["Bruno and Chidi are left"])
        self.assertEqual(texts(tracker.feed(active(1, 0))), ["Chidi is left"])

    def test_the_old_remote_option_is_refused_with_what_to_do(self):
        from civ6_turn_announcer import main

        with self.assertRaises(SystemExit) as stopped:
            main(["--remote", "Alba=alba@albas-mac.local"])
        self.assertIn("--all-players", str(stopped.exception))


class Settings(unittest.TestCase):
    def test_names_keep_their_case_and_options_are_read(self):
        import tempfile

        from civ6_turn_announcer import load_config

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.ini"
            path.write_text("[names]\nxX_Trajan_Xx = Dave\n\n[options]\nmode = sfx\n\n[remote]\nAlba = alba@albas-mac.local\n", encoding="utf-8")
            names, options, remote = load_config(path)
        self.assertEqual(remote, {"Alba": "alba@albas-mac.local"})
        self.assertEqual(names, {"xX_Trajan_Xx": "Dave"})
        self.assertEqual(options, {"mode": "sfx"})

    def test_missing_file_is_empty(self):
        from civ6_turn_announcer import load_config

        self.assertEqual(load_config(Path("/nonexistent/config.ini")), ({}, {}, {}))

    def test_command_line_wins_over_the_file(self):
        import tempfile

        from civ6_turn_announcer import apply_config, build_parser

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.ini"
            path.write_text("[names]\nAlba = Al\n\n[options]\nmode = sfx\neveryone = yes\n", encoding="utf-8")
            arguments = build_parser().parse_args(["--config", str(path), "--mode", "silent", "--name", "Alba=Allie"])
            apply_config(arguments)
        self.assertEqual(arguments.mode, "silent")
        self.assertEqual(dict(arguments.name), {"Alba": "Allie"})
        self.assertTrue(arguments.everyone)

    def test_volume_comes_from_the_file_and_the_command_line_wins(self):
        import tempfile

        from civ6_turn_announcer import apply_config, build_parser

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.ini"
            path.write_text("[options]\nvolume = 10\n", encoding="utf-8")
            from_file = build_parser().parse_args(["--config", str(path)])
            apply_config(from_file)
            from_line = build_parser().parse_args(["--config", str(path), "--volume", "40%"])
            apply_config(from_line)
            path.write_text("[options]\nvolume = loud\n", encoding="utf-8")
            mistyped = build_parser().parse_args(["--config", str(path)])
            apply_config(mistyped)
        self.assertEqual(from_file.volume, 10)
        self.assertEqual(from_line.volume, 40)
        self.assertIsNone(mistyped.volume)

    def test_volume_outside_1_to_100_is_refused(self):
        from civ6_turn_announcer import build_parser

        for value in ("0", "150", "-5", "quiet"):
            with self.assertRaises(SystemExit):
                build_parser().parse_args(["--volume", value])


class Volume(unittest.TestCase):
    def test_no_volume_leaves_each_command_as_it_was(self):
        from civ6_turn_announcer import speak_command

        self.assertEqual(speak_command("Turn 5", None, "Darwin"), ["say", "Turn 5"])
        self.assertEqual(speak_command("Turn 5", None, "Linux", "espeak"), ["espeak", "Turn 5"])

    def test_volume_is_passed_to_each_kind_of_voice(self):
        from civ6_turn_announcer import speak_command

        self.assertEqual(speak_command("Turn 5", 10, "Darwin"), ["say", "[[volm 0.10]] Turn 5"])
        self.assertEqual(speak_command("Turn 5", 10, "Linux", "spd-say"), ["spd-say", "-i", "-80", "Turn 5"])
        self.assertEqual(speak_command("Turn 5", 10, "Linux", "espeak-ng"), ["espeak-ng", "-a", "10", "Turn 5"])
        self.assertIn("$voice.Volume = 10; ", speak_command("Turn 5", 10, "Windows")[3])


class KindsOfAlert(unittest.TestCase):
    def test_a_kind_switched_off_makes_no_sound(self):
        import contextlib
        import io
        from unittest import mock

        import civ6_turn_announcer as program

        event = program.Event(program.TWO_LEFT, "Alba and you are left", "Alba and you are left")
        with mock.patch.object(program, "speak") as speak, contextlib.redirect_stdout(io.StringIO()) as printed:
            program.deliver(event, "announce", False, skip={program.TWO_LEFT})
            self.assertFalse(speak.called)
            self.assertIn("(off)", printed.getvalue())
            program.deliver(event, "announce", False, volume=10, skip={program.NEW_TURN})
            speak.assert_called_once_with("Alba and you are left", 10)

    def test_kinds_are_switched_off_on_the_command_line_and_in_the_file(self):
        import tempfile

        from civ6_turn_announcer import NEW_TURN, ONLY_YOU, apply_config, build_parser

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.ini"
            path.write_text("[options]\nonly-you = no\ntwo-left = yes\nmenu-bar = no\n", encoding="utf-8")
            arguments = build_parser().parse_args(["--config", str(path), "--skip", "new-turn"])
            apply_config(arguments)
        self.assertEqual(arguments.skip, {NEW_TURN, ONLY_YOU})
        self.assertTrue(arguments.no_menu_bar)


class MenuBarChoices(unittest.TestCase):
    def test_choices_are_saved_and_read_back(self):
        import tempfile

        from civ6_turn_announcer import NEW_TURN, ONE_LEFT, ONLY_YOU, TWO_LEFT, load_menu_choices
        from civ6_turn_announcer._menubar import Choices

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sub" / "menu.ini"
            choices = Choices(path, 10, set(), everyone=False)
            self.assertEqual(choices.kinds, [NEW_TURN, TWO_LEFT, ONLY_YOU])
            self.assertEqual(choices.volume_title(), "Volume: 10%")
            self.assertFalse(choices.toggle(TWO_LEFT))
            choices.set_volume(34.6)
            volume, kinds, all_players = load_menu_choices(path)
            self.assertEqual((volume, all_players), (35, False))
            self.assertEqual(kinds, {NEW_TURN: True, TWO_LEFT: False, ONE_LEFT: True, ONLY_YOU: True})
            self.assertTrue(choices.toggle(TWO_LEFT))
            choices.set_volume(0)
            self.assertTrue(choices.toggle_all_players())
            self.assertEqual(load_menu_choices(path), (1, {kind: True for kind in kinds}, True))
            self.assertEqual(Choices(path, 10, set(), everyone=False, all_players=True).kinds, [NEW_TURN, TWO_LEFT, ONE_LEFT])
        self.assertEqual(load_menu_choices(path), (None, {}, None))

    def test_menu_choices_win_over_the_file_but_not_the_command_line_at_the_start(self):
        import tempfile

        from civ6_turn_announcer import (
            NEW_TURN,
            TWO_LEFT,
            apply_config,
            apply_menu_choices,
            build_parser,
            menu_choices_path,
            save_menu_choices,
        )

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.ini"
            path.write_text("[options]\nvolume = 10\ntwo-left = no\n", encoding="utf-8")
            save_menu_choices(menu_choices_path(), 60, {NEW_TURN})
            try:
                from_file = build_parser().parse_args(["--config", str(path)])
                apply_config(from_file)
                from_line = build_parser().parse_args(["--config", str(path), "--volume", "40", "--skip", "two-left"])
                apply_config(from_line)
            finally:
                menu_choices_path().unlink()
        self.assertEqual((from_file.volume, from_file.skip), (60, {NEW_TURN}))
        self.assertEqual((from_line.volume, from_line.skip), (40, {NEW_TURN, TWO_LEFT}))
        apply_menu_choices(from_line, (25, {NEW_TURN: True, TWO_LEFT: True}, True))  # chosen while it runs
        self.assertEqual((from_line.volume, from_line.skip, from_line.all_players), (25, set(), True))

    def test_menu_bar_is_not_wanted_over_ssh_or_when_switched_off(self):
        from unittest import mock

        import civ6_turn_announcer as program

        arguments = program.build_parser().parse_args([])
        with mock.patch.object(program.platform, "system", return_value="Darwin"):
            with mock.patch.dict(program.os.environ, {}, clear=True):
                self.assertTrue(program.wants_menu_bar(arguments))
            with mock.patch.dict(program.os.environ, {"SSH_CONNECTION": "x"}):
                self.assertFalse(program.wants_menu_bar(arguments))
        arguments = program.build_parser().parse_args(["--no-menu-bar"])
        with mock.patch.object(program.platform, "system", return_value="Darwin"):
            with mock.patch.dict(program.os.environ, {}, clear=True):
                self.assertFalse(program.wants_menu_bar(arguments))


class MacApp(unittest.TestCase):
    def test_files_name_the_app_and_start_the_command(self):
        import plistlib

        from civ6_turn_announcer import APP_NAME, BUNDLE_ID, __version__, app_files, login_agent

        app = Path("/Applications") / f"{APP_NAME}.app"
        files = app_files("/opt/tools/it's here/civ6-turn-announcer", app)
        info = plistlib.loads(files[app / "Contents" / "Info.plist"])
        self.assertEqual(info["CFBundleIdentifier"], BUNDLE_ID)
        self.assertEqual(info["CFBundleName"], APP_NAME)
        self.assertEqual(info["CFBundleShortVersionString"], __version__)
        self.assertTrue(info["LSUIElement"])
        self.assertNotIn("LSBackgroundOnly", info)
        launch = files[app / "Contents" / "Resources" / "launch.sh"].decode("utf-8")
        self.assertTrue(launch.startswith("#!/bin/sh\n"))
        self.assertIn("exec '/opt/tools/it'\\''s here/civ6-turn-announcer' --app --native-menu-bar >>", launch)
        self.assertEqual(info["Civ6TurnAnnouncerCommand"], "/opt/tools/it's here/civ6-turn-announcer")
        without = app_files("/x/civ6-turn-announcer", app, native=False)
        self.assertIn("' --app >>", without[app / "Contents" / "Resources" / "launch.sh"].decode("utf-8"))
        agent = plistlib.loads(login_agent(app))
        self.assertEqual(agent["ProgramArguments"], ["/usr/bin/open", "-g", str(app)])
        self.assertEqual(agent["AssociatedBundleIdentifiers"], [BUNDLE_ID])
        self.assertTrue(agent["RunAtLoad"])
        self.assertNotIn("KeepAlive", agent)  # Quit means quit

    def test_start_at_login_is_one_file_for_this_user(self):
        from unittest import mock

        import civ6_turn_announcer as program

        app = Path.home() / "Applications" / f"{program.APP_NAME}.app"
        (app / "Contents").mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_bytes(b"")
        try:
            with mock.patch.object(program, "_launchctl", return_value=0) as launchctl, mock.patch.object(
                program, "app_places", return_value=[app]
            ), mock.patch.object(program, "_SYSTEM_AGENT", Path("/nonexistent/agent.plist")):
                self.assertEqual(program.start_at_login_state(), "off")
                self.assertTrue(program.set_start_at_login(True))
                self.assertEqual(program.start_at_login_state(), "on")
                self.assertFalse(launchctl.called)  # switching it on starts nothing now; the app is already open
                self.assertFalse(program.set_start_at_login(False))
                self.assertEqual(program.start_at_login_state(), "off")
                self.assertFalse(program.user_agent_path().exists())
        finally:
            import shutil

            shutil.rmtree(app)

    def test_a_second_copy_of_the_app_steps_aside_and_the_first_run_switches_login_on(self):
        from unittest import mock

        import civ6_turn_announcer as program

        with mock.patch.object(program, "find_app", return_value=None), mock.patch.object(
            program, "set_start_at_login"
        ) as switch, mock.patch.object(program, "start_at_login_state", return_value="off"):
            first = program.begin_app_run()
            try:
                switch.assert_called_once_with(True)
                with self.assertRaises(program.AlreadyRunning):
                    program.begin_app_run()
            finally:
                first.close()
            again = program.begin_app_run()
            again.close()
            switch.assert_called_once_with(True)  # only the first time: a later "off" is the user's choice

    def test_framework_python_cannot_draw_the_item_from_macos_26(self):
        from civ6_turn_announcer import python_cannot_draw_menu_bar

        self.assertTrue(python_cannot_draw_menu_bar("Python", "27.2"))
        self.assertTrue(python_cannot_draw_menu_bar("Python", "26.0"))
        self.assertFalse(python_cannot_draw_menu_bar("Python", "15.7.3"))
        self.assertFalse(python_cannot_draw_menu_bar("", "27.2"))  # not a framework build, uv's for one
        self.assertFalse(python_cannot_draw_menu_bar("Python", ""))

    def test_the_apps_menu_bar_program_is_told_the_settings(self):
        import contextlib
        import io
        from unittest import mock

        import civ6_turn_announcer as program

        arguments = program.build_parser().parse_args(["--volume", "35", "--skip", "two-left", "--config", "/nonexistent"])
        program.apply_config(arguments)
        with mock.patch.object(program, "start_at_login_state", return_value="on"), contextlib.redirect_stdout(
            io.StringIO()
        ) as printed:
            program.print_menu_state(arguments)
        lines = dict(line.split("=", 1) for line in printed.getvalue().splitlines())
        self.assertEqual((lines["volume"], lines["two-left"], lines["new-turn"]), ("35", "no", "yes"))
        self.assertEqual((lines["everyone"], lines["start-at-login"], lines["version"]), ("no", "on", program.__version__))

    def test_with_the_apps_own_item_no_python_item_is_started(self):
        from unittest import mock

        import civ6_turn_announcer as program

        arguments = program.build_parser().parse_args([])
        menu_bar = program.MenuBar(arguments, [], spawn=False)
        with mock.patch.object(program.subprocess, "Popen") as popen:
            menu_bar.poll()
        self.assertFalse(popen.called)

    def test_quit_in_the_menu_stops_the_program(self):
        from unittest import mock

        import civ6_turn_announcer as program

        arguments = program.build_parser().parse_args([])
        menu_bar = program.MenuBar(arguments, [])
        menu_bar.process = mock.Mock()
        menu_bar.process.poll.return_value = program.QUIT_STATUS
        with self.assertRaises(program.QuitRequested):
            menu_bar.poll()


class PlayerList(unittest.TestCase):
    def test_last_status_of_each_slot_wins(self):
        import tempfile

        text = (
            "[1.0] Player 0: Civilization - (null) (0)  Leader - (null) (-1), - Level - X, SlotStatus - Human\n"
            "[1.0] Player 1: Civilization - (null) (0)  Leader - (null) (-1), - Level - X, SlotStatus - Human\n"
            "[1.0] Player 2: Civilization - (null) (0)  Leader - (null) (-1), - Level - X, SlotStatus - AI\n"
            "[2.0] Player 1: Civilization - (null) (0)  Leader - (null) (-1), - Level - X, SlotStatus - AI\n"
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "GameCore.log"
            path.write_text(text, encoding="utf-8")
            self.assertEqual(read_humans(path), {0})

    def test_missing_file_gives_no_humans(self):
        self.assertEqual(read_humans(Path("/nonexistent/GameCore.log")), set())


def turn_complete(player, sender=None):
    """A person ending their turn: SEND from this computer, RECV (sender) from another."""
    route = "SEND" if sender is None else f"RECV ({sender})"
    return f"{STAMP}GameCore {route}: PlayerTurnComplete: ePlayer={player}, eReason=0xb6fa1284"


def snapshot(player):
    return f"{STAMP}GameCore RECV (0): PlayerSnapshotStatus: ePlayer={player}, snapShotProcessed=1, snapShotType=2"


def config_line(entries):
    """A NetGameConfig line; entries: (player, network name or None for a computer player)."""
    parts = []
    for player, name in entries:
        net = f", NETWORK_NAME=Char{{{name}@7656119000000000{player}}}" if name else ""
        parts.append(f"PLAYER_{player}=TypedVariantMap(PLAYER_ID=Int({player}){net}, SLOT_STATUS=Int({3 if name else 1}))")
    return f"{STAMP}Net RECV (0) :NetGameConfig : fromCloud(0), " + ", ".join(parts)


class ResumedSave(unittest.TestCase):
    """A game loaded from a save writes no player list to GameCore.log (seen 2026-12-27, turn 87)."""

    def resumed_tracker(self):
        tracker = Tracker()  # no player list
        tracker.feed(config_line([(0, "Alba"), (1, "Bruno"), (4, None), (5, "Left_Early")]))
        for player in (0, 1, 2, 3):
            tracker.feed(snapshot(player))
        tracker.feed(local_send(3))
        return tracker

    def test_players_the_host_lists_count_as_humans(self):
        tracker = self.resumed_tracker()
        self.assertEqual(tracker.humans, {0, 1, 2, 3})
        self.assertEqual(texts(start_turn(tracker, 88)), ["Turn 88"])

    def test_a_named_player_who_left_is_not_a_human(self):
        # Player 5 has a network name in the setup but the slot is now a computer player's.
        tracker = self.resumed_tracker()
        self.assertNotIn(5, tracker.humans)
        self.assertEqual(tracker.label(5), "Left_Early")

    def test_names_come_from_the_game_setup(self):
        tracker = self.resumed_tracker()
        self.assertEqual(tracker.label(1), "Bruno")
        self.assertEqual(tracker.label(2), "Player 2")

    def test_completing_a_turn_makes_a_player_a_human(self):
        tracker = Tracker()
        tracker.feed(turn_complete(1, sender=1))
        tracker.feed(turn_complete(3))
        self.assertEqual(tracker.humans, {1, 3})

    def test_last_two_reported_in_a_resumed_game(self):
        tracker = self.resumed_tracker()
        start_turn(tracker, 88)
        events = []
        for player in (0, 2):
            events += tracker.feed(active(player, 0))
        self.assertEqual(kinds(events), [TWO_LEFT])
        self.assertEqual(texts(events), ["Bruno and you are left"])

    def test_the_host_listing_every_player_is_not_you(self):
        # On the host of a loaded game the snapshot lines are SENDs, one per player.
        tracker = Tracker()
        for player in (0, 1, 2, 3):
            tracker.feed(f"{STAMP}GameCore SEND: PlayerSnapshotStatus: ePlayer={player}, snapShotProcessed=1, snapShotType=2")
        self.assertIsNone(tracker.local_player)
        tracker.feed(turn_complete(0))
        self.assertEqual(tracker.local_player, 0)

    def test_a_name_cut_off_at_the_end_of_the_line_is_skipped(self):
        tracker = Tracker()
        tracker.feed(f"{STAMP}Net RECV (0) :NetGameConfig : fromCloud(0), PLAYER_1=TypedVariantMap(PLAYER_ID=Int(1), NETWORK_NAME=Char{{Bru")
        self.assertEqual(tracker.label(1), "Player 1")

    def test_a_player_list_wins(self):
        tracker = Tracker(humans={0, 1}, humans_from_list=True)
        tracker.feed(snapshot(2))
        tracker.feed(turn_complete(3))
        self.assertEqual(tracker.humans, {0, 1})


class LogRemovedWhileWatching(unittest.TestCase):
    """The game removes its logs when it starts, and writes the message log again when a game begins."""

    def test_watch_waits_for_a_removed_log_and_starts_over_when_it_returns(self):
        import os
        import tempfile
        from unittest import mock

        import civ6_turn_announcer as program

        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            log = folder / program.MESSAGE_LOG
            log.write_text(active(0, 1) + "\n" + active(1, 1) + "\n")
            arguments = program.build_parser().parse_args(["--config", "/nonexistent", "--mode", "silent"])
            passes = []

            def tick():
                passes.append(1)
                if len(passes) == 2:
                    os.remove(log)  # the game starts
                elif len(passes) == 5:
                    log.write_text(active(0, 1) + "\n")  # a game begins: a new, shorter log
                elif len(passes) == 8:
                    raise KeyboardInterrupt

            with mock.patch.object(program, "new_tracker", wraps=program.new_tracker) as made, \
                    mock.patch.object(program.time, "sleep"), mock.patch("builtins.print"):
                program.watch(folder, arguments, tick)  # 0.6.0 to 0.8.0: FileNotFoundError on the pass after removal
            self.assertEqual(made.call_count, 2)  # once at the start, once for the new log

    def test_watch_starts_over_when_the_new_log_is_already_longer_than_the_old_one(self):
        import os
        import tempfile
        from unittest import mock

        import civ6_turn_announcer as program

        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            log = folder / program.MESSAGE_LOG
            log.write_text(active(0, 1) + "\n")
            arguments = program.build_parser().parse_args(["--config", "/nonexistent", "--mode", "silent"])
            passes = []

            def tick():
                passes.append(1)
                if len(passes) == 2:
                    os.remove(log)
                elif len(passes) == 4:
                    log.write_text((active(0, 1) + "\n") * 5)
                elif len(passes) == 7:
                    raise KeyboardInterrupt

            with mock.patch.object(program, "new_tracker", wraps=program.new_tracker) as made, \
                    mock.patch.object(program.time, "sleep"), mock.patch("builtins.print"):
                program.watch(folder, arguments, tick)
            self.assertEqual(made.call_count, 2)


if __name__ == "__main__":
    unittest.main()
