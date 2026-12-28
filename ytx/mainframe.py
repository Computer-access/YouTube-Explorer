# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""The main window: the signed-in channel's videos, uploads, playlists, comments, subscriptions, subscribers,
liked videos, search results, live streams and reports. Ctrl+1 to Ctrl+0 switch between them."""

import datetime
import os

import ui
import wx

from . import APP_NAME, VERSION, appstate, describe, signin
from .browser import SEPARATOR, Action, BrowserFrame, View, openPages
from .common import afterWork, copyAndSay, openInBrowser, requireApi, runAsync
from .flows import UploadQueue, VIDEO_FILES, askBroadcast, askUpload, editPlaylist, jobState, privacyNames
from .forms import FormDialog, askText, confirm, pickOne, showError, showInfo, whenActive
from .itemframes import (addToPlaylist, askAndOpenChannel, askAndOpenPlaylist, askAndOpenVideo, commentActions,
                         openChannel, openPlaylist, openThread, openVideo, paged, videoActions, _api)
from .youtubeApi import PRIVACY, watchUrl

_main = [None]


def mainWindow():
    frame = _main[0]
    try:
        return frame if frame and not frame.IsBeingDeleted() else None
    except RuntimeError:
        return None


REPORTS = (
    ("summary", "Summary"), ("videos", "Top videos"), ("days", "Day by day"), ("countries", "Countries"),
    ("traffic", "Traffic sources"), ("devices", "Devices"), ("age", "Age and gender"),
)
PERIODS = (7, 28, 90, 365)


class MainFrame(BrowserFrame):
    def __init__(self):
        _main[0] = self
        self.channel = None
        self.queue = UploadQueue(onChange=self._queueChanged)
        self.commentFilter = "published"
        self.commentSearch = ""
        self.searchState = {"query": "", "kind": "video", "order": "relevance", "channelId": None, "token": None}
        self.reportKind, self.reportDays = "summary", 28
        appstate.signInHandler = lambda parent: self.signIn()

        loadV, moreV = paged(self._fetchMyVideos)
        loadP, moreP = paged(lambda token: _api().myPlaylists(token))
        loadC, moreC = paged(lambda token: _api().channelComments(self.commentFilter, self.commentSearch, token))
        loadS, moreS = paged(lambda token: _api().subscriptions(token))
        loadF, moreF = paged(lambda token: _api().subscribers(token))
        loadL, moreL = paged(lambda token: _api().likedVideos(token))
        loadB, moreB = paged(lambda token: _api().broadcasts("all", token))

        self.videosView = View(_("My videos"), _("Vi&deo"), loadV, describe.video, self._videoDetail,
                               onActivate=lambda item: openVideo(self, item["id"]), moreLoader=moreV,
                               emptyText=self._notSignedInOr(_("No videos yet. Ctrl+U uploads one.")))
        self.uploadsView = View(_("Uploads"), _("&Upload"), lambda: list(self.queue.jobs), self._describeJob,
                                self._jobDetail, onActivate=self._openJob,
                                emptyText=_("No uploads. Ctrl+U chooses video files to upload."))
        self.playlistsView = View(_("Playlists"), _("&Playlist"), loadP, describe.playlist, describe.playlistDetail,
                                  onActivate=lambda item: openPlaylist(self, item), moreLoader=moreP,
                                  emptyText=self._notSignedInOr(_("No playlists. Ctrl+N makes one.")))
        self.commentsView = View(_("Comments"), _("Co&mment"), loadC, describe.comment, describe.commentDetail,
                                 onActivate=lambda item: openThread(self, item, lambda: None), moreLoader=moreC,
                                 statusText=self._commentStatus, emptyText=self._notSignedInOr(_("No comments.")))
        self.subscriptionsView = View(_("Subscriptions"), _("&Subscription"), loadS, describe.channel,
                                      lambda item: describe.channelDetail(item),
                                      onActivate=lambda item: openChannel(
                                          self, item["snippet"]["resourceId"]["channelId"]), moreLoader=moreS,
                                      emptyText=self._notSignedInOr(_("You subscribe to no channels.")))
        self.subscribersView = View(_("Subscribers"), _("Su&bscriber"), loadF, describe.channel,
                                    describe.channelDetail,
                                    onActivate=lambda item: openChannel(self, item.get("subscriberSnippet", {}).get(
                                        "channelId")), moreLoader=moreF,
                                    emptyText=self._notSignedInOr(_("No public subscribers to show.")))
        self.likedView = View(_("Liked videos"), _("&Liked video"), loadL, describe.video, self._videoDetail,
                              onActivate=lambda item: openVideo(self, item["id"]), moreLoader=moreL,
                              emptyText=self._notSignedInOr(_("No liked videos.")))
        self.searchView = View(_("Search results"), _("&Result"), self._searchFirst, self._describeResult,
                               self._resultDetail, onActivate=self._openResult, moreLoader=self._searchMore,
                               emptyText=_("Search YouTube with Ctrl+K."))
        self.liveView = View(_("Live streams"), _("&Live"), loadB, describe.broadcast, describe.broadcastDetail,
                             onActivate=lambda item: openInBrowser(
                                 f"https://studio.youtube.com/video/{item['id']}/livestreaming"), moreLoader=moreB,
                             emptyText=self._notSignedInOr(_("No live streams. Ctrl+N schedules one.")))
        self.reportsView = View(_("Reports"), _("&Report"), self._loadReport, lambda row: row[0],
                                lambda row: row[1], statusText=self._reportStatus,
                                emptyText=self._notSignedInOr(_("No data for this period.")))
        views = [self.videosView, self.uploadsView, self.playlistsView, self.commentsView, self.subscriptionsView,
                 self.subscribersView, self.likedView, self.searchView, self.liveView, self.reportsView]
        super().__init__(None, APP_NAME, views, fileMenu=[
            Action(_("Upload videos..."), lambda item: self.upload(), "Ctrl+U", needsItem=False),
            Action(_("Search YouTube..."), lambda item: self.askSearch(), "Ctrl+K", needsItem=False),
            SEPARATOR,
            Action(_("Open a video by link..."), lambda item: askAndOpenVideo(self), "Ctrl+L", needsItem=False),
            Action(_("Open a playlist by link..."), lambda item: askAndOpenPlaylist(self), needsItem=False),
            Action(_("Open a channel by link or handle..."), lambda item: askAndOpenChannel(self), needsItem=False),
        ], extraMenus=[
            (_("&Channel"), [
                Action(_("Channel details"), lambda item: self.showChannel(), needsItem=False),
                Action(_("Edit the description and keywords..."), lambda item: self.editChannel(), needsItem=False),
                SEPARATOR,
                Action(_("Open my channel in the browser"), lambda item: self._openMine(""), needsItem=False),
                Action(_("Open YouTube Studio"), lambda item: openInBrowser("https://studio.youtube.com"),
                       needsItem=False),
                Action(_("Open Studio: customisation (banner, picture, watermark)"), lambda item: openInBrowser(
                    "https://studio.youtube.com/channel/editing/images"), needsItem=False),
                Action(_("Open Studio: monetisation"), lambda item: openInBrowser(
                    "https://studio.youtube.com/channel/monetization"), needsItem=False),
                Action(_("Copy my channel link"), lambda item: self._copyMine(), needsItem=False),
            ]),
            (_("&Account"), [
                Action(_("Sign in..."), lambda item: self.signIn(), "Ctrl+Shift+I", needsItem=False),
                Action(_("Switch channel..."), lambda item: self.switchAccount(), needsItem=False),
                Action(_("Sign out..."), lambda item: self.signOut(), needsItem=False,
                       enabled=lambda: bool(appstate.activeAccount())),
                SEPARATOR,
                Action(_("Set up the Google client..."), lambda item: signin.setupClient(self), needsItem=False),
                Action(_("How to make the Google client"), lambda item: signin.showSetupSteps(self),
                       needsItem=False),
            ]),
            (_("&Tools"), [
                Action(_("Settings..."), lambda item: self.settingsDialog(), "Ctrl+Shift+S", needsItem=False),
                Action(_("Open the data folder"), lambda item: os.startfile(str(appstate.dataDir)), needsItem=False),
                Action(_("Open the error log"), lambda item: self._openLog(), needsItem=False),
                Action(_("About the daily quota"), lambda item: self._quotaInfo(), needsItem=False),
            ]),
        ], helpMenu=[
            Action(_("Keys"), lambda item: self._keys(), "F1", needsItem=False),
            Action(_("How to make the Google client"), lambda item: signin.showSetupSteps(self), needsItem=False),
            Action(_("About YouTube Explorer"), lambda item: showInfo(self, _(
                "{name} {version}\nManage your YouTube channel with menus and lists.\n"
                "Licence: GNU General Public License version 3.").format(name=APP_NAME, version=VERSION)),
                needsItem=False),
        ], exitLabel=_("E&xit\tAlt+F4"))
        self._setViewActions()
        self._rebuildViewMenu()
        self._setTitle()
        self.Bind(wx.EVT_CLOSE, self._onClose)
        if any(j["state"] in ("waiting", "stopped") for j in self.queue.jobs):
            # whenActive: a question asked while another program is in front would stay hidden behind it
            wx.CallLater(1500, whenActive, self._offerResume, "resume")
        if not appstate.activeAccount():
            wx.CallLater(800, whenActive, self._firstStart, "firstStart")

    # ----- setup -----

    def _notSignedInOr(self, text):
        return lambda: text if appstate.activeAccount() else _("Not signed in. Account menu, Sign in (Ctrl+Shift+I).")

    def _setStatus(self):
        empty = self.view.emptyText
        if callable(empty):
            self.view.emptyText = empty()
            try:
                super()._setStatus()
            finally:
                self.view.emptyText = empty
        else:
            super()._setStatus()

    def _setTitle(self):
        account = appstate.activeAccount()
        self.SetTitle(f"{APP_NAME} - {account['title']}" if account else APP_NAME)

    def _firstStart(self):
        if confirm(self, _("Welcome to YouTube Explorer. Sign in to your YouTube channel now?")):
            self.signIn()

    def _setViewActions(self):
        self.videosView.actions = [
            Action(_("Upload videos..."), lambda item: self.upload(), needsItem=False),
            SEPARATOR] + videoActions(self)
        self.uploadsView.actions = [
            Action(_("Add videos to upload..."), lambda item: self.upload(), needsItem=False),
            Action(_("Continue or retry"), self._retryJob, "Ctrl+R",
                   enabled=lambda: (self.selectedItem() or {}).get("state") in ("failed", "stopped")),
            Action(_("Stop uploading (can be continued)"), lambda item: self._stopQueue(), needsItem=False,
                   enabled=self.queue.busy),
            Action(_("Edit before upload..."), self._editJob, "Ctrl+E",
                   enabled=lambda: (self.selectedItem() or {}).get("state") in ("waiting", "failed", "stopped")),
            Action(_("Copy the video link"), lambda item: copyAndSay(watchUrl(item["videoId"])) if item.get("videoId")
                   else ui.message(_("Not uploaded yet.")), "Ctrl+Shift+L"),
            SEPARATOR,
            Action(_("Remove from the list"), self._removeJob, "Del"),
            Action(_("Remove all finished"), lambda item: self._clearJobs(), needsItem=False),
        ]
        self.playlistsView.actions = [
            Action(_("New playlist..."), lambda item: self.newPlaylist(), "Ctrl+N", needsItem=False),
            Action(_("Edit..."), self.editPlaylist, "Ctrl+E"),
            Action(_("Open in the browser"), lambda item: openInBrowser(
                f"https://www.youtube.com/playlist?list={item['id']}"), "Ctrl+Shift+B"),
            Action(_("Copy the link"), lambda item: copyAndSay(f"https://www.youtube.com/playlist?list={item['id']}"),
                   "Ctrl+Shift+L"),
            SEPARATOR,
            Action(_("Delete the playlist..."), self.deletePlaylist, "Del"),
        ]
        self.commentsView.actions = [
            (_("Show"), [
                Action(_("Published comments"), lambda item: self._commentsShow("published"), needsItem=False),
                Action(_("Held for review"), lambda item: self._commentsShow("heldForReview"), needsItem=False),
                Action(_("Likely spam"), lambda item: self._commentsShow("likelySpam"), needsItem=False),
                Action(_("Search comments..."), lambda item: self._commentsSearch(), needsItem=False),
            ]),
            SEPARATOR] + commentActions(self, ownerView=True)
        self.subscriptionsView.actions = [
            Action(_("Subscribe to a channel..."), lambda item: self._subscribeAsk(), "Ctrl+N", needsItem=False),
            Action(_("Open the channel in the browser"), lambda item: openInBrowser(
                f"https://www.youtube.com/channel/{item['snippet']['resourceId']['channelId']}"), "Ctrl+Shift+B"),
            Action(_("Copy the channel link"), lambda item: copyAndSay(
                f"https://www.youtube.com/channel/{item['snippet']['resourceId']['channelId']}"), "Ctrl+Shift+L"),
            SEPARATOR,
            Action(_("Unsubscribe..."), self._unsubscribe, "Del"),
        ]
        self.subscribersView.actions = [
            Action(_("Open the channel in the browser"), lambda item: openInBrowser(
                f"https://www.youtube.com/channel/{item.get('subscriberSnippet', {}).get('channelId', '')}"),
                "Ctrl+Shift+B"),
        ]
        self.likedView.actions = [a for a in videoActions(self) if a is SEPARATOR or isinstance(a, tuple)
                                  or a.key != "Del"]
        self.searchView.actions = [
            Action(_("New search..."), lambda item: self.askSearch(), "Ctrl+N", needsItem=False),
            Action(_("Add to a playlist..."), lambda item: addToPlaylist(self, [item["id"]]), "Ctrl+P",
                   enabled=lambda: (self.selectedItem() or {}).get("_kind") == "video"),
            Action(_("Subscribe to the channel"), self._subscribeResult),
            Action(_("Open the channel"), lambda item: openChannel(self, item.get("snippet", {}).get("channelId"))),
            Action(_("Open in the browser"), lambda item: openInBrowser(self._resultUrl(item)), "Ctrl+Shift+B"),
            Action(_("Copy the link"), lambda item: copyAndSay(self._resultUrl(item)), "Ctrl+Shift+L"),
        ]
        self.liveView.actions = [
            Action(_("Schedule a live stream..."), lambda item: self.newBroadcast(), "Ctrl+N", needsItem=False),
            Action(_("Stream key and server address..."), lambda item: self.streamKey(item), "Ctrl+Shift+K"),
            Action(_("Start the test (preview)"), lambda item: self._transition(item, "testing")),
            Action(_("Go live"), lambda item: self._transition(item, "live"), "Ctrl+G"),
            Action(_("End the stream..."), lambda item: self._transition(item, "complete")),
            Action(_("Open live control room"), lambda item: openInBrowser(
                f"https://studio.youtube.com/video/{item['id']}/livestreaming"), "Ctrl+Shift+B"),
            Action(_("Copy the watch link"), lambda item: copyAndSay(watchUrl(item["id"])), "Ctrl+Shift+L"),
            SEPARATOR,
            Action(_("Delete..."), self._deleteBroadcast, "Del"),
        ]
        self.reportsView.actions = [
            (_("Report"), [Action(_(name), lambda item, k=key: self._setReport(kind=k), needsItem=False)
                           for key, name in REPORTS]),
            (_("Period"), [Action(_("Last {n} days").format(n=n), lambda item, d=n: self._setReport(days=d),
                                  needsItem=False) for n in PERIODS]),
            Action(_("Open the video"), lambda item: openVideo(self, item[2]) if len(item) > 2 and item[2]
                   else ui.message(_("This line is not a video."))),
            Action(_("Copy the whole report"), lambda item: copyAndSay(
                "\n".join(row[0] for row in self.reportsView.items)), needsItem=False),
        ]

    # ----- my videos -----

    def _channelNow(self, api):
        if self.channel is None or self.channel.get("id") != api.myChannelId:
            self.channel = api.myChannel()
        return self.channel

    def _fetchMyVideos(self, token):
        api = _api()
        uploads = api.uploadsPlaylist(self._channelNow(api))
        return api.playlistVideos(uploads, token) if uploads else ([], None)

    def _videoDetail(self, item):
        from .flows import categoryName
        api = appstate.api()
        return describe.videoDetail(item, lambda c: categoryName(api, c) if api else c)

    # ----- uploads -----

    def upload(self, paths=None):
        api = requireApi(self)
        if not api:
            return
        if paths is None:
            with wx.FileDialog(self, _("Choose the videos to upload (several can be chosen)"), wildcard=VIDEO_FILES,
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                paths = dlg.GetPaths()
        if not paths:
            return
        jobs = askUpload(self, api, paths)
        if not jobs:
            return
        self.queue.add(jobs)
        self.showView(self.views.index(self.uploadsView), focus=True)
        ui.message(_("{n} added to the uploads. Each uses 1600 of the 10,000 daily quota units.").format(n=len(jobs)))

    def _queueChanged(self):
        if self.view is self.uploadsView:
            self.uploadsView.items = list(self.queue.jobs)
            self._fill(keep=True)
            self._setStatus()
        else:
            self.uploadsView.loaded = False
        if any(j["state"] == "done" for j in self.queue.jobs):
            self.videosView.loaded = False

    def _describeJob(self, job):
        return f"{job['snippet']['title']}, {jobState(job)}" + (f", {job['error']}" if job.get("error") else "")

    def _jobDetail(self, job):
        sn, st = job["snippet"], job["status"]
        lines = [_("File: {v}").format(v=job["path"]),
                 _("Size: {v} MB").format(v=round(job.get("size", 0) / 1048576, 1)),
                 _("State: {v}").format(v=jobState(job)),
                 _("Title: {v}").format(v=sn.get("title", "")),
                 _("Visibility: {v}").format(v=dict(zip(PRIVACY, privacyNames())).get(st.get("privacyStatus"), ""))]
        if job.get("videoId"):
            lines.append(_("Link: {v}").format(v=watchUrl(job["videoId"])))
        if job.get("error"):
            lines.append(_("Problem: {v}").format(v=job["error"]))
        if job.get("note"):
            lines.append(_("Note: {v}").format(v=job["note"]))
        lines += ["", sn.get("description", "")]
        return "\n".join(lines)

    def _openJob(self, job):
        if job.get("videoId"):
            openVideo(self, job["videoId"])
        else:
            self.readDetails()

    def _retryJob(self, job):
        self.queue.retry(job)
        ui.message(_("Upload continues."))

    def _stopQueue(self):
        self.queue.stop()
        ui.message(_("The upload stops after the current part."))

    def _editJob(self, job):
        api = requireApi(self)
        if not api:
            return
        from .flows import editVideo
        parts = editVideo(self, api, {"snippet": job["snippet"], "status": job["status"]})
        if parts:
            job["snippet"], job["status"] = parts
            if job.get("location"):
                job["location"] = ""  # the details go with a new upload address
            self.queue.save()
            self._queueChanged()

    def _removeJob(self, job):
        if job.get("state") == "uploading":
            ui.message(_("Stop the upload first."))
            return
        if self.queue.remove(job):
            self._queueChanged()
            ui.message(_("Removed from the list. The file itself is not touched."))

    def _clearJobs(self):
        self.queue.clearFinished()
        self._queueChanged()
        ui.message(_("Finished uploads removed from the list."))

    def _offerResume(self):
        count = sum(1 for j in self.queue.jobs if j["state"] in ("waiting", "stopped"))
        if count and confirm(self, _("{n} upload(s) did not finish last time. Continue them now?").format(n=count)):
            for job in self.queue.jobs:
                if job["state"] == "stopped":
                    job["state"] = "waiting"
            self.queue.start()

    # ----- playlists -----

    def newPlaylist(self):
        api = requireApi(self)
        details = api and editPlaylist(self)
        if details:
            runAsync(self, lambda: api.createPlaylist(*details),
                     afterWork(self, _("Playlist made."), lambda r: self.reload()))

    def editPlaylist(self, item):
        api = requireApi(self)
        details = api and editPlaylist(self, item)
        if details:
            runAsync(self, lambda: api.updatePlaylist(item, *details),
                     afterWork(self, _("Playlist saved."), lambda r: self.reload()))

    def deletePlaylist(self, item):
        api = requireApi(self)
        if api and confirm(self, _("Delete the playlist {name}? The videos themselves are not deleted.").format(
                name=item["snippet"]["title"])):
            runAsync(self, lambda: api.deletePlaylist(item["id"]),
                     afterWork(self, _("Playlist deleted."), lambda r: self.reload()))

    # ----- comments -----

    def _commentsShow(self, which):
        self.commentFilter = which
        self.reloadView(self.commentsView)
        ui.message({"published": _("Published comments"), "heldForReview": _("Held for review"),
                    "likelySpam": _("Likely spam")}[which])

    def _commentsSearch(self):
        text = askText(self, _("Show comments that contain (empty: all)"), _("Search comments"),
                       default=self.commentSearch)
        if text is not None:
            self.commentSearch = text.strip()
            self.reloadView(self.commentsView)

    def _commentStatus(self, items):
        name = {"published": _("published"), "heldForReview": _("held for review"),
                "likelySpam": _("likely spam")}[self.commentFilter]
        text = _("{n} comments ({which})").format(n=len(items), which=name)
        if self.commentSearch:
            text += " " + _("containing {words}").format(words=self.commentSearch)
        return text

    # ----- subscriptions -----

    def _subscribeAsk(self):
        text = askText(self, _("Channel link, handle (@name) or channel ID"), _("Subscribe to a channel"))
        api = text and text.strip() and requireApi(self)
        if not api:
            return
        from .itemframes import resolveChannel
        runAsync(self, lambda: api.subscribe(resolveChannel(api, text.strip())),
                 afterWork(self, _("Subscribed."), lambda r: self.reload()))

    def _unsubscribe(self, item):
        api = requireApi(self)
        if api and confirm(self, _("Unsubscribe from {name}?").format(name=item["snippet"]["title"])):
            runAsync(self, lambda: api.unsubscribe(item["id"]),
                     afterWork(self, _("Unsubscribed."), lambda r: self.reload()))

    # ----- search -----

    def askSearch(self):
        if not requireApi(self):
            return
        kinds = ["video", "channel", "playlist"]
        orders = ["relevance", "date", "viewCount", "rating"]
        state = self.searchState
        with FormDialog(self, _("Search YouTube"), [
            ("query", "text", _("&Search for"), state["query"]),
            ("kind", "choice", _("&Find"), kinds.index(state["kind"]), [_("Videos"), _("Channels"), _("Playlists")]),
            ("order", "choice", _("&Order"), orders.index(state["order"]),
             [_("Relevance"), _("Newest first"), _("Most viewed"), _("Highest rated")]),
            ("captions", "check", _("Only videos with &captions"), False),
            ("info", "info", _("About"), _("A search uses 100 of the 10,000 daily quota units.")),
        ], okLabel=_("&Search"), validate=lambda v: None if v["query"].strip() else _("Type what to search for.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            values = dlg.values()
        extra = {"videoCaption": "closedCaption"} if values["captions"] and values["kind"] == 0 else None
        self.search(values["query"].strip(), kinds[values["kind"]], orders[values["order"]], extra=extra)

    def search(self, query, kind="video", order="relevance", channelId=None, extra=None):
        self.searchState.update(query=query, kind=kind, order=order, channelId=channelId, token=None, extra=extra)
        self.bringToFront()
        index = self.views.index(self.searchView)
        self.searchView.loaded = False
        self.showView(index, focus=True)

    def _searchFetch(self, token):
        state = self.searchState
        if not state["query"]:
            return [], None
        api = _api()
        items, nextToken = api.search(state["query"], state["kind"], state["order"], token, state["channelId"],
                                      state.get("extra"))
        result = []
        if state["kind"] == "video":
            ids = [i["id"].get("videoId") for i in items if i["id"].get("videoId")]
            for video in api.videosByIds(ids):
                video["_kind"], video["_showChannel"] = "video", True
                result.append(video)
        else:
            for item in items:
                entry = dict(item)
                entry["_kind"] = state["kind"]
                entry["id"] = item["id"].get("channelId") if state["kind"] == "channel" else item["id"].get(
                    "playlistId")
                result.append(entry)
        return result, nextToken

    def _searchFirst(self):
        items, self.searchState["token"] = self._searchFetch(None)
        return items

    def _searchMore(self, count):
        if not self.searchState.get("token"):
            return []
        items, self.searchState["token"] = self._searchFetch(self.searchState["token"])
        return items

    def _describeResult(self, item):
        if item.get("_kind") == "video":
            return describe.video(item)
        sn = item.get("snippet", {})
        kind = _("Channel") if item.get("_kind") == "channel" else _("Playlist")
        return f"{kind}: {sn.get('title', '')}" + (f", {sn['channelTitle']}" if item.get("_kind") == "playlist" else "")

    def _resultDetail(self, item):
        if item.get("_kind") == "video":
            return self._videoDetail(item)
        sn = item.get("snippet", {})
        return "\n".join([sn.get("title", ""), sn.get("channelTitle", ""), self._resultUrl(item), "",
                          sn.get("description", "")])

    def _resultUrl(self, item):
        if item.get("_kind") == "channel":
            return f"https://www.youtube.com/channel/{item['id']}"
        if item.get("_kind") == "playlist":
            return f"https://www.youtube.com/playlist?list={item['id']}"
        return watchUrl(item["id"])

    def _openResult(self, item):
        if item.get("_kind") == "channel":
            openChannel(self, item["id"])
        elif item.get("_kind") == "playlist":
            openPlaylist(self, item["id"])
        else:
            openVideo(self, item["id"])

    def _subscribeResult(self, item):
        api = requireApi(self)
        channelId = item["id"] if item.get("_kind") == "channel" else item.get("snippet", {}).get("channelId")
        if api and channelId:
            runAsync(self, lambda: api.subscribe(channelId), afterWork(self, _("Subscribed.")))

    # ----- live -----

    def newBroadcast(self):
        api = requireApi(self)
        details = api and askBroadcast(self)
        if details:
            def work():
                broadcast = api.createBroadcast(**details)
                streams = api.streams()
                stream = streams[0] if streams else api.createStream(_("YouTube Explorer stream"))
                api.bind(broadcast["id"], stream["id"])
                return broadcast
            runAsync(self, work, afterWork(self, _("Live stream scheduled. Use Stream key to set up your streaming "
                                                   "program."), lambda r: self.reload()))

    def streamKey(self, item):
        api = requireApi(self)
        if not api:
            return

        def work():
            streams = api.streams()
            bound = item.get("contentDetails", {}).get("boundStreamId")
            stream = next((s for s in streams if s["id"] == bound), streams[0] if streams else None)
            if stream is None:
                stream = api.createStream(_("YouTube Explorer stream"))
                api.bind(item["id"], stream["id"])
            elif not bound:
                api.bind(item["id"], stream["id"])
            return stream

        def show(stream, error):
            if error:
                showError(self, error)
                return
            info = stream.get("cdn", {}).get("ingestionInfo", {})
            with FormDialog(self, _("Stream key"), [
                ("server", "text", _("&Server address (RTMP)"), info.get("ingestionAddress", "")),
                ("backup", "text", _("&Backup server"), info.get("backupIngestionAddress", "")),
                ("key", "text", _("Stream &key (secret: whoever has it can stream to your channel)"),
                 info.get("streamName", "")),
                ("state", "info", _("Stream state"), stream.get("status", {}).get("streamStatus", "")),
            ], okLabel=_("Close")) as dlg:
                dlg.ShowModal()
        runAsync(self, work, show)

    def _transition(self, item, status):
        api = requireApi(self)
        if not api:
            return
        if status == "complete" and not confirm(self, _("End the live stream {name} now?").format(
                name=item["snippet"]["title"])):
            return
        texts = {"testing": _("Test started. Check it in the live control room."), "live": _("You are live."),
                 "complete": _("Stream ended.")}
        runAsync(self, lambda: api.transition(item["id"], status),
                 afterWork(self, texts[status], lambda r: self.reload()))

    def _deleteBroadcast(self, item):
        api = requireApi(self)
        if api and confirm(self, _("Delete the live stream {name}?").format(name=item["snippet"]["title"])):
            runAsync(self, lambda: api.deleteBroadcast(item["id"]),
                     afterWork(self, _("Deleted."), lambda r: self.reload()))

    # ----- reports -----

    def _setReport(self, kind=None, days=None):
        self.reportKind = kind or self.reportKind
        self.reportDays = days or self.reportDays
        self.reloadView(self.reportsView)

    def _reportStatus(self, rows):
        name = dict(REPORTS).get(self.reportKind, "")
        return _("{report}, last {n} days: {count} lines").format(report=_(name), n=self.reportDays, count=len(rows))

    def _loadReport(self):
        api = _api()
        end = datetime.date.today()
        start = end - datetime.timedelta(days=self.reportDays)
        s, e = start.isoformat(), end.isoformat()
        kind = self.reportKind
        names = {"views": _("Views"), "estimatedMinutesWatched": _("Minutes watched"),
                 "averageViewDuration": _("Average view length (seconds)"), "likes": _("Likes"),
                 "dislikes": _("Dislikes"), "comments": _("Comments"), "shares": _("Shares"),
                 "subscribersGained": _("Subscribers gained"), "subscribersLost": _("Subscribers lost"),
                 "viewerPercentage": _("Percent of viewers")}
        if kind == "summary":
            metrics = ("views,estimatedMinutesWatched,averageViewDuration,likes,dislikes,comments,shares,"
                       "subscribersGained,subscribersLost")
            headers, rows = api.report(s, e, metrics)
            if not rows:
                return []
            return [(f"{names.get(h, h)}: {v:,}" if isinstance(v, int) else f"{names.get(h, h)}: {v}",
                     f"{names.get(h, h)}: {v}\n" + _("From {s} to {e}").format(s=s, e=e)) for h, v in zip(headers,
                                                                                                       rows[0])]
        if kind == "videos":
            headers, rows = api.report(s, e, "views,estimatedMinutesWatched,likes,comments", "video", "-views", 50)
            titles = {v["id"]: v["snippet"]["title"] for v in api.videosByIds([r[0] for r in rows], "snippet")}
            return [(_("{title}: {views} views, {minutes} minutes, {likes} likes, {comments} comments").format(
                title=titles.get(r[0], r[0]), views=r[1], minutes=r[2], likes=r[3], comments=r[4]),
                watchUrl(r[0]), r[0]) for r in rows]
        if kind == "days":
            headers, rows = api.report(s, e, "views,estimatedMinutesWatched,subscribersGained", "day", "-day")
            return [(_("{day}: {views} views, {minutes} minutes, {subs} new subscribers").format(
                day=r[0], views=r[1], minutes=r[2], subs=r[3]), str(r)) for r in rows]
        dims = {"countries": ("country", "views,estimatedMinutesWatched", "-views"),
                "traffic": ("insightTrafficSourceType", "views,estimatedMinutesWatched", "-views"),
                "devices": ("deviceType", "views,estimatedMinutesWatched", "-views"),
                "age": ("ageGroup,gender", "viewerPercentage", "")}[kind]
        headers, rows = api.report(s, e, dims[1], dims[0], dims[2], 50 if kind == "countries" else None)
        return [(", ".join(f"{names.get(h, h)}: {v}" for h, v in zip(headers, r)), str(r)) for r in rows]

    # ----- channel -----

    def showChannel(self):
        api = requireApi(self)
        if api:
            from .textwin import TextFrame
            runAsync(self, api.myChannel, lambda ch, error: showError(
                self, error) if error else TextFrame(self, _("Channel details"), describe.channelDetail(ch)))

    def editChannel(self):
        api = requireApi(self)
        if not api:
            return

        def edit(channel, error):
            if error:
                showError(self, error)
                return
            info = channel.get("brandingSettings", {}).get("channel", {})
            with FormDialog(self, _("Edit the channel"), [
                ("description", "multiline", _("&Description (up to 1000 characters)"), info.get("description", "")),
                ("keywords", "text", _("&Keywords (separated by spaces; put several words in quotes)"),
                 info.get("keywords", "")),
                ("country", "text", _("&Country code (for example IN)"), info.get("country", "")),
                ("language", "text", _("Channel &language code (for example kn)"), info.get("defaultLanguage", "")),
                ("trailer", "text", _("&Trailer for visitors who are not subscribed (video link or ID)"),
                 info.get("unsubscribedTrailer", "")),
            ], okLabel=_("&Save"), validate=lambda v: _("The description is too long.") if len(
                    v["description"]) > 1000 else None) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                values = dlg.values()
            from .youtubeApi import videoId as parseVideo
            trailer = parseVideo(values["trailer"]) if values["trailer"].strip() else ""
            runAsync(self, lambda: api.updateChannel(channel, values["description"], values["keywords"].strip(),
                                                     values["country"].strip().upper(), values["language"].strip(),
                                                     trailer or ""),
                     afterWork(self, _("Channel saved."), lambda r: setattr(self, "channel", None)))
        runAsync(self, api.myChannel, edit)

    def _openMine(self, suffix):
        account = appstate.activeAccount()
        if account:
            openInBrowser(f"https://www.youtube.com/channel/{account['id']}{suffix}")
        else:
            ui.message(_("Not signed in."))

    def _copyMine(self):
        account = appstate.activeAccount()
        if account:
            copyAndSay(f"https://www.youtube.com/channel/{account['id']}")

    # ----- account -----

    def signIn(self):
        if signin.signIn(self):
            self._afterAccountChange()

    def switchAccount(self):
        accounts = appstate.accounts()
        if not accounts:
            self.signIn()
            return
        names = [a["title"] for a in accounts] + [_("Sign in to another channel...")]
        active = appstate.settings.option("active")
        current = next((i for i, a in enumerate(accounts) if a["id"] == active), 0)
        index = pickOne(self, _("Which channel?"), names, current)
        if index is None:
            return
        if index == len(accounts):
            self.signIn()
            return
        appstate.switchTo(accounts[index]["id"])
        self._afterAccountChange()
        ui.message(_("Now working with {name}.").format(name=accounts[index]["title"]))

    def signOut(self):
        account = appstate.activeAccount()
        if account and confirm(self, _("Sign out of {name}? The sign-in is also removed at Google.").format(
                name=account["title"])):
            appstate.removeAccount(account["id"])
            self._afterAccountChange()
            ui.message(_("Signed out."))

    def _afterAccountChange(self):
        self.channel = None
        self._setTitle()
        for view in self.views:
            if view is not self.uploadsView:
                view.loaded, view.items = False, []
        self.reload()

    # ----- tools -----

    def settingsDialog(self):
        s = appstate.settings
        from .i18n import LANGUAGES as UI_LANGUAGES
        from .flows import LANGUAGES
        codes = [c for c, _n in UI_LANGUAGES]
        with FormDialog(self, _("Settings"), [
            ("language", "choice", _("Program &language (after a restart)"),
             codes.index(s.option("language")) if s.option("language") in codes else 0, [n for _c, n in UI_LANGUAGES]),
            ("privacy", "choice", _("Default &visibility of uploads"),
             PRIVACY.index(s.option("defaultPrivacy")) if s.option("defaultPrivacy") in PRIVACY else 2,
             privacyNames()),
            ("videoLanguage", "combo", _("Default video l&anguage code"), s.option("defaultLanguage") or "", LANGUAGES),
            ("region", "text", _("&Region code for categories (for example IN)"), s.option("region") or "IN"),
            ("notify", "check", _("&Notify subscribers about new uploads"), s.option("notifySubscribers")),
            ("kids", "check", _("My videos are made for &kids"), s.option("madeForKids")),
            ("progress", "check", _("Speak upload &progress every 10 percent"), s.option("speakProgress")),
            ("footer", "multiline", _("Text added to the &description of each upload (links, credits)"),
             s.option("descriptionFooter") or ""),
            ("folder", "text", _("&Folder for downloaded captions (empty: ask)"), s.option("downloadFolder") or ""),
        ]) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        s.update(language=codes[v["language"]], defaultPrivacy=PRIVACY[v["privacy"]],
                 defaultLanguage=v["videoLanguage"].strip(), region=v["region"].strip().upper() or "IN",
                 notifySubscribers=v["notify"], madeForKids=v["kids"], speakProgress=v["progress"],
                 descriptionFooter=v["footer"], downloadFolder=v["folder"].strip())
        s.save()
        ui.message(_("Settings saved."))

    def _openLog(self):
        path = appstate.dataDir / "errors.log"
        if path.exists():
            os.startfile(str(path))
        else:
            ui.message(_("The error log is empty."))

    def _quotaInfo(self):
        showInfo(self, _("Your Google project may use 10,000 units a day (it starts again at midnight Pacific time).\n"
                         "Reading a list: 1 unit. A change (edit, comment, playlist): 50. Captions: 400.\n"
                         "A search: 100. A video upload: 1600 (so about 6 uploads a day).\n"
                         "More quota can be asked for in Google Cloud Console, YouTube Data API, Quotas."),
                 _("About the daily quota"))

    def _keys(self):
        from .textwin import TextFrame
        TextFrame(self, _("Keys"), _(
            "Main window parts: Ctrl+1 My videos, Ctrl+2 Uploads, Ctrl+3 Playlists, Ctrl+4 Comments, "
            "Ctrl+5 Subscriptions, Ctrl+6 Subscribers, Ctrl+7 Liked videos, Ctrl+8 Search results, "
            "Ctrl+9 Live streams, Ctrl+0 Reports. Ctrl+Page Down / Page Up: next or previous part.\n"
            "Enter: open. Applications key, Shift+F10 or a right click: everything for the selected item, also in "
            "the details.\n"
            "Ctrl+U upload, Ctrl+K search, Ctrl+L open a video link, F5 refresh, Ctrl+Shift+M load more.\n"
            "Ctrl+E edit, Ctrl+T thumbnail, Ctrl+P add to a playlist, Del delete, Ctrl+R reply.\n"
            "Ctrl+Shift+B open in the browser, Ctrl+Shift+L copy the link.\n"
            "Ctrl+F filter the list, Escape clear the filter, F4 read the details in a window.\n"
            "Ctrl+Tab next window, Ctrl+W close a window, Alt+F4 exit."))

    def _onClose(self, event):
        if self.queue.busy() and not confirm(self, _("An upload is running. Stop it and exit? It can be continued "
                                                     "at the next start.")):
            event.Veto()
            return
        self.queue.stop()
        for page in openPages():
            if page is not self:
                try:
                    page.Destroy()
                except RuntimeError:
                    pass
        event.Skip()
