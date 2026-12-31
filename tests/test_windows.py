"""Builds every window with a fake YouTube (hidden) and checks: no buttons, two Tab stops, unique shortcuts and
menu letters in every view, every list loads and every line and details text can be made.

Run:  python tests/test_windows.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import wx  # noqa: E402

failures = []


def check(name, condition, detail=""):
    print(("ok   " if condition else "FAIL ") + name + (f"  ({detail})" if detail and not condition else ""))
    if not condition:
        failures.append(name)


from fake_youtube import THREAD, errors, itemframes, mainframe  # noqa: E402


def menuState(frame):
    bar = frame.GetMenuBar()
    titles = [bar.GetMenuLabel(i) for i in range(bar.GetMenuCount())]
    keys = []

    def walk(menu):
        for item in menu.GetMenuItems():
            if item.GetSubMenu():
                walk(item.GetSubMenu())
            elif "\t" in item.GetItemLabel():
                keys.append(item.GetItemLabel().split("\t")[1].lower())
    for i in range(bar.GetMenuCount()):
        walk(bar.GetMenu(i))
    letters = [re.search(r"&(\w)", t).group(1).lower() for t in titles if re.search(r"&(\w)", t)]
    return titles, keys, letters


def checkFrame(name, frame):
    buttons = [w for w in frame.GetChildren()[0].GetChildren() if isinstance(w, wx.Button)]
    check(f"{name}: no buttons", not buttons)
    focusable = [w for w in frame.GetChildren()[0].GetChildren() if w.AcceptsFocusFromKeyboard()]
    check(f"{name}: two Tab stops", len(focusable) == 2, str(focusable))
    for index, view in enumerate(frame.views):
        frame.showView(index)
        titles, keys, letters = menuState(frame)
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        check(f"{name} / {view.title}: unique shortcuts", not dupes, str(dupes))
        lettersDupes = sorted({k for k in letters if letters.count(k) > 1})
        check(f"{name} / {view.title}: unique menu letters", not lettersDupes, f"{titles}")
        check(f"{name} / {view.title}: loads", view.loaded and not errors, str(errors[-1:]))
        for item in view.items:
            view.describe(item)
            view.detail(item)
        check(f"{name} / {view.title}: has lines", bool(view.items) or view is frame.views[1] and name == "main",
              str(view.items))
        errors.clear()


main = mainframe.MainFrame()
main.searchState["query"] = "music"
checkFrame("main", main)
video = itemframes.VideoFrame(main, "vid00000001")
checkFrame("video", video)
playlist = itemframes.PlaylistFrame(main, "PLone")
checkFrame("playlist", playlist)
channel = itemframes.ChannelFrame(main, "UCother")
checkFrame("channel", channel)
thread = itemframes.ThreadFrame(main, THREAD)
checkFrame("thread", thread)
for frame in (thread, channel, playlist, video, main):
    frame.Destroy()
print("FAILURES:", len(failures), failures)
sys.exit(1 if failures else 0)
