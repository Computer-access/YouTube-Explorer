"""Opens the menus of the Applications key, Shift+F10 and the right click, reads their lines and chooses some.

Run on Windows:  python tests/test_context_menus.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import wx  # noqa: E402

import menuprobe  # noqa: E402
from fake_youtube import app, browser, forms, itemframes, mainframe  # noqa: E402
from ytx import textwin  # noqa: E402
menuprobe.orLeaveOut()

failures = []
copied = []
for module in (browser, mainframe, itemframes, textwin):
    module.copyAndSay = copied.append


def check(condition, name):
    print(("ok   " if condition else "FAIL ") + name, flush=True)
    if not condition:
        failures.append(name)


frame = mainframe.MainFrame()
frame.Show()


def steps():
    yield 0.8
    frame.Raise()
    three = menuprobe.threeWays
    video = frame.views[0].items[0]
    frame.views[0].items = [video, dict(video, id="vid00000002", snippet=dict(video["snippet"], title="Second video"))]
    frame._fill()
    yield from three(check, "my videos", frame._list, ["Open (Enter)", "Edit details", "Copy the link",
                                                        "Copy the details", "Filter the list", "Refresh"])
    menu = yield from menuprobe.openMenu("click", frame._list.ClientToScreen(wx.Point(30, 26)))
    check(menu is not None and frame._list.GetSelection() == 1 and "Second video" in frame._text.GetValue(),
          "a right click selects the line under the pointer and shows its details")
    yield from menuprobe.openMenu("apps", choose="Copy the selected line")
    check(copied and "Second video" in copied[-1], f"Copy the selected line: {copied[-1:]}")
    for index, view in enumerate(frame.views):
        frame.showView(index, focus=True)
        yield 0.1
        menu = yield from menuprobe.openMenu("apps")
        check(menu is not None and len(menu.lines) > 5, f"{view.title}: the list has a menu ({menu!r})")
    frame.showView(0, focus=True)

    yield from three(check, "details", frame._text, ["Copy the details", "Select all", "Read the details in a window",
                                                      "Video"])
    frame._text.SelectAll()
    yield from menuprobe.openMenu("apps", choose="Copy the selected text")
    check(copied and "First video" in copied[-1] or "Second video" in copied[-1], f"copied: {copied[-1:]}")

    window = textwin.TextFrame(frame, "Details", "one\ntwo\nthree")
    yield 0.4
    yield from three(check, "reading window", window._text, ["Copy all", "Select all", "Find...", "Go to line", "Close"])
    yield from menuprobe.openMenu("apps", choose="Close")
    yield 0.3
    check(not window or window.IsBeingDeleted(), "Close closes the reading window")

    results = []
    wx.CallLater(100, lambda: results.append(forms.pickOne(frame, "Which?", ["one", "two", "three"], 1)))
    yield 0.8
    menu = yield from menuprobe.openMenu("apps", choose="Choose this one")
    yield 0.5
    check(menu is not None and results == [1], f"a list to choose from: {menu!r} {results}")


def done(error):
    if error:
        print(error, flush=True)
        failures.append("stopped with an error")
    print("FAILURES:", len(failures), failures, flush=True)
    os._exit(1 if failures else 0)


wx.CallLater(300, menuprobe.run, steps(), done)
wx.CallLater(240_000, done, "timed out")
app.MainLoop()
