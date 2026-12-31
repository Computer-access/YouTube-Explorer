# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""A read-only text window with Find (Ctrl+F, F3), Go to line (Ctrl+G), Save as (Ctrl+S) and Close (Ctrl+W)."""

import ui
import wx

from . import ctxmenu
from .common import copyAndSay
from .forms import askText, richText


class TextFrame(wx.Frame):
    def __init__(self, parent, title, text):
        super().__init__(parent, title=title, size=(900, 650))
        self._findText = ""
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(panel, label=title), 0, wx.ALL, 6)
        self._text = richText(panel, text, wx.HSCROLL | wx.TE_READONLY)
        sizer.Add(self._text, 1, wx.EXPAND | wx.ALL, 6)
        panel.SetSizer(sizer)
        bar = wx.MenuBar()
        self._menu(bar, _("&File"), [(_("Save as text file...\tCtrl+S"), self._saveAs), None,
                                     (_("&Close\tCtrl+W"), self.Close)])
        self._menu(bar, _("&Edit"), [(_("Copy all\tCtrl+Shift+C"), lambda: copyAndSay(self._text.GetValue())), None,
                                     (_("Find...\tCtrl+F"), self.findText), (_("Find next\tF3"), self.findNext),
                                     (_("Go to line...\tCtrl+G"), self.goToLine)])
        self.SetMenuBar(bar)
        ctxmenu.bind(self._text, self._textMenu)
        self.CreateStatusBar()
        self.Show()
        self._text.SetFocus()
        self._text.SetInsertionPoint(0)

    def _textMenu(self):
        """The menu of the Applications key."""
        selected = self._text.GetStringSelection()
        return [(_("Copy the selected text") + "\tCtrl+C", lambda: copyAndSay(selected), bool(selected)),
                (_("Copy all\tCtrl+Shift+C"), lambda: copyAndSay(self._text.GetValue())),
                (_("Select all") + "\tCtrl+A", self._text.SelectAll), None,
                (_("Find...\tCtrl+F"), self.findText), (_("Find next\tF3"), self.findNext),
                (_("Go to line...\tCtrl+G"), self.goToLine), None,
                (_("Save as text file...\tCtrl+S"), self._saveAs), (_("&Close\tCtrl+W"), self.Close)]

    def _menu(self, bar, title, items):
        menu = wx.Menu()
        for entry in items:
            if entry is None:
                menu.AppendSeparator()
                continue
            item = menu.Append(wx.ID_ANY, entry[0])
            self.Bind(wx.EVT_MENU, lambda e, h=entry[1]: h(), item)
        bar.Append(menu, title)

    def findText(self):
        text = askText(self, _("Text to find"), _("Find"), default=self._findText)
        if text:
            self._findText = text
            self.findNext()

    def findNext(self):
        if not self._findText:
            self.findText()
            return
        value = self._text.GetValue()
        index = value.lower().find(self._findText.lower(), self._text.GetInsertionPoint() + 1)
        if index < 0:
            index = value.lower().find(self._findText.lower())
        if index < 0:
            ui.message(_("{text} not found.").format(text=self._findText))
            return
        self._text.SetFocus()
        self._text.SetSelection(index, index + len(self._findText))
        start = value.rfind("\n", 0, index) + 1
        end = value.find("\n", index)
        ui.message(value[start:end if end >= 0 else len(value)])

    def goToLine(self):
        lines = self._text.GetNumberOfLines()
        answer = askText(self, _("Line number (1 to {n})").format(n=lines), _("Go to line"))
        if answer and answer.strip().isdigit():
            line = min(max(int(answer.strip()), 1), lines)
            self._text.SetInsertionPoint(self._text.XYToPosition(0, line - 1))
            ui.message(self._text.GetLineText(line - 1) or _("blank"))

    def _saveAs(self):
        with wx.FileDialog(self, _("Save as"), wildcard=_("Text files (*.txt)|*.txt|All files|*.*"),
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(self._text.GetValue())
        ui.message(_("Saved."))
