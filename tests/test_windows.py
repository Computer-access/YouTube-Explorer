"""Builds every window with a fake YouTube (hidden) and checks: no buttons, two Tab stops, unique shortcuts and
menu letters in every view, every list loads and every line and details text can be made.

Run:  python tests/test_windows.py
"""
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import wx  # noqa: E402

import ytx.i18n  # noqa: E402,F401
from ytx import appstate, youtubeApi  # noqa: E402
from ytx.credstore import MemoryBackend  # noqa: E402

failures = []


def check(name, condition, detail=""):
    print(("ok   " if condition else "FAIL ") + name + (f"  ({detail})" if detail and not condition else ""))
    if not condition:
        failures.append(name)


VIDEO = {"id": "vid00000001", "snippet": {"title": "First video", "channelId": "UCme", "channelTitle": "Me",
                                          "description": "About it", "tags": ["a"], "categoryId": "27",
                                          "publishedAt": "2026-12-01T10:00:00Z"},
         "status": {"privacyStatus": "private", "publishAt": "2026-12-31T10:00:00Z", "license": "youtube"},
         "statistics": {"viewCount": "1234", "likeCount": "5", "commentCount": "2"},
         "contentDetails": {"duration": "PT3M5S", "caption": "true", "definition": "hd"}}
THREAD = {"id": "th1", "snippet": {"videoId": "vid00000001", "totalReplyCount": 1, "topLevelComment": {
    "id": "c1", "snippet": {"authorDisplayName": "Ann", "textOriginal": "Nice", "textDisplay": "Nice",
                            "authorChannelId": {"value": "UCann"}, "publishedAt": "2026-12-02T10:00:00Z"}}},
          "replies": {"comments": [{"id": "c2", "snippet": {"authorDisplayName": "Me", "textOriginal": "Thanks"}}]}}
CHANNEL = {"id": "UCme", "snippet": {"title": "Me", "description": "My channel"},
           "contentDetails": {"relatedPlaylists": {"uploads": "UUme"}},
           "statistics": {"subscriberCount": "10", "videoCount": "1", "viewCount": "1234"},
           "brandingSettings": {"channel": {"description": "My channel", "keywords": "music"}}}
PLAYLIST = {"id": "PLone", "snippet": {"title": "Songs", "channelId": "UCme"}, "status": {"privacyStatus": "public"},
            "contentDetails": {"itemCount": 1}}


class FakeApi(youtubeApi.YouTubeApi):
    def get(self, path, **params):
        if path == "channels":
            return {"items": [CHANNEL]}
        if path == "playlistItems":
            return {"items": [{"id": "pi1", "snippet": {"playlistId": "PLone", "position": 0, "resourceId": {
                "kind": "youtube#video", "videoId": "vid00000001"}}, "contentDetails": {"videoId": "vid00000001"}}]}
        if path == "videos":
            return {"items": [VIDEO]}
        if path == "playlists":
            return {"items": [PLAYLIST]}
        if path == "commentThreads":
            return {"items": [THREAD]}
        if path == "comments":
            return {"items": [THREAD["replies"]["comments"][0]]}
        if path == "subscriptions":
            if params.get("myRecentSubscribers"):
                return {"items": [{"id": "s2", "subscriberSnippet": {"title": "Fan", "channelId": "UCfan"}}]}
            return {"items": [{"id": "s1", "snippet": {"title": "Other", "resourceId": {"channelId": "UCother"}},
                               "contentDetails": {"newItemCount": 2}}]}
        if path == "liveBroadcasts":
            return {"items": [{"id": "b1", "snippet": {"title": "Live", "scheduledStartTime": "2026-12-20T10:00:00Z"},
                               "status": {"lifeCycleStatus": "ready", "privacyStatus": "unlisted"},
                               "contentDetails": {}}]}
        if path == "captions":
            return {"items": [{"id": "cap1", "snippet": {"name": "Kannada", "language": "kn", "isDraft": False}}]}
        if path == "search":
            return {"items": [{"id": {"videoId": "vid00000001"}}]}
        if path == "videoCategories":
            return {"items": [{"id": "27", "snippet": {"title": "Education", "assignable": True}}]}
        return {"items": []}

    def request(self, method, url, params=None, body=None, raw=None, contentType=None, retry=True):
        if url == self.analyticsBase:
            metrics = params["metrics"].split(",")
            dims = [d for d in (params.get("dimensions") or "").split(",") if d]
            headers = [{"name": n} for n in dims + metrics]
            row = (["vid00000001"] if dims == ["video"] else ["x"] * len(dims)) + [1] * len(metrics)
            return {"columnHeaders": headers, "rows": [row]}
        return {}


class FakeSession:
    def accessToken(self):
        return "tok"


def syncRun(window, work, done):
    try:
        result = work()
    except Exception as error:  # reported by the view
        done(None, f"{type(error).__name__}: {error}")
        return
    done(result, None)


tmp = tempfile.mkdtemp(prefix="ytx-win-")
appstate.init(tmp, MemoryBackend())
appstate.setClient({"client_id": "1-x.apps.googleusercontent.com", "client_secret": ""})
appstate.addAccount({"id": "UCme", "snippet": {"title": "Me"}}, {"refresh_token": "R", "access_token": "A",
                                                                  "expires_at": 9e12})
appstate.apiFactory = lambda session: FakeApi(FakeSession())

app = wx.App(False)
from ytx import browser, common, itemframes, mainframe  # noqa: E402
for module in (browser, common, itemframes, mainframe):
    module.runAsync = syncRun
mainframe.MainFrame._firstStart = lambda self: None

errors = []
browser.BrowserFrame.say = lambda self, text: None
import ytx.forms as forms  # noqa: E402
forms.showError = lambda parent, message: errors.append(message)
browser.showError = forms.showError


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
