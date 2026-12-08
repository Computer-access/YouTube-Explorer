# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Windows for one video, playlist, channel or comment thread, and the menu items they share with the main window."""

import os

import ui
import wx

from . import appstate, describe
from .browser import SEPARATOR, Action, BrowserFrame, View, openOnce, windowKey
from .common import afterWork, copyAndSay, openInBrowser, requireApi, runAsync
from .flows import askCaption, categoryName, editPlaylist, editVideo, IMAGE_FILES
from .forms import askText, confirm, pickOne, showError
from .youtubeApi import playlistId as parsePlaylistId
from .youtubeApi import studioUrl, videoId as parseVideoId, watchUrl


def myChannelId():
    account = appstate.activeAccount()
    return account["id"] if account else ""


def isMine(item):
    sn = (item or {}).get("snippet", {})
    return bool(item) and sn.get("channelId") == myChannelId()


def paged(fetch):
    """fetch(pageToken) -> (items, nextToken). Returns (loader, moreLoader) for a View."""
    state = {"token": None}

    def load():
        items, state["token"] = fetch(None)
        return items

    def more(count):
        if not state["token"]:
            return []
        items, state["token"] = fetch(state["token"])
        return items
    return load, more


def _api():
    api = appstate.api()
    if api is None:
        from .youtubeApi import ApiError
        raise ApiError(_("Not signed in. Account menu, Sign in."))
    return api


# ----- video actions shared by every list of videos -----

def videoActions(frame, withOpenParts=True):
    """Menu items for a video item (a videos.list resource). frame.reload() after changes."""

    def mine():
        return isMine(frame.selectedItem())

    def edit(item):
        api = requireApi(frame)
        if not api:
            return
        parts = editVideo(frame, api, item)
        if parts is None:
            return
        snippet, status = parts

        def saved(result):
            item.update({k: v for k, v in (result or {}).items() if k in ("snippet", "status")})
            frame.reload()
        runAsync(frame, lambda: api.updateVideo(item, snippet, status),
                 afterWork(frame, _("Video saved."), saved))

    def thumbnail(item):
        api = requireApi(frame)
        if not api:
            return
        with wx.FileDialog(frame, _("Choose the thumbnail image (JPEG or PNG, up to 2 MB, 1280 by 720 is best)"),
                           wildcard=IMAGE_FILES, style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        ui.message(_("Sending the thumbnail..."))
        runAsync(frame, lambda: api.setThumbnail(item["id"], path), afterWork(frame, _("Thumbnail set.")))

    def setPrivacy(item, privacy):
        api = requireApi(frame)
        if not api:
            return
        if privacy == "public" and item.get("status", {}).get("publishAt"):
            if not confirm(frame, _("This video is scheduled. Make it public now and drop the schedule?")):
                return

        def saved(result):
            item["status"] = (result or {}).get("status", item.get("status"))
            frame.reload()
        runAsync(frame, lambda: api.updateVideo(item, status={"privacyStatus": privacy, "publishAt": ""}),
                 afterWork(frame, _("Visibility changed."), saved))

    def rate(item, rating):
        api = requireApi(frame)
        if api:
            texts = {"like": _("Liked."), "dislike": _("Disliked."), "none": _("Rating removed.")}
            runAsync(frame, lambda: api.rate(item["id"], rating), afterWork(frame, texts[rating]))

    def delete(item):
        api = requireApi(frame)
        if not api:
            return
        title = item.get("snippet", {}).get("title", "")
        if not confirm(frame, _("Delete the video {title} from YouTube for ever? Its views and comments are lost. "
                                "This cannot be undone.").format(title=title)):
            return

        def removed(result):
            view = frame.view
            if item in view.items:
                view.items.remove(item)
            frame.reload()
        runAsync(frame, lambda: api.deleteVideo(item["id"]), afterWork(frame, _("Video deleted."), removed))

    actions = [
        Action(_("Edit details..."), edit, "Ctrl+E", enabled=mine),
        Action(_("Set the thumbnail..."), thumbnail, "Ctrl+T", enabled=mine),
        Action(_("Add to a playlist..."), lambda item: addToPlaylist(frame, [item["id"]]), "Ctrl+P"),
        (_("Visibility"), [
            Action(_("Make public"), lambda item: setPrivacy(item, "public"), enabled=mine),
            Action(_("Make unlisted"), lambda item: setPrivacy(item, "unlisted"), enabled=mine),
            Action(_("Make private"), lambda item: setPrivacy(item, "private"), enabled=mine),
        ]),
        (_("Rating"), [
            Action(_("Like"), lambda item: rate(item, "like")),
            Action(_("Dislike"), lambda item: rate(item, "dislike")),
            Action(_("Remove my rating"), lambda item: rate(item, "none")),
        ]),
    ]
    if withOpenParts:
        actions += [
            Action(_("Captions"), lambda item: openVideo(frame, item["id"], "captions")),
            Action(_("Comments"), lambda item: openVideo(frame, item["id"], "comments")),
        ]
    actions += [
        SEPARATOR,
        Action(_("Open in the browser"), lambda item: openInBrowser(watchUrl(item["id"])), "Ctrl+Shift+B"),
        Action(_("Open in YouTube Studio"), lambda item: openInBrowser(studioUrl(item["id"])), enabled=mine),
        Action(_("Copy the link"), lambda item: copyAndSay(watchUrl(item["id"])), "Ctrl+Shift+L"),
        Action(_("Copy the short link"), lambda item: copyAndSay(f"https://youtu.be/{item['id']}")),
        Action(_("Copy the embed code"), lambda item: copyAndSay(
            f'<iframe width="560" height="315" src="https://www.youtube.com/embed/{item["id"]}" '
            f'title="{item.get("snippet", {}).get("title", "").replace(chr(34), "")}" frameborder="0" '
            'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" '
            'allowfullscreen></iframe>')),
        Action(_("Copy the video ID"), lambda item: copyAndSay(item["id"])),
        SEPARATOR,
        Action(_("Delete the video..."), delete, "Del", enabled=mine),
    ]
    return actions


def addToPlaylist(frame, videoIds):
    """Choose one of my playlists (or make a new one) and add the videos."""
    api = requireApi(frame)
    if not api:
        return

    def chosen(playlists, error):
        if error:
            showError(frame, error)
            return
        names = [_("New playlist...")] + [describe.playlist(p) for p in playlists]
        index = pickOne(frame, _("Add to which playlist?"), names, 1 if playlists else 0)
        if index is None:
            return
        if index == 0:
            details = editPlaylist(frame)
            if not details:
                return

            def work():
                made = api.createPlaylist(*details)
                for vid in videoIds:
                    api.addToPlaylist(made["id"], vid)
                return made
        else:
            target = playlists[index - 1]

            def work():
                for vid in videoIds:
                    api.addToPlaylist(target["id"], vid)
                return target
        runAsync(frame, work, afterWork(frame, lambda p: _("Added to {name}.").format(
            name=p.get("snippet", {}).get("title", ""))))
    runAsync(frame, lambda: api.allPages("playlists", part="snippet,status,contentDetails", mine="true",
                                         maxItems=500), chosen)


def openVideo(parent, videoId_, start="details"):
    return openOnce(windowKey("video", videoId_), lambda: VideoFrame(parent, videoId_, start),
                    lambda frame: frame.showStart(start))


def openPlaylist(parent, playlist):
    pid = playlist if isinstance(playlist, str) else playlist["id"]
    return openOnce(windowKey("playlist", pid), lambda: PlaylistFrame(parent, pid))


def openChannel(parent, channelId):
    if not channelId:
        ui.message(_("No channel is known for this item."))
        return None
    if channelId == myChannelId():
        from .browser import openPages
        pages = openPages()
        if pages:
            pages[0].bringToFront()
            return pages[0]
    return openOnce(windowKey("channel", channelId), lambda: ChannelFrame(parent, channelId))


def openThread(parent, thread, onChange=None):
    return openOnce(windowKey("thread", thread["id"]), lambda: ThreadFrame(parent, thread, onChange))


def askAndOpenVideo(parent):
    text = askText(parent, _("Link or ID of the video"), _("Open a video"))
    if text is None:
        return
    vid = parseVideoId(text)
    if not vid:
        showError(parent, _("No video was found in this text."))
        return
    openVideo(parent, vid)


def askAndOpenPlaylist(parent):
    text = askText(parent, _("Link or ID of the playlist"), _("Open a playlist"))
    if text is None:
        return
    pid = parsePlaylistId(text) or text.strip()
    if pid:
        openPlaylist(parent, pid)


def askAndOpenChannel(parent):
    text = askText(parent, _("Channel link, handle (@name) or channel ID"), _("Open a channel"))
    if not text or not text.strip():
        return
    api = requireApi(parent)
    if not api:
        return
    runAsync(parent, lambda: resolveChannel(api, text.strip()),
             lambda cid, error: showError(parent, error) if error else openChannel(parent, cid))


def resolveChannel(api, text):
    """A channel ID from a link, an @handle or an ID."""
    from .youtubeApi import ApiError
    text = text.strip().rstrip("/")
    if "/channel/" in text:
        return text.split("/channel/")[1].split("/")[0].split("?")[0]
    if text.startswith("UC") and len(text) == 24:
        return text
    handle = text.split("youtube.com/")[-1] if "youtube.com/" in text else text
    handle = handle.split("/")[0].split("?")[0]
    if not handle.startswith("@"):
        handle = "@" + handle
    items = api.get("channels", part="id", forHandle=handle).get("items", [])
    if not items:
        raise ApiError(_("No channel was found for {text}.").format(text=text), 404)
    return items[0]["id"]


# ----- comment actions -----

def commentActions(frame, onChange=None, ownerView=True):
    """Menu items for a comment thread (or a single comment) in a list."""
    def top(item):
        return item.get("snippet", {}).get("topLevelComment", item)

    def changed(result=None):
        if onChange:
            onChange()
        frame.reload()

    def reply(item):
        api = requireApi(frame)
        if not api:
            return
        parent = top(item)
        parentId = item.get("snippet", {}).get("parentId") or parent["id"]
        text = askText(frame, _("Your reply to {who}").format(
            who=parent.get("snippet", {}).get("authorDisplayName", "")), _("Reply"), multiline=True)
        if text and text.strip():
            runAsync(frame, lambda: api.reply(parentId, text.strip()), afterWork(frame, _("Reply sent."), changed))

    def edit(item):
        api = requireApi(frame)
        if not api:
            return
        comment_ = top(item)
        text = askText(frame, _("Comment text"), _("Edit comment"),
                       default=comment_.get("snippet", {}).get("textOriginal", ""), multiline=True)
        if text and text.strip():
            runAsync(frame, lambda: api.editComment(comment_["id"], text.strip()),
                     afterWork(frame, _("Comment changed."), changed))

    def moderate(item, status, ban=False):
        api = requireApi(frame)
        if not api:
            return
        if ban and not confirm(frame, _("Hide this comment and ban its author from commenting on your channel?")):
            return
        texts = {"published": _("Comment published."), "heldForReview": _("Comment held for review."),
                 "rejected": _("Comment hidden.")}
        runAsync(frame, lambda: api.moderate(top(item)["id"], status, ban), afterWork(frame, texts[status], changed))

    def delete(item):
        api = requireApi(frame)
        if api and confirm(frame, _("Delete this comment for ever?")):
            runAsync(frame, lambda: api.deleteComment(top(item)["id"]), afterWork(frame, _("Comment deleted."),
                                                                                  changed))

    def isOwn():
        item = frame.selectedItem()
        return bool(item) and top(item).get("snippet", {}).get("authorChannelId", {}).get("value") == myChannelId()

    def videoOf(item):
        return item.get("snippet", {}).get("videoId") or top(item).get("snippet", {}).get("videoId")

    actions = [
        Action(_("Reply..."), reply, "Ctrl+R"),
        Action(_("Edit my comment..."), edit, "Ctrl+E", enabled=isOwn),
    ]
    if ownerView:
        actions.append((_("Moderation"), [
            Action(_("Publish (approve)"), lambda item: moderate(item, "published")),
            Action(_("Hold for review"), lambda item: moderate(item, "heldForReview")),
            Action(_("Hide (reject)"), lambda item: moderate(item, "rejected")),
            Action(_("Hide and ban the author..."), lambda item: moderate(item, "rejected", True)),
        ]))
    actions += [
        Action(_("Open the video"), lambda item: openVideo(frame, videoOf(item)) if videoOf(item)
               else ui.message(_("This comment is about the channel, not a video."))),
        Action(_("Open the author's channel"), lambda item: openChannel(
            frame, top(item).get("snippet", {}).get("authorChannelId", {}).get("value"))),
        Action(_("Copy the comment text"), lambda item: copyAndSay(top(item).get("snippet", {}).get("textOriginal",
                                                                                                    ""))),
        SEPARATOR,
        Action(_("Delete my comment..."), delete, "Del", enabled=isOwn),
    ]
    return actions


# ----- windows -----

class VideoFrame(BrowserFrame):
    """One video: its details, captions and comments."""

    def __init__(self, parent, videoId_, start="details"):
        self.videoId = videoId_
        self.video = None
        details = View(_("Details"), _("Vi&deo"), self._loadDetails,
                       lambda row: f"{row[0]}: {row[1]}" if isinstance(row, tuple) else describe.video(row),
                       detail=lambda row: describe.videoDetail(self.video or {}, self._category),
                       onActivate=lambda row: self._editFromRow())
        load, more = paged(lambda token: _api().videoComments(self.videoId, token))
        captions = View(_("Captions"), _("&Captions"), lambda: _api().captions(self.videoId), describe.caption,
                        detail=lambda item: describe.caption(item) + "\n" + _("Last changed: {v}").format(
                            v=item.get("snippet", {}).get("lastUpdated", "")),
                        actions=self._captionActions(), emptyText=_("No captions. Ctrl+N adds a caption file."),
                        onActivate=lambda item: self._downloadCaption(item))
        comments = View(_("Comments"), _("Co&mments"), load, describe.comment, describe.commentDetail,
                        actions=[Action(_("Add a comment..."), lambda item: self._addComment(), "Ctrl+N",
                                        needsItem=False)] + commentActions(self, ownerView=True),
                        onActivate=lambda item: openThread(self, item),
                        moreLoader=more, emptyText=_("No comments, or comments are turned off."))
        self._commentsView = comments
        self._detailsView = details
        super().__init__(parent, _("Video {id}").format(id=videoId_), [details, captions, comments],
                         size=(1000, 720))
        details.actions = videoActions(self, withOpenParts=False)
        self._rebuildViewMenu()
        self.showStart(start)
        self.Show()

    def _category(self, categoryId):
        api = appstate.api()
        return categoryName(api, categoryId) if api else categoryId

    def showStart(self, start):
        index = {"details": 0, "captions": 1, "comments": 2}.get(start, 0)
        if self.views.index(self.view) != index:
            self.showView(index, focus=True)

    def _loadDetails(self):
        api = _api()
        self.video = api.video(self.videoId, owner=True)
        title = self.video.get("snippet", {}).get("title", self.videoId)
        wx.CallAfter(self._setTitle, title)
        sn, st, stats = self.video.get("snippet", {}), self.video.get("status", {}), self.video.get("statistics", {})
        from .flows import privacyName, utcToLocal
        from .youtubeApi import duration
        rows = [(_("Title"), sn.get("title", "")),
                (_("Visibility"), privacyName(st.get("privacyStatus", ""))),
                (_("Publish at"), utcToLocal(st.get("publishAt", "")) or _("not scheduled")),
                (_("Views"), str(stats.get("viewCount", 0))),
                (_("Likes"), str(stats.get("likeCount", 0))),
                (_("Comments"), str(stats.get("commentCount", 0))),
                (_("Length"), duration(self.video.get("contentDetails", {}).get("duration", ""))),
                (_("Category"), self._category(sn.get("categoryId", ""))),
                (_("Tags"), ", ".join(sn.get("tags") or []) or _("none")),
                (_("Made for kids"), _("yes") if st.get("madeForKids") else _("no")),
                (_("Licence"), st.get("license", "")),
                (_("Embedding allowed"), _("yes") if st.get("embeddable") else _("no")),
                (_("Language"), sn.get("defaultLanguage", "") or _("not set")),
                (_("Published"), utcToLocal(sn.get("publishedAt", ""))),
                (_("Channel"), sn.get("channelTitle", "")),
                (_("Description"), (sn.get("description", "") or _("none")).replace("\n", " ")[:300]),
                (_("Link"), watchUrl(self.videoId))]
        return rows

    def _setTitle(self, title):
        try:
            self.SetTitle(_("Video: {title}").format(title=title))
        except RuntimeError:
            pass

    def selectedItem(self):
        """In the Details view the video itself is the item of the video menu."""
        item = super().selectedItem()
        if self.view is self._detailsView:
            return self.video if item is not None or self.video else None
        return item

    def _editFromRow(self):
        if self.video and isMine(self.video):
            self.runAction(self._detailsView.actions[0])
        else:
            self.readDetails()

    # captions
    def _captionActions(self):
        def mine():
            return isMine(self.video)
        return [
            Action(_("Add a caption file..."), lambda item: self._addCaption(), "Ctrl+N", needsItem=False,
                   enabled=mine),
            Action(_("Download as SRT..."), lambda item: self._downloadCaption(item, "srt"), "Ctrl+D", enabled=mine),
            Action(_("Download as WebVTT..."), lambda item: self._downloadCaption(item, "vtt"), enabled=mine),
            Action(_("Download as plain text (SBV)..."), lambda item: self._downloadCaption(item, "sbv"),
                   enabled=mine),
            Action(_("Replace the file..."), lambda item: self._replaceCaption(item), enabled=mine),
            Action(_("Publish (no longer a draft)"), lambda item: self._draft(item, False), enabled=mine),
            Action(_("Make a draft (hide from viewers)"), lambda item: self._draft(item, True), enabled=mine),
            SEPARATOR,
            Action(_("Delete the captions..."), lambda item: self._deleteCaption(item), "Del", enabled=mine),
        ]

    def _addCaption(self):
        api = requireApi(self)
        if not api:
            return
        lang = (self.video or {}).get("snippet", {}).get("defaultLanguage", "")
        answer = askCaption(self, lang)
        if answer:
            path, language, name, draft = answer
            ui.message(_("Sending the captions..."))
            runAsync(self, lambda: api.addCaption(self.videoId, path, language, name, draft),
                     afterWork(self, _("Captions added. YouTube may need a few minutes to process them."),
                               lambda r: self.reload()))

    def _downloadCaption(self, item, fmt="srt"):
        api = requireApi(self)
        if not api:
            return
        name = (item.get("snippet", {}).get("name") or (self.video or {}).get("snippet", {}).get("title", "captions"))
        safe = "".join(c for c in f"{name}.{item['snippet'].get('language', '')}" if c not in '\\/:*?"<>|')
        with wx.FileDialog(self, _("Save the captions as"), defaultFile=f"{safe}.{fmt}",
                           wildcard=f"*.{fmt}|*.{fmt}|" + _("All files") + "|*.*",
                           defaultDir=appstate.settings.option("downloadFolder") or "",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        def work():
            data = api.downloadCaption(item["id"], fmt)
            with open(path, "wb") as stream:
                stream.write(data)
            return path
        runAsync(self, work, afterWork(self, lambda p: _("Saved {name}.").format(name=os.path.basename(p))))

    def _replaceCaption(self, item):
        api = requireApi(self)
        if not api:
            return
        with wx.FileDialog(self, _("Choose the new caption file"), style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        runAsync(self, lambda: api.replaceCaption(item["id"], path),
                 afterWork(self, _("Caption file replaced."), lambda r: self.reload()))

    def _draft(self, item, draft):
        api = requireApi(self)
        if not api:
            return
        body = {"id": item["id"], "snippet": {"isDraft": draft}}
        runAsync(self, lambda: api.request("PUT", f"{api.base}/captions", {"part": "snippet"}, body),
                 afterWork(self, _("Captions are a draft now.") if draft else _("Captions are published."),
                           lambda r: self.reload()))

    def _deleteCaption(self, item):
        api = requireApi(self)
        if api and confirm(self, _("Delete the captions {name}?").format(name=describe.caption(item))):
            runAsync(self, lambda: api.deleteCaption(item["id"]),
                     afterWork(self, _("Captions deleted."), lambda r: self.reload()))

    def _addComment(self):
        api = requireApi(self)
        if not api:
            return
        text = askText(self, _("Your comment"), _("Add a comment"), multiline=True)
        if text and text.strip():
            runAsync(self, lambda: api.addComment(self.videoId, text.strip()),
                     afterWork(self, _("Comment sent."), lambda r: self.reload()))


class PlaylistFrame(BrowserFrame):
    """The videos of one playlist, in order. Alt+Up and Alt+Down move a video."""

    def __init__(self, parent, playlistId_):
        self.playlistId = playlistId_
        self.playlist = None
        load, more = paged(self._fetch)
        videos = View(_("Videos"), _("Vi&deo"), load, describe.video, lambda item: describe.videoDetail(item),
                      onActivate=lambda item: openVideo(self, item["id"]), moreLoader=more,
                      emptyText=_("This playlist is empty. Ctrl+N adds a video."))
        super().__init__(parent, _("Playlist {id}").format(id=playlistId_), [videos], extraMenus=[
            (_("&Playlist"), [
                Action(_("Edit the playlist..."), lambda item: self._edit(), "Ctrl+Shift+E", needsItem=False,
                       enabled=self._mine),
                Action(_("Play all in the browser"), lambda item: openInBrowser(
                    f"https://www.youtube.com/playlist?list={self.playlistId}"), needsItem=False),
                Action(_("Copy the playlist link"), lambda item: copyAndSay(
                    f"https://www.youtube.com/playlist?list={self.playlistId}"), needsItem=False),
                Action(_("Open the channel"), lambda item: openChannel(
                    self, (self.playlist or {}).get("snippet", {}).get("channelId")), needsItem=False),
                SEPARATOR,
                Action(_("Delete the playlist..."), lambda item: self._delete(), needsItem=False, enabled=self._mine),
            ])], size=(1000, 720))
        videos.actions = [
            Action(_("Add a video by link..."), lambda item: self._addByLink(), "Ctrl+N", needsItem=False,
                   enabled=self._mine),
            Action(_("Add from my videos..."), lambda item: self._addMine(), "Ctrl+Shift+N", needsItem=False,
                   enabled=self._mine),
            Action(_("Move up"), lambda item: self._move(item, -1), "Alt+Up", enabled=self._mine),
            Action(_("Move down"), lambda item: self._move(item, 1), "Alt+Down", enabled=self._mine),
            Action(_("Move to position..."), lambda item: self._moveTo(item), "Ctrl+M", enabled=self._mine),
            Action(_("Remove from the playlist"), lambda item: self._remove(item), "Ctrl+Del", enabled=self._mine),
            SEPARATOR,
        ] + [a for a in videoActions(self) if a is SEPARATOR or isinstance(a, tuple) or a.key != "Del"]
        self._rebuildViewMenu()
        self.Show()

    def _fetch(self, token):
        api = _api()
        if self.playlist is None:
            self.playlist = api.playlist(self.playlistId)
            wx.CallAfter(self._retitle)
        return api.playlistVideos(self.playlistId, token)

    def _retitle(self):
        try:
            self.SetTitle(_("Playlist: {title}").format(title=self.playlist.get("snippet", {}).get("title", "")))
        except RuntimeError:
            pass

    def _mine(self):
        return isMine(self.playlist)

    def _edit(self):
        api = requireApi(self)
        if not api or not self.playlist:
            return
        details = editPlaylist(self, self.playlist)
        if details:
            def saved(result):
                self.playlist = result or self.playlist
                self._retitle()
            runAsync(self, lambda: api.updatePlaylist(self.playlist, *details),
                     afterWork(self, _("Playlist saved."), saved))

    def _delete(self):
        api = requireApi(self)
        if api and confirm(self, _("Delete this playlist? The videos themselves are not deleted.")):
            runAsync(self, lambda: api.deletePlaylist(self.playlistId),
                     afterWork(self, _("Playlist deleted."), lambda r: self.Close()))

    def _addByLink(self):
        api = requireApi(self)
        if not api:
            return
        text = askText(self, _("Links or IDs of the videos (one per line)"), _("Add videos"), multiline=True)
        ids = [parseVideoId(line) for line in (text or "").splitlines()]
        ids = [i for i in ids if i]
        if not ids:
            return

        def work():
            for vid in ids:
                api.addToPlaylist(self.playlistId, vid)
            return len(ids)
        runAsync(self, work, afterWork(self, lambda n: _("{n} added.").format(n=n), lambda r: self.reload()))

    def _addMine(self):
        api = requireApi(self)
        if not api:
            return

        def loaded(videos, error):
            if error:
                showError(self, error)
                return
            names = [describe.video(v) for v in videos]
            with wx.MultiChoiceDialog(self, _("Tick the videos to add (Space ticks)"), _("Add from my videos"),
                                      names) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                chosen = [videos[i]["id"] for i in dlg.GetSelections()]
            if not chosen:
                return

            def work():
                for vid in chosen:
                    api.addToPlaylist(self.playlistId, vid)
                return len(chosen)
            runAsync(self, work, afterWork(self, lambda n: _("{n} added.").format(n=n), lambda r: self.reload()))

        def fetch():
            channel = api.myChannel()
            uploads = api.uploadsPlaylist(channel)
            videos, token = api.playlistVideos(uploads)
            while token and len(videos) < 500:
                more, token = api.playlistVideos(uploads, token)
                videos += more
            return videos
        runAsync(self, fetch, loaded)

    def _move(self, item, step):
        position = item["playlistItem"]["snippet"].get("position", 0) + step
        if position < 0 or position >= len(self.view.items) and step > 0:
            ui.message(_("Already at the top.") if step < 0 else _("Already at the bottom."))
            return
        self._moveItem(item, position)

    def _moveTo(self, item):
        answer = askText(self, _("New position (1 to {n})").format(n=len(self.view.items)), _("Move to position"))
        if answer and answer.strip().isdigit():
            self._moveItem(item, max(0, int(answer.strip()) - 1))

    def _moveItem(self, item, position):
        api = requireApi(self)
        if not api:
            return

        def moved(result):
            items = self.view.items
            items.remove(item)
            items.insert(min(position, len(items)), item)
            for index, entry in enumerate(items):
                entry["playlistItem"]["snippet"]["position"] = index
            self._fill(keep=True)
            ui.message(_("Position {n}.").format(n=position + 1))
        runAsync(self, lambda: api.movePlaylistItem(item["playlistItem"], position), afterWork(self, "", moved))

    def _remove(self, item):
        api = requireApi(self)
        if not api:
            return

        def removed(result):
            if item in self.view.items:
                self.view.items.remove(item)
            self._fill(keep=True)
            self._setStatus()
        runAsync(self, lambda: api.removePlaylistItem(item["playlistItem"]["id"]),
                 afterWork(self, _("Removed from the playlist."), removed))


class ChannelFrame(BrowserFrame):
    """Someone's channel: videos, playlists, about."""

    def __init__(self, parent, channelId):
        self.channelId = channelId
        self.channel = None
        load, more = paged(self._fetchVideos)
        loadP, moreP = paged(lambda token: _api().channelPlaylists(self.channelId, token))
        videos = View(_("Videos"), _("Vi&deo"), load, describe.video, describe.videoDetail,
                      onActivate=lambda item: openVideo(self, item["id"]), moreLoader=more)
        playlists = View(_("Playlists"), _("&Playlist"), loadP, describe.playlist, describe.playlistDetail,
                         onActivate=lambda item: openPlaylist(self, item), moreLoader=moreP,
                         actions=[Action(_("Open in the browser"), lambda item: openInBrowser(
                             f"https://www.youtube.com/playlist?list={item['id']}"), "Ctrl+Shift+B"),
                             Action(_("Copy the link"), lambda item: copyAndSay(
                                 f"https://www.youtube.com/playlist?list={item['id']}"), "Ctrl+Shift+L")])
        about = View(_("About"), _("&About"), lambda: [self._loadChannel()], describe.channel,
                     describe.channelDetail)
        super().__init__(parent, _("Channel {id}").format(id=channelId), [videos, playlists, about], extraMenus=[
            (_("&Channel"), [
                Action(_("Subscribe"), lambda item: self._subscribe(), needsItem=False),
                Action(_("Unsubscribe..."), lambda item: self._unsubscribe(), needsItem=False),
                Action(_("Search in this channel..."), lambda item: self._search(), "Ctrl+K", needsItem=False),
                Action(_("Open the channel in the browser"), lambda item: openInBrowser(
                    f"https://www.youtube.com/channel/{self.channelId}"), needsItem=False),
                Action(_("Copy the channel link"), lambda item: copyAndSay(
                    f"https://www.youtube.com/channel/{self.channelId}"), needsItem=False),
            ])], size=(1000, 720))
        videos.actions = videoActions(self)
        self._rebuildViewMenu()
        self.Show()

    def _loadChannel(self):
        if self.channel is None:
            self.channel = _api().channel(self.channelId)
            wx.CallAfter(self._retitle)
        return self.channel

    def _retitle(self):
        try:
            self.SetTitle(_("Channel: {name}").format(name=self.channel.get("snippet", {}).get("title", "")))
        except RuntimeError:
            pass

    def _fetchVideos(self, token):
        api = _api()
        uploads = api.uploadsPlaylist(self._loadChannel())
        return api.playlistVideos(uploads, token) if uploads else ([], None)

    def _subscribe(self):
        api = requireApi(self)
        if api:
            runAsync(self, lambda: api.subscribe(self.channelId), afterWork(self, _("Subscribed.")))

    def _unsubscribe(self):
        api = requireApi(self)
        if not api or not confirm(self, _("Unsubscribe from this channel?")):
            return

        def work():
            subscription = api.subscriptionTo(self.channelId)
            if subscription is None:
                return False
            api.unsubscribe(subscription["id"])
            return True
        runAsync(self, work, afterWork(self, lambda done: _("Unsubscribed.") if done else
                                       _("You are not subscribed to this channel.")))

    def _search(self):
        text = askText(self, _("Search the videos of this channel for"), _("Search in this channel"))
        if text and text.strip():
            from .mainframe import mainWindow
            main = mainWindow()
            if main:
                main.search(text.strip(), channelId=self.channelId)


class ThreadFrame(BrowserFrame):
    """A comment and its replies."""

    def __init__(self, parent, thread, onChange=None):
        self.thread = thread
        top = thread.get("snippet", {}).get("topLevelComment", thread)
        self.topId = top["id"]
        view = View(_("Comment and replies"), _("Co&mment"), self._load, describe.comment, describe.commentDetail)
        who = top.get("snippet", {}).get("authorDisplayName", "")
        super().__init__(parent, _("Comment from {who}").format(who=who), [view], size=(900, 650))
        view.actions = commentActions(self, onChange, ownerView=True)
        self._rebuildViewMenu()
        self.Show()

    def _load(self):
        api = _api()
        return [self.thread] + api.replies(self.topId)
