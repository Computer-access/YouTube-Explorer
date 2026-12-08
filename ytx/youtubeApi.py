# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""YouTube Data API v3, YouTube Analytics API v2 and uploads (resumable), with only the standard library.

YouTubeApi(session) where session.accessToken() gives a valid access key (refreshing it when needed).
Every call costs quota units at Google (10,000 a day by default): a list costs 1, a change 50,
a search 100, a video upload 1,600. QUOTA tells the windows what to say.
No wx here.
"""

import http.client
import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"

QUOTA = {"list": 1, "change": 50, "search": 100, "upload": 1600, "caption": 400, "thumbnail": 50}

PRIVACY = ("public", "unlisted", "private")
LICENSES = ("youtube", "creativeCommon")
CHUNK = 8 * 1024 * 1024  # a multiple of 256 KiB, as Google asks


class ApiError(Exception):
    def __init__(self, message, status=0, reason=""):
        super().__init__(message)
        self.status, self.reason = status, reason


SIGNIN_REASONS = ("authError", "invalid_grant", "unauthorized")


def _explain(status, body):
    """A readable message from Google's error answer."""
    try:
        error = json.loads(body or "{}").get("error", {})
    except ValueError:
        error = {}
    if isinstance(error, str):
        return error, error
    message = error.get("message") or ""
    reasons = [e.get("reason", "") for e in error.get("errors", []) if isinstance(e, dict)]
    reason = reasons[0] if reasons else error.get("status", "")
    if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
        return _("The daily YouTube quota of your Google project is used up. It starts again at midnight "
                 "Pacific time."), reason
    if reason == "uploadLimitExceeded":
        return _("YouTube does not accept more uploads from this channel today."), reason
    if reason in ("youtubeSignupRequired", "channelNotFound"):
        return _("This Google account has no YouTube channel yet. Make one on youtube.com first."), reason
    if status == 401:
        return _("Google no longer accepts your sign-in. Sign in again (Account menu)."), "authError"
    if status == 403 and reason in ("insufficientPermissions", "forbidden"):
        return (message or _("This is not allowed for your account.")), reason
    if status == 404:
        return (message or _("Not found. It may have been deleted.")), reason or "notFound"
    text = message or _("YouTube answered with error {status}.").format(status=status)
    return text, reason


class YouTubeApi:
    def __init__(self, session, base=API, upload=UPLOAD, analytics=ANALYTICS, opener=None):
        self.session = session
        self.base, self.uploadBase, self.analyticsBase = base, upload, analytics
        self._opener = opener or urllib.request.urlopen
        self.myChannelId = None

    # ----- plumbing -----

    def _headers(self, extra=None):
        headers = {"Authorization": f"Bearer {self.session.accessToken()}", "Accept": "application/json"}
        headers.update(extra or {})
        return headers

    def request(self, method, url, params=None, body=None, raw=None, contentType=None, retry=True):
        """JSON in, JSON out. raw: bytes to send as is (with contentType). Returns the parsed answer or {}."""
        if params:
            clean = {k: v for k, v in params.items() if v not in (None, "")}
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean, doseq=True)
        data, headers = None, {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        elif raw is not None:
            data = raw
            headers["Content-Type"] = contentType or "application/octet-stream"
        request = urllib.request.Request(url, data=data, method=method, headers=self._headers(headers))
        try:
            with self._opener(request, timeout=120) as response:
                payload = response.read()
                kind = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            text = error.read().decode("utf-8", "replace")
            if error.code == 401 and retry and hasattr(self.session, "forceRefresh"):
                self.session.forceRefresh()
                return self.request(method, url, None, body, raw, contentType, retry=False)
            message, reason = _explain(error.code, text)
            raise ApiError(message, error.code, reason)
        except urllib.error.URLError as error:
            raise ApiError(_("YouTube could not be reached: {reason}").format(reason=error.reason))
        if "json" in kind:
            return json.loads(payload.decode("utf-8") or "{}")
        return payload

    def get(self, path, **params):
        return self.request("GET", f"{self.base}/{path}", params)

    def pages(self, path, limit=50, pageToken=None, **params):
        """One page of a list: (items, nextPageToken, totalResults)."""
        params.setdefault("maxResults", min(limit, 50))
        answer = self.get(path, pageToken=pageToken, **params)
        return (answer.get("items", []), answer.get("nextPageToken"),
                answer.get("pageInfo", {}).get("totalResults"))

    def allPages(self, path, maxItems=500, **params):
        items, token = [], None
        while True:
            page, token, _total = self.pages(path, pageToken=token, **params)
            items += page
            if not token or len(items) >= maxItems:
                return items[:maxItems]

    # ----- channel -----

    def myChannel(self):
        items = self.get("channels", part="snippet,contentDetails,statistics,brandingSettings,status",
                         mine="true").get("items", [])
        if not items:
            raise ApiError(_("This Google account has no YouTube channel yet. Make one on youtube.com first."),
                           404, "channelNotFound")
        self.myChannelId = items[0]["id"]
        return items[0]

    def channel(self, channelId):
        items = self.get("channels", part="snippet,contentDetails,statistics,brandingSettings",
                         id=channelId).get("items", [])
        if not items:
            raise ApiError(_("Channel not found."), 404)
        return items[0]

    def updateChannel(self, channel, description=None, keywords=None, country=None, defaultLanguage=None,
                      trailer=None):
        """Change the channel's About fields. brandingSettings is sent whole, so nothing else is lost."""
        branding = dict(channel.get("brandingSettings") or {})
        info = dict(branding.get("channel") or {})
        for key, value in (("description", description), ("keywords", keywords), ("country", country),
                           ("defaultLanguage", defaultLanguage), ("unsubscribedTrailer", trailer)):
            if value is not None:
                if value == "":
                    info.pop(key, None)
                else:
                    info[key] = value
        branding["channel"] = info
        branding.pop("image", None)  # read-only
        branding.pop("hints", None)
        return self.request("PUT", f"{self.base}/channels", {"part": "brandingSettings"},
                            {"id": channel["id"], "brandingSettings": branding})

    # ----- videos -----

    def uploadsPlaylist(self, channel):
        return channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")

    def videosByIds(self, ids, part="snippet,status,statistics,contentDetails"):
        result = []
        ids = [i for i in ids if i]
        for start in range(0, len(ids), 50):
            result += self.get("videos", part=part, id=",".join(ids[start:start + 50])).get("items", [])
        order = {vid: index for index, vid in enumerate(ids)}
        return sorted(result, key=lambda v: order.get(v["id"], 0))

    def playlistVideos(self, playlistId, pageToken=None):
        """Videos of a playlist with full details: (videos, nextPageToken). Deleted videos are skipped."""
        items, token, _total = self.pages("playlistItems", part="snippet,contentDetails,status",
                                          playlistId=playlistId, pageToken=pageToken)
        details = {v["id"]: v for v in self.videosByIds([i["contentDetails"]["videoId"] for i in items])}
        result = []
        for item in items:
            video = details.get(item["contentDetails"]["videoId"])
            if video:
                video = dict(video)
                video["playlistItem"] = item
                result.append(video)
        return result, token

    def video(self, videoId, owner=True):
        part = "snippet,status,statistics,contentDetails,topicDetails,recordingDetails,localizations"
        if owner:
            part += ",processingDetails,suggestions,fileDetails"
        try:
            items = self.get("videos", part=part, id=videoId).get("items", [])
        except ApiError as error:
            if owner and error.status == 403:  # someone else's video: the owner-only parts are refused
                return self.video(videoId, owner=False)
            raise
        if not items:
            raise ApiError(_("Video not found. It may be private or deleted."), 404)
        return items[0]

    def updateVideo(self, video, snippet=None, status=None, recordingDate=None):
        """Change title, description, tags, category, languages, privacy, publish time, licence and so on.

        snippet and status are merged into the video's current values: YouTube clears what a part leaves out.
        """
        body = {"id": video["id"]}
        parts = []
        if snippet is not None:
            current = video.get("snippet", {})
            merged = {key: current[key] for key in ("title", "description", "tags", "categoryId",
                                                    "defaultLanguage", "defaultAudioLanguage") if key in current}
            merged.update(snippet)
            merged["title"] = (merged.get("title") or "").strip() or current.get("title", "")
            merged.setdefault("categoryId", current.get("categoryId", "22"))
            body["snippet"] = {k: v for k, v in merged.items() if v not in (None,)}
            parts.append("snippet")
        if status is not None:
            current = video.get("status", {})
            merged = {key: current[key] for key in ("privacyStatus", "embeddable", "license", "publicStatsViewable",
                                                    "publishAt", "selfDeclaredMadeForKids",
                                                    "containsSyntheticMedia") if key in current}
            merged.update(status)
            if merged.get("privacyStatus") != "private":
                merged.pop("publishAt", None)  # a publish time needs a private video
            if not merged.get("publishAt"):
                merged.pop("publishAt", None)
            body["status"] = merged
            parts.append("status")
        if recordingDate is not None:
            body["recordingDetails"] = {"recordingDate": recordingDate} if recordingDate else {}
            parts.append("recordingDetails")
        return self.request("PUT", f"{self.base}/videos", {"part": ",".join(parts)}, body)

    def deleteVideo(self, videoId):
        self.request("DELETE", f"{self.base}/videos", {"id": videoId})

    def rate(self, videoId, rating):
        """rating: like, dislike or none."""
        self.request("POST", f"{self.base}/videos/rate", {"id": videoId, "rating": rating})

    def myRating(self, videoId):
        items = self.get("videos/getRating", id=videoId).get("items", [])
        return items[0].get("rating", "none") if items else "none"

    def likedVideos(self, pageToken=None):
        items, token, _total = self.pages("videos", part="snippet,statistics,contentDetails,status",
                                          myRating="like", pageToken=pageToken)
        return items, token

    def categories(self, region="IN"):
        items = self.get("videoCategories", part="snippet", regionCode=region).get("items", [])
        return [(c["id"], c["snippet"]["title"]) for c in items if c["snippet"].get("assignable")]

    def languages(self):
        items = self.get("i18nLanguages", part="snippet").get("items", [])
        return sorted(((l["snippet"]["hl"], l["snippet"]["name"]) for l in items), key=lambda p: p[1])

    def setThumbnail(self, videoId, path):
        kind = mimetypes.guess_type(path)[0] or "image/jpeg"
        if os.path.getsize(path) > 2 * 1024 * 1024:
            raise ApiError(_("A thumbnail may be at most 2 MB."))
        with open(path, "rb") as stream:
            data = stream.read()
        return self.request("POST", f"{self.uploadBase}/thumbnails/set", {"videoId": videoId, "uploadType": "media"},
                            raw=data, contentType=kind)

    # ----- upload (resumable) -----

    def startUpload(self, path, snippet, status, notifySubscribers=True):
        """Ask Google for an upload address. Returns the address (keep it to resume after a break)."""
        size = os.path.getsize(path)
        kind = mimetypes.guess_type(path)[0] or "video/*"
        url = (f"{self.uploadBase}/videos?uploadType=resumable&part=snippet,status"
               f"&notifySubscribers={'true' if notifySubscribers else 'false'}")
        body = json.dumps({"snippet": snippet, "status": status}).encode("utf-8")
        headers = self._headers({"Content-Type": "application/json; charset=utf-8",
                                 "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": kind})
        status_, responseHeaders, text = _send("POST", url, headers, body)
        if status_ not in (200, 201):
            message, reason = _explain(status_, text)
            raise ApiError(message, status_, reason)
        location = responseHeaders.get("location")
        if not location:
            raise ApiError(_("YouTube gave no upload address."))
        return location

    def uploadedSoFar(self, location, size):
        """How many bytes Google already has (after a break). Returns (bytes, video or None)."""
        status, headers, text = _send("PUT", location, self._headers({"Content-Range": f"bytes */{size}",
                                                                      "Content-Length": "0"}), b"")
        if status in (200, 201):
            return size, json.loads(text or "{}")
        if status == 308:
            got = headers.get("range", "")
            return (int(got.split("-")[-1]) + 1 if got else 0), None
        message, reason = _explain(status, text)
        raise ApiError(message, status, reason)

    def sendFile(self, location, path, progress=None, cancelled=lambda: False, offset=0):
        """Send the file in parts from offset. progress(done, total). Returns the new video."""
        size = os.path.getsize(path)
        kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
        tries = 0
        with open(path, "rb") as stream:
            while True:
                if cancelled():
                    raise ApiError(_("Upload stopped. It can be continued later (Upload queue)."), 0, "stopped")
                stream.seek(offset)
                chunk = stream.read(CHUNK)
                last = offset + len(chunk) - 1
                headers = self._headers({"Content-Type": kind, "Content-Length": str(len(chunk)),
                                         "Content-Range": f"bytes {offset}-{last}/{size}" if chunk
                                         else f"bytes */{size}"})
                try:
                    status, responseHeaders, text = _send("PUT", location, headers, chunk)
                except (OSError, http.client.HTTPException):
                    status, responseHeaders, text = 0, {}, ""
                if status in (200, 201):
                    if progress:
                        progress(size, size)
                    return json.loads(text or "{}")
                if status == 308:
                    got = responseHeaders.get("range", "")
                    offset = int(got.split("-")[-1]) + 1 if got else 0
                    tries = 0
                    if progress:
                        progress(offset, size)
                    continue
                if status == 0 or status >= 500:
                    tries += 1
                    if tries > 6:
                        raise ApiError(_("The upload broke off. It can be continued later (Upload queue)."),
                                       status, "broken")
                    time.sleep(min(2 ** tries, 60))
                    try:
                        offset, video = self.uploadedSoFar(location, size)
                    except (ApiError, OSError, http.client.HTTPException):
                        continue
                    if video:
                        return video
                    continue
                message, reason = _explain(status, text)
                raise ApiError(message, status, reason)

    # ----- captions -----

    def captions(self, videoId):
        return self.get("captions", part="snippet", videoId=videoId).get("items", [])

    def _multipart(self, metadata, path):
        boundary = "ytx" + uuid.uuid4().hex
        with open(path, "rb") as stream:
            content = stream.read()
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode("utf-8")
                + json.dumps(metadata).encode("utf-8")
                + f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode("utf-8")
                + content + f"\r\n--{boundary}--\r\n".encode("utf-8"))
        return body, f"multipart/related; boundary={boundary}"

    def addCaption(self, videoId, path, language, name="", draft=False):
        body, kind = self._multipart({"snippet": {"videoId": videoId, "language": language, "name": name,
                                                  "isDraft": draft}}, path)
        return self.request("POST", f"{self.uploadBase}/captions", {"uploadType": "multipart", "part": "snippet"},
                            raw=body, contentType=kind)

    def replaceCaption(self, captionId, path, draft=None):
        metadata = {"id": captionId}
        if draft is not None:
            metadata["snippet"] = {"isDraft": draft}
        body, kind = self._multipart(metadata, path)
        return self.request("PUT", f"{self.uploadBase}/captions", {"uploadType": "multipart", "part": "snippet"},
                            raw=body, contentType=kind)

    def downloadCaption(self, captionId, fmt="srt"):
        data = self.request("GET", f"{self.base}/captions/{captionId}", {"tfmt": fmt})
        return data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")

    def deleteCaption(self, captionId):
        self.request("DELETE", f"{self.base}/captions", {"id": captionId})

    # ----- playlists -----

    def myPlaylists(self, pageToken=None):
        items, token, _total = self.pages("playlists", part="snippet,status,contentDetails", mine="true",
                                          pageToken=pageToken)
        return items, token

    def channelPlaylists(self, channelId, pageToken=None):
        items, token, _total = self.pages("playlists", part="snippet,status,contentDetails", channelId=channelId,
                                          pageToken=pageToken)
        return items, token

    def playlist(self, playlistId):
        items = self.get("playlists", part="snippet,status,contentDetails", id=playlistId).get("items", [])
        if not items:
            raise ApiError(_("Playlist not found."), 404)
        return items[0]

    def createPlaylist(self, title, description="", privacy="private", language=""):
        snippet = {"title": title, "description": description}
        if language:
            snippet["defaultLanguage"] = language
        return self.request("POST", f"{self.base}/playlists", {"part": "snippet,status"},
                            {"snippet": snippet, "status": {"privacyStatus": privacy}})

    def updatePlaylist(self, playlist, title, description, privacy):
        return self.request("PUT", f"{self.base}/playlists", {"part": "snippet,status"},
                            {"id": playlist["id"], "snippet": {"title": title, "description": description},
                             "status": {"privacyStatus": privacy}})

    def deletePlaylist(self, playlistId):
        self.request("DELETE", f"{self.base}/playlists", {"id": playlistId})

    def addToPlaylist(self, playlistId, videoId, position=None):
        snippet = {"playlistId": playlistId, "resourceId": {"kind": "youtube#video", "videoId": videoId}}
        if position is not None:
            snippet["position"] = position
        return self.request("POST", f"{self.base}/playlistItems", {"part": "snippet"}, {"snippet": snippet})

    def movePlaylistItem(self, item, position):
        snippet = {"playlistId": item["snippet"]["playlistId"], "resourceId": item["snippet"]["resourceId"],
                   "position": max(0, position)}
        return self.request("PUT", f"{self.base}/playlistItems", {"part": "snippet"},
                            {"id": item["id"], "snippet": snippet})

    def removePlaylistItem(self, itemId):
        self.request("DELETE", f"{self.base}/playlistItems", {"id": itemId})

    # ----- comments -----

    def channelComments(self, moderation="published", search="", pageToken=None, channelId=None):
        """Comment threads on all videos of the channel. moderation: published, heldForReview, likelySpam."""
        params = {"part": "snippet,replies", "allThreadsRelatedToChannelId": channelId or self.myChannelId,
                  "order": "time", "textFormat": "plainText", "searchTerms": search}
        if moderation != "published":
            params["moderationStatus"] = moderation
        items, token, _total = self.pages("commentThreads", pageToken=pageToken, **params)
        return items, token

    def videoComments(self, videoId, pageToken=None, order="time"):
        items, token, _total = self.pages("commentThreads", part="snippet,replies", videoId=videoId,
                                          order=order, textFormat="plainText", pageToken=pageToken)
        return items, token

    def replies(self, parentId):
        return self.allPages("comments", part="snippet", parentId=parentId, textFormat="plainText", maxItems=500)

    def addComment(self, videoId, text):
        return self.request("POST", f"{self.base}/commentThreads", {"part": "snippet"},
                            {"snippet": {"videoId": videoId, "topLevelComment": {"snippet": {"textOriginal": text}}}})

    def reply(self, parentId, text):
        return self.request("POST", f"{self.base}/comments", {"part": "snippet"},
                            {"snippet": {"parentId": parentId, "textOriginal": text}})

    def editComment(self, commentId, text):
        return self.request("PUT", f"{self.base}/comments", {"part": "snippet"},
                            {"id": commentId, "snippet": {"textOriginal": text}})

    def deleteComment(self, commentId):
        self.request("DELETE", f"{self.base}/comments", {"id": commentId})

    def moderate(self, commentIds, status, banAuthor=False):
        """status: published, heldForReview or rejected (hidden)."""
        ids = commentIds if isinstance(commentIds, (list, tuple)) else [commentIds]
        params = {"id": ",".join(ids), "moderationStatus": status}
        if banAuthor and status == "rejected":
            params["banAuthor"] = "true"
        self.request("POST", f"{self.base}/comments/setModerationStatus", params)

    # ----- subscriptions and search -----

    def subscriptions(self, pageToken=None, order="alphabetical"):
        items, token, _total = self.pages("subscriptions", part="snippet,contentDetails", mine="true", order=order,
                                          pageToken=pageToken)
        return items, token

    def subscribers(self, pageToken=None):
        """The channel's newest public subscribers."""
        items, token, _total = self.pages("subscriptions", part="subscriberSnippet", myRecentSubscribers="true",
                                          pageToken=pageToken)
        return items, token

    def subscriptionTo(self, channelId):
        items = self.get("subscriptions", part="snippet", mine="true", forChannelId=channelId).get("items", [])
        return items[0] if items else None

    def subscribe(self, channelId):
        return self.request("POST", f"{self.base}/subscriptions", {"part": "snippet"},
                            {"snippet": {"resourceId": {"kind": "youtube#channel", "channelId": channelId}}})

    def unsubscribe(self, subscriptionId):
        self.request("DELETE", f"{self.base}/subscriptions", {"id": subscriptionId})

    def search(self, query, kind="video", order="relevance", pageToken=None, channelId=None, extra=None):
        params = {"part": "snippet", "q": query, "type": kind, "order": order, "channelId": channelId,
                  "maxResults": 25, "pageToken": pageToken, "safeSearch": "none"}
        params.update(extra or {})
        answer = self.get("search", **params)
        return answer.get("items", []), answer.get("nextPageToken")

    # ----- live -----

    def broadcasts(self, status="all", pageToken=None):
        items, token, _total = self.pages("liveBroadcasts", part="snippet,status,contentDetails",
                                          broadcastStatus=status, broadcastType="all", pageToken=pageToken)
        return items, token

    def createBroadcast(self, title, startTime, privacy="private", description="", madeForKids=False,
                        autoStart=True, autoStop=True):
        return self.request("POST", f"{self.base}/liveBroadcasts", {"part": "snippet,status,contentDetails"}, {
            "snippet": {"title": title, "description": description, "scheduledStartTime": startTime},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": madeForKids},
            "contentDetails": {"enableAutoStart": autoStart, "enableAutoStop": autoStop},
        })

    def deleteBroadcast(self, broadcastId):
        self.request("DELETE", f"{self.base}/liveBroadcasts", {"id": broadcastId})

    def transition(self, broadcastId, status):
        """status: testing, live or complete."""
        return self.request("POST", f"{self.base}/liveBroadcasts/transition",
                            {"broadcastStatus": status, "id": broadcastId, "part": "status"})

    def streams(self):
        return self.get("liveStreams", part="snippet,cdn,status", mine="true", maxResults=50).get("items", [])

    def createStream(self, title):
        return self.request("POST", f"{self.base}/liveStreams", {"part": "snippet,cdn,contentDetails,status"}, {
            "snippet": {"title": title},
            "cdn": {"ingestionType": "rtmp", "resolution": "variable", "frameRate": "variable"},
            "contentDetails": {"isReusable": True},
        })

    def bind(self, broadcastId, streamId):
        return self.request("POST", f"{self.base}/liveBroadcasts/bind",
                            {"id": broadcastId, "streamId": streamId, "part": "id,contentDetails"})

    # ----- analytics -----

    def report(self, startDate, endDate, metrics, dimensions="", sort="", maxResults=None, filters=""):
        params = {"ids": "channel==MINE", "startDate": startDate, "endDate": endDate, "metrics": metrics,
                  "dimensions": dimensions, "sort": sort, "maxResults": maxResults, "filters": filters}
        answer = self.request("GET", self.analyticsBase, params)
        headers = [h["name"] for h in answer.get("columnHeaders", [])]
        return headers, answer.get("rows", []) or []


def _send(method, url, headers, body):
    """One HTTP request with http.client (uploads need 308 answers and big bodies). (status, headers, text)."""
    parts = urllib.parse.urlsplit(url)
    connection_ = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_(parts.netloc, timeout=300)
    try:
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8", "replace")
        return response.status, {k.lower(): v for k, v in response.getheaders()}, text
    finally:
        connection.close()


def videoId(text):
    """The video id from a link (watch?v=, youtu.be/, shorts/, live/, embed/) or the id itself; None if none."""
    text = (text or "").strip()
    if not text:
        return None
    if "://" not in text and "/" not in text and "?" not in text:
        import re
        return text if re.fullmatch(r"[A-Za-z0-9_-]{11}", text) else None
    parsed = urllib.parse.urlparse(text if "://" in text else "https://" + text)
    query = urllib.parse.parse_qs(parsed.query)
    if query.get("v"):
        return query["v"][0]
    pieces = [p for p in parsed.path.split("/") if p]
    if parsed.netloc.endswith("youtu.be") and pieces:
        return pieces[0]
    for marker in ("shorts", "live", "embed", "v", "video"):
        if marker in pieces and pieces.index(marker) + 1 < len(pieces):
            return pieces[pieces.index(marker) + 1]
    return None


def playlistId(text):
    text = (text or "").strip()
    query = urllib.parse.parse_qs(urllib.parse.urlparse(text).query)
    return query["list"][0] if query.get("list") else (text if text.startswith(("PL", "UU", "FL", "OL")) else None)


def duration(iso):
    """PT1H2M3S -> 1:02:03."""
    if not iso or not iso.startswith("P"):
        return ""
    number, hours, minutes, seconds, days = "", 0, 0, 0, 0
    for char in iso[1:]:
        if char.isdigit():
            number += char
        elif char in "DHMS":
            value = int(number or 0)
            number = ""
            if char == "D":
                days = value
            elif char == "H":
                hours = value
            elif char == "M":
                minutes = value
            else:
                seconds = value
    hours += days * 24
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def watchUrl(videoId_):
    return f"https://www.youtube.com/watch?v={videoId_}"


def studioUrl(videoId_):
    return f"https://studio.youtube.com/video/{videoId_}/edit"
