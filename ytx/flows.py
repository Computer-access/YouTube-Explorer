# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Forms for videos, playlists, captions and live broadcasts, and the upload queue that runs in the background."""

import datetime
import os
import threading

import ui
import wx

from . import appstate
from .common import logError
from .forms import FormDialog
from .youtubeApi import ApiError, LICENSES, PRIVACY

CATEGORIES = [("1", "Film and Animation"), ("2", "Autos and Vehicles"), ("10", "Music"), ("15", "Pets and Animals"),
              ("17", "Sports"), ("19", "Travel and Events"), ("20", "Gaming"), ("22", "People and Blogs"),
              ("23", "Comedy"), ("24", "Entertainment"), ("25", "News and Politics"), ("26", "Howto and Style"),
              ("27", "Education"), ("28", "Science and Technology"), ("29", "Nonprofits and Activism")]
LANGUAGES = ["", "en", "kn", "hi", "sa", "ta", "te", "ml", "mr", "bn", "gu", "pa", "or", "ur", "as", "ne",
             "en-IN", "en-US", "en-GB"]
VIDEO_FILES = _("Video files|*.mp4;*.mov;*.mkv;*.avi;*.wmv;*.flv;*.webm;*.mpg;*.mpeg;*.m4v;*.3gp;*.ts|All files|*.*")
CAPTION_FILES = _("Caption files|*.srt;*.vtt;*.sbv;*.sub;*.ttml;*.scc;*.txt|All files|*.*")
IMAGE_FILES = _("Images (JPEG, PNG)|*.jpg;*.jpeg;*.png|All files|*.*")


def privacyNames():
    return [_("Public"), _("Unlisted"), _("Private")]


def privacyName(value):
    return dict(zip(PRIVACY, privacyNames())).get(value, value or "")


def licenseNames():
    return [_("Standard YouTube licence"), _("Creative Commons (Attribution)")]


_categoryCache = {}


_categoryLoading = set()


def categories(api):
    """Assignable categories for the region in the settings (cached); the built-in list until they arrive.

    They are fetched in the background: asked on the UI thread (the details of every video in a list),
    a slow or missing connection made the window stop answering for up to two minutes.
    """
    region = appstate.settings.option("region") or "IN"
    if region in _categoryCache:
        return _categoryCache[region]
    if api is not None and region not in _categoryLoading:
        _categoryLoading.add(region)

        def fetch():
            try:
                _categoryCache[region] = api.categories(region) or CATEGORIES
            except Exception as error:  # ApiError, OSError: keep the built-in list, try again next time
                logError(f"Video categories not loaded: {error}")
            finally:
                _categoryLoading.discard(region)
        threading.Thread(target=fetch, daemon=True).start()
    return CATEGORIES


def categoryName(api, categoryId):
    return dict(categories(api)).get(str(categoryId), str(categoryId or ""))


# ----- times: the person types local time, YouTube wants UTC -----

def localToUtc(text):
    """'2026-12-10 18:30' (local) -> '2026-12-10T13:00:00Z'. Empty stays empty. ValueError when unreadable."""
    text = (text or "").strip()
    if not text:
        return ""
    for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            local = datetime.datetime.strptime(text, pattern)
            break
        except ValueError:
            continue
    else:
        raise ValueError(_("Write the time as year-month-day hours:minutes, for example 2026-12-31 18:30."))
    return local.astimezone().astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcToLocal(stamp):
    """'2026-12-10T13:00:00Z' -> '2026-12-10 18:30' in local time."""
    if not stamp:
        return ""
    try:
        moment = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return moment.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp


# ----- video details -----

def videoFields(api, snippet, status, forUpload=False):
    """The fields of the video form, filled from snippet and status."""
    cats = categories(api)
    catIds = [c[0] for c in cats]
    category = str(snippet.get("categoryId") or appstate.settings.option("defaultCategory") or "22")
    privacy = status.get("privacyStatus") or appstate.settings.option("defaultPrivacy") or "private"
    madeForKids = status.get("selfDeclaredMadeForKids", status.get("madeForKids",
                                                                   appstate.settings.option("madeForKids")))
    fields = [
        ("title", "text", _("&Title (up to 100 characters)"), snippet.get("title", "")),
        ("description", "multiline", _("&Description (up to 5000 characters)"), snippet.get("description", "")),
        ("tags", "text", _("Ta&gs, separated by commas"), ", ".join(snippet.get("tags") or [])),
        ("category", "choice", _("&Category"), catIds.index(category) if category in catIds else 0,
         [c[1] for c in cats]),
        ("privacy", "choice", _("&Visibility"), PRIVACY.index(privacy) if privacy in PRIVACY else 2,
         privacyNames()),
        ("publishAt", "text", _("&Publish at (local time, for example 2026-12-31 18:30; needs Private; empty: no "
                                "schedule)"), utcToLocal(status.get("publishAt", ""))),
        ("kids", "check", _("Made for &kids"), bool(madeForKids)),
        ("synthetic", "check", _("Contains realistic altered or s&ynthetic content"),
         bool(status.get("containsSyntheticMedia", False))),
        ("embeddable", "check", _("Allow &embedding on other sites"), status.get("embeddable", True)),
        ("stats", "check", _("Show the number of &likes publicly"), status.get("publicStatsViewable", True)),
        ("license", "choice", _("&Licence"), LICENSES.index(status["license"]) if status.get("license") in LICENSES
         else 0, licenseNames()),
        ("language", "combo", _("Video lan&guage (code, for example kn or en)"),
         snippet.get("defaultLanguage", appstate.settings.option("defaultLanguage") or ""), LANGUAGES),
        ("audioLanguage", "combo", _("&Audio language (code)"),
         snippet.get("defaultAudioLanguage", appstate.settings.option("defaultLanguage") or ""), LANGUAGES),
    ]
    if forUpload:
        fields.append(("notify", "check", _("&Notify subscribers"), appstate.settings.option("notifySubscribers")))
    return fields, cats


def _validateVideo(values):
    if not values["title"].strip():
        return _("The title cannot be empty.")
    if len(values["title"]) > 100:
        return _("The title is {n} characters long; YouTube allows 100.").format(n=len(values["title"]))
    if "<" in values["title"] or ">" in values["title"]:
        return _("YouTube does not allow < or > in the title.")
    if len(values["description"]) > 5000:
        return _("The description is {n} characters long; YouTube allows 5000.").format(n=len(values["description"]))
    try:
        localToUtc(values["publishAt"])
    except ValueError as error:
        return str(error)
    if values["publishAt"].strip() and values["privacy"] != 2:
        return _("A publish time works only with Private visibility: YouTube makes the video public at that time.")
    tags = [t.strip() for t in values["tags"].split(",") if t.strip()]
    if sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1) > 500:
        return _("The tags are longer than YouTube's 500 characters.")
    return None


def valuesToParts(values, cats):
    """Form values -> (snippet, status) for the API."""
    snippet = {
        "title": values["title"].strip(),
        "description": values["description"],
        "tags": [t.strip() for t in values["tags"].split(",") if t.strip()],
        "categoryId": cats[values["category"]][0] if cats else "22",
    }
    if values["language"].strip():
        snippet["defaultLanguage"] = values["language"].strip()
    if values["audioLanguage"].strip():
        snippet["defaultAudioLanguage"] = values["audioLanguage"].strip()
    status = {
        "privacyStatus": PRIVACY[values["privacy"]],
        "selfDeclaredMadeForKids": bool(values["kids"]),
        "containsSyntheticMedia": bool(values["synthetic"]),
        "embeddable": bool(values["embeddable"]),
        "publicStatsViewable": bool(values["stats"]),
        "license": LICENSES[values["license"]],
    }
    publishAt = localToUtc(values["publishAt"])
    if publishAt:
        status["publishAt"] = publishAt
    return snippet, status


def editVideo(parent, api, video):
    """The whole video form. Returns (snippet, status) or None."""
    fields, cats = videoFields(api, video.get("snippet", {}), video.get("status", {}))
    with FormDialog(parent, _("Edit video: {title}").format(title=video.get("snippet", {}).get("title", "")),
                    fields, okLabel=_("&Save"), validate=_validateVideo, size=(700, 760)) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return valuesToParts(dlg.values(), cats)


def askUpload(parent, api, paths):
    """Details for new uploads. One file: its own form; several: one form used for all (title = file name)."""
    first = os.path.splitext(os.path.basename(paths[0]))[0]
    footer = appstate.settings.option("descriptionFooter") or ""
    fields, cats = videoFields(api, {"title": first[:100], "description": footer}, {}, forUpload=True)
    if len(paths) > 1:
        fields[0] = ("title", "text", _("&Title ({name} is replaced by each file's name)"), "{name}")
    fields += [
        ("thumbnail", "text", _("T&humbnail image (optional, JPEG or PNG up to 2 MB; Ctrl+O in this field to "
                                "choose)"), ""),
        ("captions", "text", _("Caption fi&le (optional, .srt or .vtt; Ctrl+O to choose)"), ""),
        ("playlist", "text", _("Add to playlist (optional; its link or ID)"), ""),
    ]
    title = (_("Upload {name}").format(name=os.path.basename(paths[0])) if len(paths) == 1 else
             _("Upload {count} videos").format(count=len(paths)))

    def validate(values):
        check = dict(values)
        check["title"] = check["title"].replace("{name}", first)
        error = _validateVideo(check)
        if error:
            return error
        for key in ("thumbnail", "captions"):
            if values[key].strip() and not os.path.isfile(values[key].strip()):
                return _("File not found: {path}").format(path=values[key].strip())
        return None

    with FormDialog(parent, title, fields, okLabel=_("&Upload"), validate=validate, size=(720, 800)) as dlg:
        for key, wildcard in (("thumbnail", IMAGE_FILES), ("captions", CAPTION_FILES)):
            _attachBrowse(dlg, key, wildcard)
        if dlg.ShowModal() != wx.ID_OK:
            return None
        values = dlg.values()
    jobs = []
    for path in paths:
        name = os.path.splitext(os.path.basename(path))[0]
        each = dict(values)
        each["title"] = values["title"].replace("{name}", name)[:100]
        snippet, status = valuesToParts(each, cats)
        jobs.append({"path": path, "snippet": snippet, "status": status, "notify": bool(values["notify"]),
                     "thumbnail": values["thumbnail"].strip(), "captions": values["captions"].strip(),
                     "captionLanguage": values["language"].strip() or values["audioLanguage"].strip() or "en",
                     "playlist": values["playlist"].strip(), "state": "waiting", "location": "", "videoId": "",
                     "error": "", "done": 0, "size": os.path.getsize(path)})
    return jobs


def _attachBrowse(dlg, key, wildcard):
    """Ctrl+O in a path field opens a file chooser."""
    ctrl = dlg.control(key)

    def onKey(event):
        if event.ControlDown() and event.GetKeyCode() in (ord("O"), ord("o")):
            with wx.FileDialog(dlg, _("Choose a file"), wildcard=wildcard,
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as fileDlg:
                if fileDlg.ShowModal() == wx.ID_OK:
                    ctrl.SetValue(fileDlg.GetPath())
            ctrl.SetFocus()
            return
        event.Skip()
    ctrl.Bind(wx.EVT_KEY_DOWN, onKey)


def editPlaylist(parent, playlist=None):
    snippet = (playlist or {}).get("snippet", {})
    privacy = (playlist or {}).get("status", {}).get("privacyStatus", "private")
    fields = [("title", "text", _("&Title"), snippet.get("title", "")),
              ("description", "multiline", _("&Description"), snippet.get("description", "")),
              ("privacy", "choice", _("&Visibility"), PRIVACY.index(privacy) if privacy in PRIVACY else 2,
               privacyNames())]
    with FormDialog(parent, _("Edit playlist") if playlist else _("New playlist"), fields,
                    validate=lambda v: None if v["title"].strip() else _("The title cannot be empty.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        values = dlg.values()
    return values["title"].strip(), values["description"], PRIVACY[values["privacy"]]


def askCaption(parent, defaultLanguage=""):
    with wx.FileDialog(parent, _("Choose the caption file"), wildcard=CAPTION_FILES,
                       style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        path = dlg.GetPath()
    fields = [("language", "combo", _("&Language (code, for example kn, en, hi)"),
               defaultLanguage or appstate.settings.option("defaultLanguage") or "en", LANGUAGES),
              ("name", "text", _("&Name of the track (optional)"), ""),
              ("draft", "check", _("Keep as &draft (not shown to viewers)"), False)]
    with FormDialog(parent, _("Add captions"), fields,
                    validate=lambda v: None if v["language"].strip() else _("Give the language code.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        values = dlg.values()
    return path, values["language"].strip(), values["name"].strip(), values["draft"]


def askBroadcast(parent):
    start = (datetime.datetime.now() + datetime.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    fields = [("title", "text", _("&Title"), ""),
              ("description", "multiline", _("&Description"), ""),
              ("start", "text", _("&Start time (local, for example 2026-12-31 18:30)"), start),
              ("privacy", "choice", _("&Visibility"), 2, privacyNames()),
              ("kids", "check", _("Made for &kids"), bool(appstate.settings.option("madeForKids"))),
              ("autoStart", "check", _("Start &automatically when the stream begins"), True),
              ("autoStop", "check", _("Stop automatically when the stream &ends"), True)]

    def validate(values):
        if not values["title"].strip():
            return _("The title cannot be empty.")
        try:
            if not localToUtc(values["start"]):
                return _("Give the start time.")
        except ValueError as error:
            return str(error)
        return None

    with FormDialog(parent, _("Schedule a live stream"), fields, validate=validate) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        values = dlg.values()
    return dict(title=values["title"].strip(), description=values["description"],
                startTime=localToUtc(values["start"]), privacy=PRIVACY[values["privacy"]],
                madeForKids=values["kids"], autoStart=values["autoStart"], autoStop=values["autoStop"])


# ----- upload queue -----

class UploadQueue:
    """Uploads one video at a time in the background; the queue is saved so a break can be continued.

    onChange() is called (on the UI thread) whenever a job changes, so the Uploads list can refresh.
    """

    def __init__(self, onChange=None):
        self.jobs = appstate.loadQueue()
        for job in self.jobs:
            if job.get("state") == "uploading":
                job["state"] = "stopped"  # the program closed during the upload
        self.onChange = onChange
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._running = False
        self._again = False
        self.current = None

    def save(self):
        for attempt in range(3):
            try:
                appstate.saveQueue(self.jobs)
                return
            except RuntimeError:  # a job changed while it was written (the other thread): write again
                continue
            except (OSError, ValueError) as error:
                logError(f"Upload queue not saved: {error}")
                return

    def add(self, jobs):
        self.jobs += jobs
        self.save()
        self.start()

    def start(self):
        with self._lock:
            if self._running:
                # still finishing after Stop: go on with the waiting uploads instead of leaving them waiting
                self._again = self._stop.is_set()
                return
            self._running = True
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self._again = False
            self._stop.set()

    def busy(self):
        return self._running

    def _loop(self):
        while True:
            try:
                self._run()
            finally:
                with self._lock:
                    if not self._again:
                        self._running = False
                        return
                    self._again = False
                    self._stop.clear()

    def retry(self, job):
        job["state"], job["error"] = "waiting", ""
        self.save()
        self.start()

    def remove(self, job):
        if job is self.current:
            return False
        self.jobs.remove(job)
        self.save()
        return True

    def clearFinished(self):
        self.jobs = [j for j in self.jobs if j["state"] != "done"]
        self.save()

    def _changed(self):
        if self.onChange:
            wx.CallAfter(self.onChange)

    def _say(self, text):
        wx.CallAfter(ui.message, text)

    def _run(self):
        while not self._stop.is_set():
            job = next((j for j in self.jobs if j["state"] == "waiting"), None)
            if job is None:
                break
            api = appstate.api()
            if api is None:
                job["state"], job["error"] = "failed", _("Not signed in.")
                self.save()
                self._changed()
                break
            self.current = job
            job["state"] = "uploading"
            self._changed()
            try:
                self._upload(api, job)
                job["state"], job["error"] = "done", ""
                self._say(_("Uploaded: {title}").format(title=job["snippet"]["title"]))
            except ApiError as error:
                job["state"] = "stopped" if error.reason in ("stopped", "broken") else "failed"
                job["error"] = str(error)
                self._say(_("Upload of {title}: {err}").format(title=job["snippet"]["title"], err=error))
            except OSError as error:
                job["state"], job["error"] = "failed", str(error)
                self._say(_("Upload of {title}: {err}").format(title=job["snippet"]["title"], err=error))
            except Exception as error:  # never lose the queue
                job["state"], job["error"] = "failed", str(error)
                logError(f"Upload failed: {error}", withTrace=True)
                self._say(_("Upload of {title}: {err}").format(title=job["snippet"]["title"], err=error))
            finally:
                self.current = None
                self.save()
                self._changed()

    def _upload(self, api, job):
        if not os.path.isfile(job["path"]):
            raise OSError(_("The file is no longer there: {path}").format(path=job["path"]))
        offset, video = 0, None
        if job.get("location"):
            try:
                offset, video = api.uploadedSoFar(job["location"], job["size"])
            except ApiError:
                job["location"] = ""  # the old address expired (after about a week): start again
        if not job.get("location"):
            job["location"] = api.startUpload(job["path"], job["snippet"], job["status"], job.get("notify", True))
            self.save()
            offset = 0
        last = [-1]

        def progress(done, total):
            job["done"] = done
            percent = int(done * 100 / total) if total else 100
            if percent // 10 != last[0]:
                last[0] = percent // 10
                self._changed()
                if appstate.settings.option("speakProgress"):
                    self._say(_("Upload {percent} percent").format(percent=percent))
        if video is None:
            video = api.sendFile(job["location"], job["path"], progress, self._stop.is_set, offset)
        job["videoId"] = video.get("id", "")
        self.save()
        extras = []
        if job.get("thumbnail") and job["videoId"]:
            try:
                api.setThumbnail(job["videoId"], job["thumbnail"])
            except (ApiError, OSError) as error:
                extras.append(_("thumbnail: {err}").format(err=error))
        if job.get("captions") and job["videoId"]:
            try:
                api.addCaption(job["videoId"], job["captions"], job.get("captionLanguage") or "en")
            except (ApiError, OSError) as error:
                extras.append(_("captions: {err}").format(err=error))
        if job.get("playlist") and job["videoId"]:
            from .youtubeApi import playlistId
            try:
                api.addToPlaylist(playlistId(job["playlist"]) or job["playlist"], job["videoId"])
            except ApiError as error:
                extras.append(_("playlist: {err}").format(err=error))
        if extras:
            job["note"] = "; ".join(extras)


def jobState(job):
    names = {"waiting": _("waiting"), "uploading": _("uploading"), "done": _("done"), "failed": _("failed"),
             "stopped": _("stopped, can be continued")}
    text = names.get(job.get("state"), job.get("state", ""))
    if job.get("state") == "uploading" and job.get("size"):
        text += f" {int(job.get('done', 0) * 100 / job['size'])}%"
    return text
