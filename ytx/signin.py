# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Google client setup and sign-in windows."""

import threading

import ui
import wx

from . import appstate, oauth
from .common import clipboardText, copyAndSay, logError
from .forms import FormDialog, confirm, showError, showInfo
from .youtubeApi import YouTubeApi

DOWNLOAD_PATTERN = "client_secret*.json"


def _downloadFolders():
    from pathlib import Path
    folders = [Path.home() / "Downloads", Path.home() / "Desktop"]
    extra = appstate.settings.option("downloadFolder")
    if extra:
        folders.insert(0, Path(extra))
    return [f for f in folders if f.is_dir()]


def findDownloadedClient(since=0.0):
    """The newest client_secret*.json in Downloads (or Desktop) changed after since: (path, info) or None."""
    found = []
    for folder in _downloadFolders():
        for path in folder.glob(DOWNLOAD_PATTERN):
            try:
                if path.stat().st_mtime >= since:
                    found.append((path.stat().st_mtime, path))
            except OSError:
                continue
    for _when, path in sorted(found, reverse=True):
        try:
            return path, oauth.parseClientFile(path.read_text(encoding="utf-8-sig"))
        except (OSError, oauth.OAuthError):
            continue
    return None


def _clipboardClient():
    text = clipboardText()
    if "apps.googleusercontent.com" not in text:
        return None
    try:
        return oauth.parseClientFile(text)
    except oauth.OAuthError:
        return None


GUIDE = (
    (_("Sign in to Google Cloud"), "https://console.cloud.google.com/",
     _("Open the page and sign in with the Google account of your YouTube channel. If Google asks you to accept "
       "its terms, accept them. Then come back here and choose Next.")),
    (_("Make a project"), "https://console.cloud.google.com/projectcreate",
     _("Open the page. In Project name type YouTube Explorer, then press Create. Wait a few seconds until the "
       "project is made. Then choose Next here.")),
    (_("Turn on the YouTube Data API"), "https://console.cloud.google.com/apis/library/youtube.googleapis.com",
     _("Open the page. Check that your new project is the selected one at the top, then press Enable. "
       "Then choose Next here.")),
    (_("Turn on the YouTube Analytics API"),
     "https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com",
     _("Open the page and press Enable (needed only for Reports). Then choose Next here.")),
    (_("Describe the app"), "https://console.cloud.google.com/auth/overview/create",
     _("Open the page and press Get started if it is there. App name: YouTube Explorer. User support e-mail: "
       "your address. Next. Audience: External. Next. Contact e-mail: your address. Next. Tick the agreement, "
       "Continue, Create. Leave logo, home page and domains empty: they are not needed. "
       "Then choose Next here.")),
    (_("Add yourself as a test user"), "https://console.cloud.google.com/auth/audience",
     _("Open the page. The app stays in Testing; do NOT press Publish app (that needs a logo, a domain and "
       "Google's checks). Under Test users press Add users, type the Gmail address of your channel, Save. "
       "In Testing, Google asks you to sign in again every 7 days; YouTube Explorer then offers it with one "
       "Yes. Then choose Next here.")),
    (_("Make the client and download it"), "https://console.cloud.google.com/auth/clients/create",
     _("Open the page. Application type: Desktop app. Name: YouTube Explorer. Press Create. In the window that "
       "opens press Download JSON. YouTube Explorer finds the downloaded file by itself in your Downloads folder "
       "and takes it; this window then closes. You can also copy the file's text, or choose Pick the file.")),
)

SETUP_STEPS = "\n\n".join(f"{n}. {title}\n{url}\n{text}" for n, (title, url, text) in enumerate(GUIDE, 1))


class SetupGuide(wx.Dialog):
    """Guided setup of the person's own Google client: one step at a time, each with its Google page.

    On the last step the Downloads folder (and the clipboard) are watched for the client file, which is taken
    automatically.
    """

    def __init__(self, parent):
        super().__init__(parent, title=_("Set up the Google client"), size=(660, 430))
        self.step = 0
        self.info = None
        self._since = __import__("time").time() - 5
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._heading = wx.StaticText(self, label="")
        sizer.Add(self._heading, 0, wx.ALL, 8)
        self._text = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 220))
        sizer.Add(self._text, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self._open = wx.Button(self, label=_("&Open the page"))
        self._back = wx.Button(self, label=_("&Back"))
        self._next = wx.Button(self, label=_("&Next"))
        self._pick = wx.Button(self, label=_("&Pick the file..."))
        cancel = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))
        for button in (self._open, self._back, self._next, self._pick, cancel):
            row.Add(button, 0, wx.RIGHT, 6)
        sizer.Add(row, 0, wx.ALL, 8)
        self.SetSizer(sizer)
        self._open.Bind(wx.EVT_BUTTON, lambda e: wx.LaunchDefaultBrowser(GUIDE[self.step][1]))
        self._back.Bind(wx.EVT_BUTTON, lambda e: self._show(self.step - 1))
        self._next.Bind(wx.EVT_BUTTON, lambda e: self._show(self.step + 1))
        self._pick.Bind(wx.EVT_BUTTON, lambda e: self._pickFile())
        self.SetEscapeId(wx.ID_CANCEL)
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self._look(), self._timer)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._onDestroy)
        self._show(0)

    def _onDestroy(self, event):
        if event.GetEventObject() is self:
            self._timer.Stop()
        event.Skip()

    def _show(self, step):
        self.step = max(0, min(step, len(GUIDE) - 1))
        title, url, text = GUIDE[self.step]
        heading = _("Step {n} of {total}: {title}").format(n=self.step + 1, total=len(GUIDE), title=title)
        self._heading.SetLabel(heading)
        self._text.SetValue(f"{text}\n\n{url}")
        last = self.step == len(GUIDE) - 1
        self._back.Enable(self.step > 0)
        self._next.Enable(not last)
        self._pick.Show(last)
        if last:
            self._timer.Start(2000)
        else:
            self._timer.Stop()
        self.Layout()
        self._open.SetFocus()
        ui.message(heading + ". " + text)

    def _look(self):
        found = findDownloadedClient(self._since)
        info = found[1] if found else _clipboardClient()
        if info:
            self._take(info)

    def _pickFile(self):
        with wx.FileDialog(self, _("Choose the client file you downloaded"),
                           wildcard=_("JSON files (*.json)|*.json|All files|*.*"),
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        try:
            with open(path, encoding="utf-8-sig") as stream:
                self._take(oauth.parseClientFile(stream.read()))
        except (OSError, oauth.OAuthError) as error:
            showError(self, str(error))

    def _take(self, info):
        self._timer.Stop()
        self.info = info
        appstate.setClient(info)
        ui.message(_("Google client found and saved."))
        self.EndModal(wx.ID_OK)


def runGuide(parent):
    with SetupGuide(parent) as dlg:
        dlg.ShowModal()
        return dlg.info is not None


def setupClient(parent):
    """Ask for the Google client: the guided setup, a downloaded file, the clipboard, or typed ID and secret."""
    choices = [_("Guided setup: opens each Google page, then finds the downloaded file (recommended)"),
               _("Import the client file (client_secret...json)..."), _("Paste the file's text from the clipboard"),
               _("Type the client ID and secret")]
    with wx.SingleChoiceDialog(parent, _("How do you want to give the Google client?"),
                               _("Set up the Google client"), choices) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return False
        choice = dlg.GetSelection()
    try:
        if choice == 0:
            return runGuide(parent)
        if choice == 1:
            with wx.FileDialog(parent, _("Choose the client file from Google Cloud Console"),
                               wildcard=_("JSON files (*.json)|*.json|All files|*.*"),
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as fileDlg:
                if fileDlg.ShowModal() != wx.ID_OK:
                    return False
                with open(fileDlg.GetPath(), encoding="utf-8-sig") as stream:
                    info = oauth.parseClientFile(stream.read())
        elif choice == 2:
            info = oauth.parseClientFile(clipboardText())
        else:
            current = appstate.client() or {}
            with FormDialog(parent, _("Google client"), [
                ("id", "text", _("Client &ID (ends with .apps.googleusercontent.com)"), current.get("client_id", "")),
                ("secret", "text", _("Client &secret"), current.get("client_secret", "")),
            ]) as form:
                if form.ShowModal() != wx.ID_OK:
                    return False
                values = form.values()
            info = oauth.parseClientFile('{"installed": {"client_id": "%s", "client_secret": "%s"}}' % (
                values["id"].strip().replace('"', ""), values["secret"].strip().replace('"', "")))
    except (oauth.OAuthError, OSError) as error:
        showError(parent, str(error))
        return False
    appstate.setClient(info)
    ui.message(_("Google client saved. Now sign in."))
    return True


def ensureClient(parent):
    """Before signing in: the own client is there, or a downloaded file is found, or the guide runs."""
    if appstate.client():
        return True
    found = findDownloadedClient()
    if found and confirm(parent, _("A Google client file was found: {name}. Use it?").format(name=found[0].name)):
        appstate.setClient(found[1])
        return True
    info = _clipboardClient()
    if info:
        appstate.setClient(info)
        ui.message(_("Google client taken from the clipboard."))
        return True
    showInfo(parent, _("YouTube Explorer needs your own free Google client, made once in about five minutes. "
                       "The guided setup opens each Google page and tells you what to press."),
             _("Sign in to YouTube"))
    return runGuide(parent)


def showSetupSteps(parent):
    from .textwin import TextFrame
    TextFrame(parent, _("Set up the Google client"), SETUP_STEPS)

class SignInDialog(wx.Dialog):
    """Opens Google's page in the browser and waits until the browser comes back. Only a Cancel button."""

    def __init__(self, parent, flow, url):
        super().__init__(parent, title=_("Sign in to YouTube"), size=(620, 360))
        self.flow, self.url = flow, url
        self.result, self.error = None, None
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label=_("&What to do")), 0, wx.LEFT | wx.TOP, 8)
        text = _("Your browser shows Google's sign-in page now. Choose the account of your channel, then the "
                 "channel, and allow access. Then come back here: this window closes by itself.\n"
                 "If the browser did not open, copy this address (Ctrl+Shift+C here) into the browser:\n{url}"
                 ).format(url=url)
        self._info = wx.TextCtrl(self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 200))
        sizer.Add(self._info, 1, wx.EXPAND | wx.ALL, 8)
        buttons = wx.StdDialogButtonSizer()
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, label=_("Cancel")))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.ALL | wx.EXPAND, 8)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CANCEL)
        self.Bind(wx.EVT_BUTTON, self._onCancel, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_CHAR_HOOK, self._onKey)
        self._info.SetFocus()
        threading.Thread(target=self._work, daemon=True).start()
        wx.CallAfter(wx.LaunchDefaultBrowser, url)

    def _onKey(self, event):
        if event.ControlDown() and event.ShiftDown() and event.GetKeyCode() in (ord("C"), ord("c")):
            copyAndSay(self.url)
            return
        event.Skip()

    def _work(self):
        try:
            tokens = self.flow.wait()
            session = appstate.Session(self.flow.client, tokens.get("refresh_token", ""),
                                       tokens["access_token"], tokens["expires_at"])
            channel = YouTubeApi(session).myChannel()
            self.result = (channel, tokens)
        except (oauth.OAuthError, OSError, Exception) as error:  # shown to the person
            self.error = str(error)
            logError(f"Sign-in failed: {error}")
        wx.CallAfter(self._finish)

    def _finish(self):
        try:
            if self.IsModal():
                self.EndModal(wx.ID_OK if self.result else wx.ID_CANCEL)
        except RuntimeError:
            pass

    def _onCancel(self, event):
        self.flow.cancel()
        event.Skip()


def signIn(parent):
    """The whole sign-in. Returns the new account entry or None."""
    if not ensureClient(parent):
        return None
    flow = oauth.LoopbackFlow(appstate.client())
    try:
        url = flow.start()
    except OSError as error:
        showError(parent, _("Could not wait for Google's answer: {err}").format(err=error))
        return None
    with SignInDialog(parent, flow, url) as dlg:
        dlg.ShowModal()
        result, error = dlg.result, dlg.error
    if not result:
        if error and not flow.cancelled:
            showError(parent, error)
        return None
    try:
        entry = appstate.addAccount(*result)
    except (oauth.OAuthError, OSError) as failure:
        showError(parent, str(failure))
        return None
    ui.message(_("Signed in as {name}.").format(name=entry["title"]))
    return entry
