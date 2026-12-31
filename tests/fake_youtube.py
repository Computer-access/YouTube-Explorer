"""A made-up YouTube for the window tests: no internet, no account. Importing it makes the wx.App."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wx  # noqa: E402

import ytx.i18n  # noqa: E402,F401
from ytx import appstate, youtubeApi  # noqa: E402
from ytx.credstore import MemoryBackend  # noqa: E402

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
