# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Accessible building blocks for dialogs: forms, confirmations, messages and progress.

Every input has a visible label placed right before it, so NVDA reads the label
when the input gets focus. Ctrl+Enter accepts a form from any field, Escape cancels.
"""

import sys

import ui
import wx

_offering = [False]
_waiting = []  # things to show once the program is in front again
_state = {"watching": False, "showing": False}


def _appActive():
    app = wx.GetApp()
    try:
        return app is None or app.IsActive()
    except (AttributeError, RuntimeError):
        return True


def _owner(parent):
    """A visible window to own a message box. A box owned by a hidden window (a page the person left)
    stays hidden too, while it still blocks every window of the program."""
    try:
        top = wx.GetTopLevelParent(parent) if parent else None
        if top and not top.IsBeingDeleted() and top.IsShown():
            return parent
    except RuntimeError:  # the window is gone
        pass
    try:
        from .browser import currentPage
        page = currentPage()
        if page is not None and page.IsShown():
            return page
    except (ImportError, RuntimeError):
        pass
    return None


def whenActive(show, key=None):
    """Run show() now while the program is in front; otherwise when the person comes back to it.

    A box opened while another program is in front can stay behind it, and the program's windows are
    disabled until the hidden box is closed, so the program seems stuck. Waiting avoids that.
    The same key is waiting only once.
    """
    if _appActive() and not _state["showing"]:
        show()
        return
    if key is not None and any(k == key for k, f in _waiting):
        return
    _waiting.append((key, show))
    app = wx.GetApp()
    if app is not None and not _state["watching"]:
        _state["watching"] = True
        app.Bind(wx.EVT_ACTIVATE_APP, _onActivateApp)
    try:
        page = _owner(None)
        if page is not None:
            page.RequestUserAttention()  # the taskbar button flashes
    except RuntimeError:
        pass


def _onActivateApp(event):
    event.Skip()
    if event.GetActive() and _waiting:
        wx.CallLater(300, _showWaiting)  # after the window has the focus again


def _showWaiting():
    if _state["showing"]:
        return
    _state["showing"] = True
    try:
        while _waiting and _appActive():
            key, show = _waiting.pop(0)
            try:
                show()
            except RuntimeError:  # its window closed meanwhile
                pass
    finally:
        _state["showing"] = False


def offerSignIn(parent, message):
    """When Google rejects the sign-in: say so once and offer to sign in again right away."""
    from . import appstate
    text = str(message)
    # Translators: the words that end the messages asking to sign in again; must be the same words as there
    again = _("Sign in again")
    if ("Sign in again" not in text and again not in text) or _offering[0] or not getattr(appstate, "signInHandler",
                                                                                            None):
        return False

    def ask():
        _offering[0] = True
        try:
            owner = _owner(parent)
            if wx.MessageBox(_("Google asks you to sign in again (this happens every 7 days while your Google app is in Testing). Sign in now? It takes a few seconds in the browser."), _("YouTube Explorer"),
                             wx.YES_NO | wx.ICON_QUESTION, owner) == wx.YES:
                appstate.signInHandler(owner)
        finally:
            _offering[0] = False
    whenActive(ask, key="signIn")
    return True


def showError(parent, message):
    try:
        from .common import logError
        logError(f"Shown to the user: {message}")
    except ImportError:
        pass
    if offerSignIn(parent, message):
        return
    ui.message(message)
    whenActive(lambda: wx.MessageBox(message, _("YouTube Explorer"), wx.OK | wx.ICON_WARNING, _owner(parent)),
               key=("error", message))


def showInfo(parent, message, title=None):
    whenActive(lambda: wx.MessageBox(message, title or _("YouTube Explorer"), wx.OK | wx.ICON_INFORMATION,
                                     _owner(parent)), key=("info", message))


def confirm(parent, message):
    return wx.MessageBox(message, _("YouTube Explorer"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
                         _owner(parent)) == wx.YES



def richText(parent, value="", style=0, size=wx.DefaultSize):
    """A multiline rich text box that stays fast with Kannada, Hindi and other Indian scripts.

    Windows' rich text box looks for a font by itself for every run of Indian script ("auto font").
    With long text (a description, a comment thread) that makes it very slow, and while it works the
    program does not answer and cannot even be closed. Nirmala UI has all Indian scripts, so the box
    uses it and is told not to look for fonts. The text is set after that.
    """
    ctrl = wx.TextCtrl(parent, style=style | wx.TE_MULTILINE | wx.TE_RICH2, size=size)
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            if wx.FontEnumerator.IsValidFacename("Nirmala UI"):
                font = ctrl.GetFont()
                font.SetFaceName("Nirmala UI")
                ctrl.SetFont(font)
                send = ctypes.WinDLL("user32").SendMessageW
                send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                send.restype = ctypes.c_ssize_t
                EM_SETLANGOPTIONS, EM_GETLANGOPTIONS, IMF_AUTOFONT = 0x0478, 0x0479, 0x0002
                handle = ctrl.GetHandle()
                options = send(handle, EM_GETLANGOPTIONS, 0, 0)
                send(handle, EM_SETLANGOPTIONS, 0, options & ~IMF_AUTOFONT)
        except Exception:  # an older Windows: the box still works, only slower
            pass
    if value:
        ctrl.ChangeValue(value)
    return ctrl

def pickOne(parent, prompt, choices, selection=0):
    """Let the user choose one entry. Returns its index, or None when cancelled."""
    if not choices:
        return None
    with wx.SingleChoiceDialog(parent, prompt, _("YouTube Explorer"), list(choices)) as dlg:
        dlg.SetSelection(max(0, min(selection, len(choices) - 1)))
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.GetSelection()


def askText(parent, prompt, title, default="", multiline=False):
    """Ask for one text. Returns the text, or None when cancelled."""
    with FormDialog(parent, title, [("value", "multiline" if multiline else "text", prompt, default)]) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.values()["value"]


def chooseDownloadFolder(parent):
    """The download folder from the settings, or ask. Returns a path or None."""
    import os
    from pathlib import Path
    from . import appstate
    folder = appstate.settings.option("downloadFolder") if appstate.settings else ""
    if folder and os.path.isdir(folder):
        return folder
    with wx.DirDialog(parent, _("Choose the folder to save into"), defaultPath=str(Path.home() / "Downloads")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.GetPath()


class PathsDialog(wx.Dialog):
    """Collect several files and folders together.

    Keys: Ctrl+O adds files, Ctrl+Shift+O adds folders (several at once), Delete removes the selected entry,
    Enter starts. The same items are on the Applications-key menu of the list.
    """

    def __init__(self, parent, title, okLabel, folders=True):
        super().__init__(parent, title=title, size=(640, 460), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._folders = folders
        self._paths = []
        sizer = wx.BoxSizer(wx.VERTICAL)
        help_ = (_("Ctrl+O adds files, Ctrl+Shift+O adds folders, Delete removes the selected one, Enter starts. "
                    "The Applications key opens the same choices.") if folders
                 else _("Ctrl+O adds files, Delete removes the selected one, Enter starts."))
        sizer.Add(wx.StaticText(self, label=help_), 0, wx.ALL | wx.EXPAND, 8)
        self._label = wx.StaticText(self, label=_("&Chosen files and folders: none yet"))
        sizer.Add(self._label, 0, wx.LEFT | wx.RIGHT, 8)
        self._list = wx.ListBox(self, style=wx.LB_SINGLE | wx.WANTS_CHARS)
        sizer.Add(self._list, 1, wx.EXPAND | wx.ALL, 8)
        buttons = wx.StdDialogButtonSizer()
        self._ok = wx.Button(self, wx.ID_OK, label=okLabel)
        buttons.AddButton(self._ok)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, label=_("Cancel")))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.ALL | wx.EXPAND, 8)
        self.SetSizer(sizer)
        self._ok.Bind(wx.EVT_BUTTON, lambda e: self._finish())
        self.Bind(wx.EVT_CHAR_HOOK, self._onKey)
        self._list.Bind(wx.EVT_CONTEXT_MENU, self._onMenu)
        self.SetEscapeId(wx.ID_CANCEL)
        self._list.SetFocus()
        self.CentreOnParent()

    def _onKey(self, event):
        key = event.GetKeyCode()
        if event.ControlDown() and key in (ord("O"), ord("o")):
            if event.ShiftDown() and self._folders:
                self.addFolders()
            else:
                self.addFiles()
            return
        if key == wx.WXK_DELETE and wx.Window.FindFocus() is self._list:
            self.removeSelected()
            return
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and wx.Window.FindFocus() is self._list:
            self._finish()
            return
        event.Skip()

    def _onMenu(self, event):
        menu = wx.Menu()
        entries = [(_("Add files...\tCtrl+O"), self.addFiles)]
        if self._folders:
            entries.append((_("Add folders...\tCtrl+Shift+O"), self.addFolders))
        entries.append((_("Remove the selected entry\tDel"), self.removeSelected))
        for label, handler in entries:
            item = menu.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, lambda e, h=handler: h(), item)
        self._list.PopupMenu(menu)
        menu.Destroy()

    def _add(self, paths):
        new = [p for p in paths if p not in self._paths]
        self._paths += new
        self._refresh()
        if new:
            self._list.SetSelection(len(self._paths) - 1)
            ui.message(_("{n} added, {total} chosen.").format(n=len(new), total=len(self._paths)))

    def _refresh(self):
        import os
        self._list.Set([(_("Folder: {path}") if os.path.isdir(p) else _("File: {path}")).format(path=p)
                        for p in self._paths])
        self._label.SetLabel(_("&Chosen files and folders: {n}").format(n=len(self._paths)) if self._paths
                             else _("&Chosen files and folders: none yet"))

    def addFiles(self):
        with wx.FileDialog(self, _("Choose files"), style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self._add(dlg.GetPaths())
        self._list.SetFocus()

    def addFolders(self):
        with wx.DirDialog(self, _("Choose folders (several can be selected)"),
                          style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST | wx.DD_MULTIPLE) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self._add(dlg.GetPaths())
        self._list.SetFocus()

    def removeSelected(self):
        index = self._list.GetSelection()
        if 0 <= index < len(self._paths):
            del self._paths[index]
            self._refresh()
            if self._paths:
                self._list.SetSelection(min(index, len(self._paths) - 1))
            ui.message(_("Removed."))

    def _finish(self):
        if not self._paths:
            ui.message(_("Add files or folders first."))
            return
        self.EndModal(wx.ID_OK)

    def paths(self):
        return list(self._paths)


def choosePaths(parent, title, okLabel, folders=True):
    """Let the user collect files (and folders). Returns the list, or None when cancelled."""
    with PathsDialog(parent, title, okLabel, folders) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.paths()


def closeOnEscape(window):
    """Let Escape close a frame, the same way it closes a dialog."""
    def onKey(event):
        if event.GetKeyCode() == wx.WXK_ESCAPE and not event.HasAnyModifiers():
            window.Close()
            return
        event.Skip()
    window.Bind(wx.EVT_CHAR_HOOK, onKey)


def progressAnnouncer(prefix):
    """A progress(done, total) callback, safe to call from a worker thread; speaks every 10 percent."""
    last = [-1]

    def progress(done, total):
        if total:
            percent = int(done * 100 / total)
            if percent // 10 != last[0]:
                last[0] = percent // 10
                wx.CallAfter(ui.message, _("{what} {percent} percent").format(what=prefix, percent=percent))
    return progress


class FormDialog(wx.Dialog):
    """A dialog built from a list of fields.

    Each field is a tuple (key, kind, label, default[, choices]). Kinds:
    text, multiline, check, choice (default and value are indexes), combo (editable,
    with suggestions), checklist (default and value are lists of the checked texts),
    info (read-only text that the user can review).
    extraButtons: list of (label, callback(dialog)).
    validate(values) returns an error text to keep the dialog open, or None.
    """

    def __init__(self, parent, title, fields, okLabel=None, extraButtons=(), validate=None, size=None):
        multi = any(f[1] in ("multiline", "checklist", "info") for f in fields)
        super().__init__(parent, title=title, size=size or ((620, 560) if multi else (520, -1)),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._controls = {}
        self._kinds = {}
        self._validate = validate
        sizer = wx.BoxSizer(wx.VERTICAL)
        for field in fields:
            key, kind, label, default = field[:4]
            choices = list(field[4]) if len(field) > 4 and field[4] else []
            self._kinds[key] = kind
            if kind == "check":
                ctrl = wx.CheckBox(self, label=label)
                ctrl.SetValue(bool(default))
                sizer.Add(ctrl, 0, wx.ALL, 8)
            else:
                sizer.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
                if kind == "multiline":
                    ctrl = richText(self, default or "", size=(-1, 150))
                    proportion = 1
                elif kind == "info":
                    ctrl = richText(self, default or "", wx.TE_READONLY, size=(-1, 120))
                    proportion = 1
                elif kind == "choice":
                    ctrl = wx.Choice(self, choices=choices)
                    if choices:
                        ctrl.SetSelection(default if isinstance(default, int) and 0 <= default < len(choices) else 0)
                    proportion = 0
                elif kind == "combo":
                    ctrl = wx.ComboBox(self, value=default or "", choices=choices, style=wx.CB_DROPDOWN)
                    proportion = 0
                elif kind == "checklist":
                    ctrl = wx.CheckListBox(self, choices=choices, size=(-1, 110))
                    for index, text in enumerate(choices):
                        if text in (default or ()):
                            ctrl.Check(index)
                    proportion = 1
                else:
                    ctrl = wx.TextCtrl(self, value=default or "")
                    proportion = 0
                sizer.Add(ctrl, proportion, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
            self._controls[key] = ctrl
        if extraButtons:
            row = wx.BoxSizer(wx.HORIZONTAL)
            for label, callback in extraButtons:
                button = wx.Button(self, label=label)
                button.Bind(wx.EVT_BUTTON, lambda e, cb=callback: cb(self))
                row.Add(button, 0, wx.RIGHT, 6)
            sizer.Add(row, 0, wx.ALL, 8)
        buttons = wx.StdDialogButtonSizer()
        self._ok = wx.Button(self, wx.ID_OK, label=okLabel or _("OK"))
        self._ok.SetDefault()
        buttons.AddButton(self._ok)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, label=_("Cancel")))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.ALL | wx.EXPAND, 8)
        self.SetSizer(sizer)
        if not size and not multi:
            self.Fit()
            self.SetSize((max(self.GetSize()[0], 520), self.GetSize()[1]))
        self._ok.Bind(wx.EVT_BUTTON, self._onOk)
        self.Bind(wx.EVT_CHAR_HOOK, self._onKey)
        self.SetEscapeId(wx.ID_CANCEL)
        first = next((c for k, c in self._controls.items() if self._kinds[k] != "info"), None)
        (first or self._ok).SetFocus()
        self.CentreOnParent()

    def _onKey(self, event):
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and event.ControlDown():
            self._onOk(None)
            return
        event.Skip()

    def _onOk(self, event):
        if self._validate:
            error = self._validate(self.values())
            if error:
                showError(self, error)
                return
        self.EndModal(wx.ID_OK)

    def control(self, key):
        return self._controls[key]

    def getValue(self, key):
        ctrl, kind = self._controls[key], self._kinds[key]
        if kind == "check":
            return ctrl.GetValue()
        if kind == "choice":
            return ctrl.GetSelection()
        if kind == "checklist":
            return [ctrl.GetString(i) for i in range(ctrl.GetCount()) if ctrl.IsChecked(i)]
        return ctrl.GetValue()

    def setValue(self, key, value):
        ctrl, kind = self._controls[key], self._kinds[key]
        if kind == "check":
            ctrl.SetValue(bool(value))
        elif kind == "choice":
            ctrl.SetSelection(value)
        elif kind == "checklist":
            for i in range(ctrl.GetCount()):
                ctrl.Check(i, ctrl.GetString(i) in value)
        else:
            ctrl.SetValue(value)

    def values(self):
        return {key: self.getValue(key) for key in self._controls}


class TypeToConfirmDialog(wx.Dialog):
    """A strong confirmation: the user must type a given text, such as the repository name."""

    def __init__(self, parent, title, message, expected, okLabel):
        super().__init__(parent, title=title, size=(560, 330))
        self._expected = expected
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label=_("Warning")), 0, wx.LEFT | wx.TOP, 8)
        info = wx.TextCtrl(self, value=message, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 110))
        sizer.Add(info, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(self, label=_("&Type {text} to confirm").format(text=expected)),
                  0, wx.LEFT | wx.RIGHT, 8)
        self._entry = wx.TextCtrl(self)
        sizer.Add(self._entry, 0, wx.EXPAND | wx.ALL, 8)
        buttons = wx.StdDialogButtonSizer()
        self._ok = wx.Button(self, wx.ID_OK, label=okLabel)
        self._ok.Enable(False)
        buttons.AddButton(self._ok)
        cancel = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))
        cancel.SetDefault()
        buttons.AddButton(cancel)
        buttons.Realize()
        sizer.Add(buttons, 0, wx.ALL | wx.EXPAND, 8)
        self.SetSizer(sizer)
        self._entry.Bind(wx.EVT_TEXT, lambda e: self._ok.Enable(self._entry.GetValue().strip() == expected))
        self.SetEscapeId(wx.ID_CANCEL)
        info.SetFocus()
        self.CentreOnParent()

    def typedText(self):
        return self._entry.GetValue().strip()
