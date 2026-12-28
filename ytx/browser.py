# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""The window every screen of the program is built on.

A window shows one list and a details box. Everything you can do is in the menu bar:
- File, Edit and View menus, and the window's own menus;
- one menu that belongs to the current view (Issue, Release, File and so on). The same
  items open with the Applications key (Shift+F10, right click) on the list. The details
  box has such a menu too: copy, read in a window, and the item's menu.
There are no buttons to tab through: Tab moves only between the list and the details.
Enter runs the view's main action, F5 refreshes, Ctrl+F filters the list.
"""

import ui
import wx

from . import ctxmenu
from .common import KNOWN_ERRORS, copyAndSay, runAsync
from .forms import askText, richText, showError


class Action:
    """A menu item. handler(item) gets the selected item (or None); returning True reloads the view.

    key: accelerator text such as "Ctrl+N" or "Del". needsItem: disabled without a selection.
    """

    def __init__(self, label, handler, key="", needsItem=True, enabled=None):
        self.label, self.handler, self.key, self.needsItem, self.enabled = label, handler, key, needsItem, enabled


SEPARATOR = None

# One window per video, playlist, channel or comment: opening it again brings the
# open window to the front instead of making a second window that downloads everything again.
_openWindows = {}


def _alive(frame):
    try:
        return bool(frame) and not frame.IsBeingDeleted()
    except RuntimeError:
        return False


def findOpen(match):
    """The open window for which match(frame) is True, or None."""
    for frame in list(_openWindows.values()):
        if _alive(frame) and match(frame):
            return frame
    return None


def showOpen(key, onExisting=None):
    """Bring the open window for key to the front and return it; None when it is not open."""
    frame = _openWindows.get(key)
    if not _alive(frame):
        _openWindows.pop(key, None)
        return None
    if onExisting:
        onExisting(frame)
    frame.bringToFront()
    return frame


def remember(key, frame):
    """Register a window that was made without openOnce (for example after a download)."""
    if frame is not None:
        _openWindows[key] = frame
    return frame


def windowKey(*parts):
    """A key for openOnce. YouTube ids are case-sensitive, so they are kept as they are."""
    return tuple(str(part) for part in parts)


def openOnce(key, create, onExisting=None):
    """Open the window for key with create(), or bring the open one to the front (onExisting(frame) can switch it
    to another view). Returns the window."""
    frame = showOpen(key, onExisting)
    if frame is not None:
        return frame
    frame = create()
    if frame is not None:
        _openWindows[key] = frame
    return frame


# ----- one window (2.8.0) -----
# The user wants one window: the main list, every repository, issue and pull request are "pages" of it. Each page is
# still its own frame, but only one is shown at a time, in the same place and size, so the taskbar and Alt+Tab show
# one YouTube Explorer window. Ctrl+Tab / Ctrl+Shift+Tab go to the next / previous page, the Window menu lists them,
# Ctrl+W closes a page and shows the one used before it.
_pages = []      # open pages in the order they were opened; the first is the main window
_recent = []     # the same pages, the most recently shown last
_current = [None]


def openPages():
    """The open pages, in the order they were opened."""
    _pages[:] = [page for page in _pages if _alive(page)]
    return list(_pages)


def currentPage():
    page = _current[0]
    return page if _alive(page) else None


def _forget(page):
    for pages in (_pages, _recent):
        while page in pages:
            pages.remove(page)
    if _current[0] is page:
        _current[0] = None


def _itemKey(item):
    """What an item is, independent of how its line reads: an id or a name."""
    if isinstance(item, dict):
        for field in ("path", "node_id", "id", "sha", "full_name", "number", "name"):
            if item.get(field) not in (None, ""):
                return (field, str(item[field]))
        return None
    return item if isinstance(item, (str, int, tuple)) else None


class View:
    """One list of things: what to load, how to say each item, its details and its menu."""

    def __init__(self, title, menuTitle, loader, describe, detail=None, actions=(), onActivate=None,
                 emptyText="", asyncDetail=False, moreLoader=None, statusText=None, autoLoad=True):
        self.title = title
        self.menuTitle = menuTitle
        self.loader = loader
        self.describe = describe
        self.detail = detail or (lambda item: describe(item))
        self.actions = list(actions)
        self.onActivate = onActivate
        self.emptyText = emptyText
        self.asyncDetail = asyncDetail
        self.moreLoader = moreLoader
        self.statusText = statusText
        self.autoLoad = autoLoad
        self.items = []
        self.loaded = False
        self.selection = 0


class BrowserFrame(wx.Frame):
    """A window with a menu bar, a list and a details box.

    views: the View objects (View menu, Ctrl+1 to Ctrl+0).
    fileMenu: Action list for the File menu (Close or Exit is added at the end).
    extraMenus: list of (title, [Action or SEPARATOR]) placed after the view's menu.
    """

    def __init__(self, parent, title, views, fileMenu=(), extraMenus=(), helpMenu=(), size=(1000, 700),
                 escapeCloses=True, exitLabel=None):
        super().__init__(parent, title=title, size=size)
        self.views = views
        self.view = None
        self._fileMenu = list(fileMenu)
        self._extraMenus = list(extraMenus)
        self._helpMenu = list(helpMenu)
        self._exitLabel = exitLabel or _("&Close\tCtrl+W")
        self._filter = ""
        self._shown = []
        self._loadSeq = 0
        self._detailSeq = 0
        self._menuHandlers = {}
        self._viewMenuIds = []

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._listLabel = wx.StaticText(panel, label="")
        sizer.Add(self._listLabel, 0, wx.LEFT | wx.TOP, 8)
        # WANTS_CHARS: without it the panel takes Enter before the list sees it.
        self._list = wx.ListBox(panel, style=wx.LB_SINGLE | wx.WANTS_CHARS)
        sizer.Add(self._list, 3, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(panel, label=_("Details")), 0, wx.LEFT, 8)
        self._text = richText(panel, style=wx.TE_READONLY)
        sizer.Add(self._text, 2, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        self.CreateStatusBar()

        self._list.Bind(wx.EVT_LISTBOX, self._onUserSelect)
        self._list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.activate())
        self._list.Bind(wx.EVT_KEY_DOWN, self._onListKey)
        self._list.Bind(wx.EVT_CONTEXT_MENU, self._onContextMenu)
        ctxmenu.bind(self._text, self._detailsMenu)
        self.Bind(wx.EVT_MENU_OPEN, self._onMenuOpen)
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self._buildMenus()
        _pages.append(self)
        self.Bind(wx.EVT_CLOSE, self._onPageClose)
        if views:
            self.showView(0)

    # ----- opening: every window is a page of one window -----

    def Show(self, show=True):
        """Every window comes to the front with the focus on its list, also when it opens after a download.
        Showing a page puts it in the place of the page shown before, which is hidden (one window)."""
        if not show:
            return super().Show(False)
        old = currentPage()
        if old is not None and old is not self:
            maximized = old.IsMaximized()
            if not maximized:
                if self.IsMaximized():
                    self.Maximize(False)
                self.SetRect(old.GetRect())
            result = super().Show(True)
            if maximized:
                self.Maximize(True)
            old.Hide()  # after the new page is shown, so the focus never leaves the program
        else:
            result = super().Show(True)
        _current[0] = self
        if self in _recent:
            _recent.remove(self)
        _recent.append(self)
        wx.CallAfter(self._bringToFront)
        return result

    def bringToFront(self):
        """An already open window that is asked for again: show it (also when minimized) with focus on its list."""
        if not self.IsShown() or currentPage() is not self:
            self.Show()
        self._bringToFront()

    def _onPageClose(self, event):
        """Ctrl+W, Alt+F4: the page closes and the page used before it comes back in its place."""
        wasCurrent = currentPage() is self
        isMain = bool(openPages()) and openPages()[0] is self  # closing the main window ends the program
        _forget(self)
        if wasCurrent and not isMain:
            back = next((page for page in reversed(_recent) if _alive(page) and page is not self), None)
            if back is not None:
                if not back.IsMaximized():
                    back.SetRect(self.GetRect())
                back.Show()
        event.Skip()

    def switchPage(self, step=1):
        """Ctrl+Tab / Ctrl+Shift+Tab: the next or previous open page, in the order they were opened."""
        pages = openPages()
        if len(pages) < 2:
            ui.message(_("Only this window is open."))
            return
        index = pages.index(self) if self in pages else 0
        pages[(index + step) % len(pages)].bringToFront()

    def _windowMenuActions(self):
        actions = [Action(_("Next window (Ctrl+Tab)"), lambda item: self.switchPage(1), needsItem=False),
                   Action(_("Previous window (Ctrl+Shift+Tab)"), lambda item: self.switchPage(-1), needsItem=False),
                   Action(_("The main window"), lambda item: openPages()[0].bringToFront(), "Alt+Home",
                          needsItem=False, enabled=lambda: bool(openPages()) and openPages()[0] is not self),
                   SEPARATOR]
        return actions

    def _fillWindowMenu(self, menu):
        """The Window menu lists the open pages; it is filled each time it opens."""
        for menuItem in list(menu.GetMenuItems()):
            self._menuHandlers.pop(menuItem.GetId(), None)
            menu.Delete(menuItem)
        self._fillMenu(menu, self._windowMenuActions())
        for number, page in enumerate(openPages(), start=1):
            label = f"&{number} {page.GetTitle()}" if number < 10 else page.GetTitle()
            item = menu.AppendCheckItem(wx.ID_ANY, label.replace("\t", " "))
            item.Check(page is self)
            self.Bind(wx.EVT_MENU, lambda e, p=page: p.bringToFront() if _alive(p) else None, item)

    def _bringToFront(self):
        try:
            if self.IsIconized():
                self.Iconize(False)
            self.Raise()
            self._list.SetFocus()
        except RuntimeError:
            pass  # closed meanwhile

    # ----- menus -----

    def _bindAction(self, menu, action):
        label = action.label + (f"\t{action.key}" if action.key else "")
        item = menu.Append(wx.ID_ANY, label)
        self._menuHandlers[item.GetId()] = action
        self.Bind(wx.EVT_MENU, lambda e, a=action: self.runAction(a), item)
        return item

    def _fillMenu(self, menu, actions):
        for action in actions:
            if action is SEPARATOR:
                menu.AppendSeparator()
            elif isinstance(action, tuple):  # (title, [actions]) is a submenu
                sub = wx.Menu()
                self._fillMenu(sub, action[1])
                menu.AppendSubMenu(sub, action[0])
            else:
                self._bindAction(menu, action)
        return menu

    def _buildMenus(self):
        bar = wx.MenuBar()
        fileMenu = self._fillMenu(wx.Menu(), self._fileMenu)
        if self._fileMenu:
            fileMenu.AppendSeparator()
        self._bindAction(fileMenu, Action(self._exitLabel.split("\t")[0], lambda item: self.Close(),
                                          key=self._exitLabel.split("\t")[1] if "\t" in self._exitLabel else "",
                                          needsItem=False))
        bar.Append(fileMenu, _("&File"))
        bar.Append(self._fillMenu(wx.Menu(), [
            Action(_("Filter the list..."), lambda item: self.askFilter(), "Ctrl+F", needsItem=False),
            Action(_("Clear the filter"), lambda item: self.setFilter(""), "Ctrl+Shift+F", needsItem=False),
            SEPARATOR,
            Action(_("Copy the selected line"), lambda item: copyAndSay(self.view.describe(item)), "Ctrl+Shift+C"),
            Action(_("Copy the details"), lambda item: copyAndSay(self._text.GetValue()), "Ctrl+Shift+D",
                   needsItem=False),
            Action(_("Read the details in a window"), lambda item: self.readDetails(), "F4", needsItem=False),
        ]), _("&Edit"))
        viewMenu = wx.Menu()
        self._viewMenuIds = []
        keys = ["Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6", "Ctrl+7", "Ctrl+8", "Ctrl+9", "Ctrl+0"]
        for index, view in enumerate(self.views):
            label = view.title + (f"\t{keys[index]}" if index < len(keys) else "")
            item = viewMenu.AppendRadioItem(wx.ID_ANY, label)
            self._viewMenuIds.append(item.GetId())
            self.Bind(wx.EVT_MENU, lambda e, i=index: self.showView(i, focus=True), item)
        if self.views:
            viewMenu.AppendSeparator()
        if len(self.views) > 1:
            # shown in the menu for reference; the keys are handled in _onCharHook (Ctrl+Tab is for windows, 2.8.0)
            self._bindAction(viewMenu, Action(_("Next part (Ctrl+Page Down)"), lambda item: self.nextView(1),
                                              needsItem=False))
            self._bindAction(viewMenu, Action(_("Previous part (Ctrl+Page Up)"), lambda item: self.nextView(-1),
                                              needsItem=False))
        self._bindAction(viewMenu, Action(_("Refresh"), lambda item: self.reload(announce=True), "F5", needsItem=False))
        self._moreAction = Action(_("Load more"), lambda item: self.loadMore(), "Ctrl+Shift+M", needsItem=False,
                                  enabled=lambda: bool(self.view and self.view.moreLoader))
        self._bindAction(viewMenu, self._moreAction)
        bar.Append(viewMenu, _("&View"))
        self._viewActionsIndex = bar.GetMenuCount()
        bar.Append(wx.Menu(), _("&Item"))  # replaced by the current view's menu
        for title, actions in self._extraMenus:
            bar.Append(self._fillMenu(wx.Menu(), actions), title)
        self._windowMenu = self._fillMenu(wx.Menu(), self._windowMenuActions())  # filled again when it opens
        bar.Append(self._windowMenu, _("&Window"))  # Alt+W as in other Windows programs
        if self._helpMenu:
            bar.Append(self._fillMenu(wx.Menu(), self._helpMenu), _("&Help"))
        self.SetMenuBar(bar)

    def _rebuildViewMenu(self):
        bar = self.GetMenuBar()
        menu = self._fillMenu(wx.Menu(), self.viewMenuActions())
        old = bar.Replace(self._viewActionsIndex, menu, self.view.menuTitle)
        if old:
            old.Destroy()

    def _onMenuOpen(self, event):
        menu = event.GetMenu()
        if not menu:
            return
        if menu is getattr(self, "_windowMenu", None):
            self._fillWindowMenu(menu)
        hasItem = self.selectedItem() is not None
        for menuItem in self._walk(menu):
            action = self._menuHandlers.get(menuItem.GetId())
            if action is not None:
                enabled = (hasItem or not action.needsItem) and (action.enabled() if action.enabled else True)
                menuItem.Enable(bool(enabled))

    def _walk(self, menu):
        for menuItem in menu.GetMenuItems():
            yield menuItem
            if menuItem.GetSubMenu():
                yield from self._walk(menuItem.GetSubMenu())

    def runAction(self, action):
        item = self.selectedItem()
        if action.needsItem and item is None:
            ui.message(_("Select an item first."))
            return
        if action.enabled and not action.enabled():
            ui.message(_("Not available here."))
            return
        try:
            again = action.handler(item)
        except KNOWN_ERRORS as error:
            showError(self, str(error))
            return
        except Exception as error:  # never fail silently
            from .common import logError
            logError(f"Unexpected {type(error).__name__} in {action.label}: {error}", withTrace=True)
            showError(self, _("Unexpected error: {err}").format(err=error))
            return
        if again:
            self.reload()

    def _openAction(self):
        return Action(_("Open (Enter)"), lambda item: self.activate())

    def viewMenuActions(self):
        """The view's menu: Open first, then the view's own actions."""
        return [self._openAction(), SEPARATOR] + list(self.view.actions)

    def contextActions(self):
        """The right-click / Applications-key menu: the view's menu plus copy and read items."""
        return self.viewMenuActions() + [
            SEPARATOR,
            Action(_("Copy the selected line"), lambda item: copyAndSay(self.view.describe(item)), "Ctrl+Shift+C"),
            Action(_("Copy the details"), lambda item: copyAndSay(self._text.GetValue()), "Ctrl+Shift+D",
                   needsItem=False),
            Action(_("Read the details in a window"), lambda item: self.readDetails(), "F4", needsItem=False),
            SEPARATOR,
            Action(_("Filter the list..."), lambda item: self.askFilter(), "Ctrl+F", needsItem=False),
            Action(_("Load more"), lambda item: self.loadMore(), "Ctrl+Shift+M", needsItem=False,
                   enabled=lambda: bool(self.view and self.view.moreLoader)),
            Action(_("Refresh"), lambda item: self.reload(announce=True), "F5", needsItem=False),
        ]

    def _onContextMenu(self, event):
        if self.view:
            ctxmenu.show(self._list, event, lambda: self._menuEntries(self.contextActions()),
                         onSelect=lambda: self._onUserSelect(None))

    def _menuEntries(self, actions):
        """Actions as the entries of a menu of the Applications key."""
        hasItem = self.selectedItem() is not None
        return [None if action is SEPARATOR else (action[0], self._menuEntries(action[1])) if isinstance(action, tuple)
                else (action.label + (f"\t{action.key}" if action.key else ""), lambda a=action: self.runAction(a),
                      (hasItem or not action.needsItem) and (action.enabled() if action.enabled else True))
                for action in actions]

    def _detailsMenu(self):
        """The menu of the details box: its text, and the menu of the item it is about."""
        selected, whole = self._text.GetStringSelection(), self._text.GetValue()
        entries = [(_("Copy the selected text") + "\tCtrl+C", lambda: copyAndSay(selected), bool(selected)),
                   (_("Copy the details") + "\tCtrl+Shift+D", lambda: copyAndSay(whole), bool(whole)),
                   (_("Select all") + "\tCtrl+A", self._text.SelectAll, bool(whole)),
                   (_("Read the details in a window") + "\tF4", self.readDetails, bool(whole))]
        if self.view and self.selectedItem() is not None:
            entries += [None, (self.view.menuTitle, self._menuEntries(self.viewMenuActions()))]
        return entries

    # ----- keys -----

    def _onListKey(self, event):
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and not event.HasAnyModifiers():
            self.activate()
            return
        event.Skip()

    def _onCharHook(self, event):
        key = event.GetKeyCode()
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and not event.HasAnyModifiers() \
                and wx.Window.FindFocus() is self._list:
            self.activate()
            return
        if key == wx.WXK_ESCAPE and not event.HasAnyModifiers() and self._filter:
            self.setFilter("")  # Escape never closes the window; Ctrl+W does
            return
        if key == wx.WXK_TAB and event.ControlDown() and not event.AltDown():
            # Ctrl+Tab / Ctrl+Shift+Tab: the next or previous open window (repository, issue...), like browser tabs
            self.switchPage(-1 if event.ShiftDown() else 1)
            return
        if key in (wx.WXK_PAGEDOWN, wx.WXK_PAGEUP, wx.WXK_NUMPAD_PAGEDOWN, wx.WXK_NUMPAD_PAGEUP) \
                and event.ControlDown() and not event.AltDown() and not event.ShiftDown() and len(self.views) > 1:
            # Ctrl+Page Down / Ctrl+Page Up: the next or previous part of this window (Changes, Commits...)
            self.nextView(-1 if key in (wx.WXK_PAGEUP, wx.WXK_NUMPAD_PAGEUP) else 1)
            return
        event.Skip()

    def nextView(self, step=1):
        index = (self.views.index(self.view) + step) % len(self.views) if self.view in self.views else 0
        self.showView(index, focus=True)
        ui.message(self.view.title)

    def activate(self):
        """Enter: open the selected item. Views without an Open action show the details in a window."""
        item = self.selectedItem()
        if item is None:
            ui.message(_("Select an item first."))
            return
        if not self.view.onActivate:
            self.readDetails()
            return
        self.runAction(Action("", self.view.onActivate))

    # ----- views and items -----

    def showView(self, index, focus=False):
        if self.view is not None:
            self.view.selection = self._list.GetSelection()
        self.view = self.views[index]
        self.GetMenuBar().Check(self._viewMenuIds[index], True)
        self._rebuildViewMenu()
        self._filter = ""
        if self.view.loaded:
            self._fill(self.view.selection)
            self._setStatus()
        elif self.view.autoLoad:
            self.reload()
        else:
            self._fill()
            self._setStatus()
        if focus:
            self._list.SetFocus()

    def showViewByTitle(self, title, focus=True):
        for index, view in enumerate(self.views):
            if view.title == title or view is title:
                self.showView(index, focus)
                return view
        return None

    def selectedItem(self):
        index = self._list.GetSelection()
        return self._shown[index] if 0 <= index < len(self._shown) else None

    def items(self):
        return list(self.view.items) if self.view else []

    def _onUserSelect(self, event):
        # only the user's own moves come here (wx sends no event for SetSelection by the program)
        self._userMoved = True
        self._showDetail()

    def reload(self, announce=False):
        view = self.view
        self._loadSeq += 1
        seq = self._loadSeq
        # The item selected when loading starts is selected again when the list is filled, unless the user moves
        # meanwhile: after Send changes the selection once jumped to the first line while the list was loading.
        current = self.selectedItem()
        startKey = _itemKey(current) if current is not None else None
        self._userMoved = False
        self._listLabel.SetLabel(f"{view.title}: " + _("loading..."))
        self.SetStatusText(_("Loading..."))

        def done(items, error):
            if seq != self._loadSeq or view is not self.view:
                view.loaded = False
                return
            if error:
                view.items, view.loaded = [], False
                self._fill()
                self._listLabel.SetLabel(f"{view.title}: {error}")
                self.SetStatusText(error)
                from .forms import offerSignIn
                if not offerSignIn(self, error):
                    ui.message(error)
                return
            view.items, view.loaded = list(items or []), True
            self._fill(keep=True, prefer=None if getattr(self, "_userMoved", False) else startKey)
            self._setStatus()
            firstTime = not getattr(view, "spoken", False)
            view.spoken = True
            if announce or (firstTime and self.IsActive()):
                # A list that fills in after a download is otherwise silent.
                ui.message(self.GetStatusBar().GetStatusText())
        runAsync(self, view.loader, done)

    def reloadView(self, view):
        """Mark another view out of date (it reloads when shown) or reload it now if it is shown."""
        view.loaded = False
        if view is self.view:
            self.reload()

    def loadMore(self):
        view = self.view
        if not view.moreLoader:
            ui.message(_("Not available here."))
            return
        count = len(view.items)
        self.SetStatusText(_("Loading..."))

        def done(items, error):
            if error:
                showError(self, error)
                return
            items = items or []
            if not items:
                ui.message(_("No more items."))
                self._setStatus()
                return
            first = len(self._shown)
            view.items.extend(items)
            self._fill(keep=False)
            self._setStatus()
            if first < len(self._shown):
                self._list.SetSelection(first)
                self._showDetail()
            self._list.SetFocus()
            ui.message(_("{count} more loaded.").format(count=len(items)))
        runAsync(self, lambda: view.moreLoader(count), done)

    def _matches(self, item):
        words = self._filter.lower().split()
        if not words:
            return True
        text = self.view.describe(item).lower()
        return all(w in text for w in words)

    def _fill(self, selection=None, keep=False, prefer=None):
        previous = self._list.GetStringSelection() if keep else ""
        # The line text can change on reload (a repository's state after sending), so find the item by what it is
        oldIndex = self._list.GetSelection() if keep else wx.NOT_FOUND
        oldShown = getattr(self, "_shown", None) or []
        oldKey = _itemKey(oldShown[oldIndex]) if 0 <= oldIndex < len(oldShown) else None
        if keep and prefer is not None:
            oldKey = prefer                      # the item selected when the reload started
        self._shown = [item for item in self.view.items if self._matches(item)]
        self._list.Set([self.view.describe(item) for item in self._shown])
        if self._shown:
            index = wx.NOT_FOUND
            if oldKey is not None:
                index = next((i for i, item in enumerate(self._shown) if _itemKey(item) == oldKey), wx.NOT_FOUND)
            if index == wx.NOT_FOUND and previous:
                index = self._list.FindString(previous)
            if index == wx.NOT_FOUND and 0 <= oldIndex < len(self._shown):
                index = oldIndex
            if index == wx.NOT_FOUND and selection is not None and 0 <= selection < len(self._shown):
                index = selection
            self._list.SetSelection(index if index != wx.NOT_FOUND else 0)
        self._showDetail()

    def _setStatus(self):
        view = self.view
        if view.statusText:
            text = view.statusText(view.items)
        elif view.items:
            text = _("{count} item(s)").format(count=len(view.items))
        else:
            text = view.emptyText or _("Nothing to show.")
        if self._filter:
            text += " " + _("(filter {words}: {count} shown)").format(words=self._filter, count=len(self._shown))
        self._listLabel.SetLabel(f"{view.title}: {text}")
        self.SetStatusText(text)

    def _showDetail(self):
        item = self.selectedItem()
        self._detailSeq += 1
        if item is None:
            self._text.SetValue("")
            return
        if not self.view.asyncDetail:
            try:
                self._text.SetValue(self.view.detail(item) or "")
            except KNOWN_ERRORS as error:
                self._text.SetValue(str(error))
            return
        seq = self._detailSeq
        self._text.SetValue(_("Loading..."))
        view = self.view

        def done(text, error):
            if seq == self._detailSeq:
                self._text.SetValue(text if text is not None else (error or ""))
        runAsync(self, lambda: view.detail(item), done)

    # ----- filter and details -----

    def askFilter(self):
        text = askText(self, _("Show only lines that contain all these words"), _("Filter the list"),
                       default=self._filter)
        if text is not None:
            self.setFilter(text.strip())

    def setFilter(self, text):
        self._filter = text
        self._fill()
        self._setStatus()
        self._list.SetFocus()
        ui.message(_("{count} shown.").format(count=len(self._shown)) if text else _("Filter cleared."))

    def readDetails(self):
        from .textwin import TextFrame
        TextFrame(self, self.view.title, self._text.GetValue())

    def detailsText(self):
        return self._text.GetValue()

    def say(self, text):
        self.SetStatusText(text)
        ui.message(text)
