"""The macOS menu bar item: a volume slider, an on/off switch for each kind of alert, Start at login, and Quit.

It runs as its own process, started by the program that follows the game (see ``MenuBar`` in the package).
Each choice is written to a small file that the other process reads, so the two share nothing else.

The item is drawn with AppKit, reached through ``ctypes`` and the Objective-C runtime, because this program
uses the Python standard library only. ``Choices`` below is plain Python and is what the tests exercise;
the AppKit half can only be checked by eye on a Mac.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
import threading
from ctypes import CFUNCTYPE, Structure, c_bool, c_char_p, c_double, c_long, c_size_t, c_void_p
from pathlib import Path
from typing import Optional

from civ6_turn_announcer import (
    APP_NAME,
    KINDS,
    NEW_TURN,
    ONE_LEFT,
    ONLY_YOU,
    QUIT_STATUS,
    TWO_LEFT,
    __version__,
    chime,
    find_app,
    save_menu_choices,
    set_start_at_login,
    speak,
    start_at_login_state,
)

KIND_TITLES = {
    NEW_TURN: "New turn",
    TWO_LEFT: "Two players left",
    ONE_LEFT: "One player left",
    ONLY_YOU: "Only you are left",
}


class Choices:
    """What the menu shows and changes. Every change is saved at once."""

    def __init__(self, path: Path, volume: Optional[float], skip, everyone: bool, all_players: bool = False):
        self.path = path
        self.volume = 100.0 if volume is None else float(volume)
        self.skip = set(skip)
        self.all_players = all_players
        # Only the kinds that can be said are shown: speaking for all players never says "Only you are left",
        # and "One player left" is only said then or with --everyone.
        if all_players:
            self.kinds = [kind for kind in KINDS if kind != ONLY_YOU]
        else:
            self.kinds = [kind for kind in KINDS if everyone or kind != ONE_LEFT]

    def volume_title(self) -> str:
        return f"Volume: {round(self.volume)}%"

    def set_volume(self, percent: float) -> None:
        self.volume = float(min(100, max(1, round(percent))))
        self.save()

    def is_on(self, kind: str) -> bool:
        return kind not in self.skip

    def toggle(self, kind: str) -> bool:
        """Switch one kind of alert; returns whether it is on now."""
        if kind in self.skip:
            self.skip.discard(kind)
        else:
            self.skip.add(kind)
        self.save()
        return self.is_on(kind)

    def toggle_all_players(self) -> bool:
        self.all_players = not self.all_players
        self.save()
        return self.all_players

    def save(self) -> None:
        save_menu_choices(self.path, self.volume, self.skip, self.all_players)


class _Size(Structure):
    _fields_ = [("width", c_double), ("height", c_double)]


class _Rect(Structure):
    _fields_ = [("x", c_double), ("y", c_double), ("width", c_double), ("height", c_double)]


class _ObjC:
    """Just enough of the Objective-C runtime: look up a class, send a message, make one small class."""

    def __init__(self):
        self.lib = ctypes.CDLL(ctypes.util.find_library("objc"))
        ctypes.CDLL(ctypes.util.find_library("AppKit"))
        self.lib.objc_getClass.restype = c_void_p
        self.lib.objc_getClass.argtypes = [c_char_p]
        self.lib.sel_registerName.restype = c_void_p
        self.lib.sel_registerName.argtypes = [c_char_p]
        self.lib.objc_allocateClassPair.restype = c_void_p
        self.lib.objc_allocateClassPair.argtypes = [c_void_p, c_char_p, c_size_t]
        self.lib.class_addMethod.restype = c_bool
        self.lib.class_addMethod.argtypes = [c_void_p, c_void_p, c_void_p, c_char_p]
        self.lib.objc_registerClassPair.restype = None
        self.lib.objc_registerClassPair.argtypes = [c_void_p]
        self._senders = {}

    def cls(self, name: str):
        return self.lib.objc_getClass(name.encode())

    def sel(self, name: str):
        return self.lib.sel_registerName(name.encode())

    def send(self, receiver, selector: str, *arguments, types=(), returns=c_void_p):
        """Send a message. ``types`` are the C types of the arguments; every call must name them exactly."""
        key = (returns, tuple(types))
        sender = self._senders.get(key)
        if sender is None:
            sender = CFUNCTYPE(returns, c_void_p, c_void_p, *types)(("objc_msgSend", self.lib))
            self._senders[key] = sender
        return sender(receiver, self.sel(selector), *arguments)

    def string(self, text: str):
        return self.send(self.cls("NSString"), "stringWithUTF8String:", text.encode("utf-8"), types=[c_char_p])

    def new(self, class_name: str):
        return self.send(self.send(self.cls(class_name), "alloc"), "init")


_ACTION = CFUNCTYPE(None, c_void_p, c_void_p, c_void_p)  # an action method: (self, _cmd, sender)
_SLIDER_TAG = 1
_KIND_TAG = 100  # a kind's menu item carries 100 + its place in KINDS


def _close_with_parent() -> None:
    """The starting program holds the other end of our input. When it goes, so does the menu bar item."""

    def wait() -> None:
        try:
            sys.stdin.buffer.read()
        except (OSError, ValueError):
            pass
        os._exit(0)

    threading.Thread(target=wait, daemon=True).start()


def build(arguments, path: Path) -> dict:
    """Make the menu bar item and its menu. Returns the pieces, so a check can press them without a person."""
    choices = Choices(path, arguments.volume, arguments.skip, arguments.everyone, arguments.all_players)
    objc = _ObjC()
    send, string = objc.send, objc.string
    objc.new("NSAutoreleasePool")
    # Python's own app bundle would show a Dock icon for a moment; mark this process as a menu bar one first.
    information = send(send(objc.cls("NSBundle"), "mainBundle"), "infoDictionary")
    if information and send(
        information, "respondsToSelector:", objc.sel("setObject:forKey:"), types=[c_void_p], returns=c_bool
    ):
        send(information, "setObject:forKey:", string("1"), string("LSUIElement"), types=[c_void_p, c_void_p])
    application = send(objc.cls("NSApplication"), "sharedApplication")
    send(application, "setActivationPolicy:", 1, types=[c_long], returns=c_bool)  # 1: no Dock icon, no main menu

    volume_item = None

    def on_volume(_self, _command, sender) -> None:
        try:
            choices.set_volume(send(sender, "doubleValue", returns=c_double))
            send(volume_item, "setTitle:", string(choices.volume_title()), types=[c_void_p])
        except Exception as error:  # an exception must not travel back into AppKit
            print(f"menu bar: {error}", flush=True)

    def on_kind(_self, _command, sender) -> None:
        try:
            kind = KINDS[send(sender, "tag", returns=c_long) - _KIND_TAG]
            send(sender, "setState:", 1 if choices.toggle(kind) else 0, types=[c_long])
        except Exception as error:
            print(f"menu bar: {error}", flush=True)

    def on_test(_self, _command, _sender) -> None:
        try:
            if arguments.mode == "sfx":
                chime(NEW_TURN, choices.volume)
            else:
                speak("Test alert", choices.volume)
        except Exception as error:
            print(f"menu bar: {error}", flush=True)

    def on_all_players(_self, _command, sender) -> None:
        try:
            send(sender, "setState:", 1 if choices.toggle_all_players() else 0, types=[c_long])
        except Exception as error:
            print(f"menu bar: {error}", flush=True)

    def on_login(_self, _command, sender) -> None:
        try:
            on = set_start_at_login(start_at_login_state() != "on")
            send(sender, "setState:", 1 if on else 0, types=[c_long])
        except Exception as error:
            print(f"menu bar: {error}", flush=True)

    def on_quit(_self, _command, _sender) -> None:
        os._exit(QUIT_STATUS)  # the program that started this item reads the status and stops too

    # One small class whose methods are the functions above. The references are kept for as long as
    # the item lives; AppKit holds only the addresses.
    actions = {
        "volumeChanged:": _ACTION(on_volume),
        "kindClicked:": _ACTION(on_kind),
        "testClicked:": _ACTION(on_test),
        "allPlayersClicked:": _ACTION(on_all_players),
        "loginClicked:": _ACTION(on_login),
        "quitClicked:": _ACTION(on_quit),
    }
    target_class = objc.lib.objc_allocateClassPair(objc.cls("NSObject"), b"Civ6TurnAnnouncerMenuTarget", 0)
    for selector, function in actions.items():
        objc.lib.class_addMethod(target_class, objc.sel(selector), ctypes.cast(function, c_void_p), b"v@:@")
    objc.lib.objc_registerClassPair(target_class)
    target = send(send(target_class, "alloc"), "init")

    menu = objc.new("NSMenu")
    send(menu, "setAutoenablesItems:", False, types=[c_bool])

    def add_item(title: str, action: Optional[str] = None, tag: int = 0, on: Optional[bool] = None):
        item = send(
            send(objc.cls("NSMenuItem"), "alloc"),
            "initWithTitle:action:keyEquivalent:",
            string(title),
            objc.sel(action) if action else None,
            string(""),
            types=[c_void_p, c_void_p, c_void_p],
        )
        if action:
            send(item, "setTarget:", target, types=[c_void_p])
        else:
            send(item, "setEnabled:", False, types=[c_bool])
        send(item, "setTag:", tag, types=[c_long])
        if on is not None:
            send(item, "setState:", 1 if on else 0, types=[c_long])
        send(menu, "addItem:", item, types=[c_void_p])
        return item

    def add_separator() -> None:
        send(menu, "addItem:", send(objc.cls("NSMenuItem"), "separatorItem"), types=[c_void_p])

    add_item(f"{APP_NAME} {__version__}")
    add_separator()
    volume_item = add_item(choices.volume_title())
    slider = send(
        objc.cls("NSSlider"),
        "sliderWithValue:minValue:maxValue:target:action:",
        choices.volume,
        1.0,
        100.0,
        target,
        objc.sel("volumeChanged:"),
        types=[c_double, c_double, c_double, c_void_p, c_void_p],
    )
    send(slider, "setTag:", _SLIDER_TAG, types=[c_long])
    send(slider, "setContinuous:", True, types=[c_bool])
    send(slider, "setFrame:", _Rect(20, 4, 200, 22), types=[_Rect], returns=None)
    holder = send(send(objc.cls("NSView"), "alloc"), "initWithFrame:", _Rect(0, 0, 240, 30), types=[_Rect])
    send(holder, "addSubview:", slider, types=[c_void_p])
    slider_item = add_item("Volume slider")
    send(slider_item, "setView:", holder, types=[c_void_p])
    send(slider_item, "setEnabled:", True, types=[c_bool])  # a switched-off item would not pass clicks to its slider
    add_separator()
    add_item("Say when")
    for kind in choices.kinds:
        add_item(KIND_TITLES[kind], "kindClicked:", _KIND_TAG + KINDS.index(kind), choices.is_on(kind))
    add_item("Speak for all players", "allPlayersClicked:", on=choices.all_players)
    add_separator()
    add_item("Play a test alert", "testClicked:")
    add_separator()
    login = start_at_login_state()
    if login == "computer":
        add_item("Start at login (set for this Mac)", on=True)  # shown, not changeable by one user
    elif login == "on" or find_app() is not None:
        add_item("Start at login", "loginClicked:", on=login == "on")
    add_item(f"Quit {APP_NAME}", "quitClicked:")

    status_bar = send(objc.cls("NSStatusBar"), "systemStatusBar")
    status_item = send(status_bar, "statusItemWithLength:", -1.0, types=[c_double])  # -1: as wide as its content
    send(status_item, "retain")
    button = send(status_item, "button")
    # The icon: "CIV" in a megaphone with sound coming out, drawn by tools/draw-icons.swift at four times its
    # size so it stays sharp on any screen. Without the file, the system's plain megaphone stands in.
    picture = Path(__file__).with_name("MenuBarIcon.png")
    image = None
    if picture.exists():
        image = send(send(objc.cls("NSImage"), "alloc"), "initWithContentsOfFile:", string(str(picture)), types=[c_void_p])
        if image:
            drawn = send(image, "size", returns=_Size)
            send(image, "setSize:", _Size(drawn.width * 18 / drawn.height, 18), types=[_Size], returns=None)
    if not image:
        image = send(
            objc.cls("NSImage"),
            "imageWithSystemSymbolName:accessibilityDescription:",
            string("megaphone"),
            string(APP_NAME),
            types=[c_void_p, c_void_p],
        )
    if image:
        send(image, "setTemplate:", True, types=[c_bool])
        send(button, "setImage:", image, types=[c_void_p])
    else:
        send(button, "setTitle:", string("Civ"), types=[c_void_p])
    send(button, "setToolTip:", string(APP_NAME), types=[c_void_p])
    send(status_item, "setMenu:", menu, types=[c_void_p])
    return {
        "objc": objc,
        "application": application,
        "choices": choices,
        "menu": menu,
        "slider": slider,
        "target": target,
        "volume_item": volume_item,
        "actions": actions,  # kept here so the functions outlive this call
        "status_item": status_item,
    }


def run(arguments, path: Path) -> int:
    built = build(arguments, path)
    _close_with_parent()
    built["objc"].send(built["application"], "run")
    return 0
