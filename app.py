# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Start YouTube Explorer.

Run:  python app.py            (or YouTubeExplorer.exe after build_exe.bat)
Portable: settings and the upload queue are kept in the "data" folder next to the program.
"""

import sys

import wx

from ytx import appstate, i18n


def main():
    appstate.init()
    i18n.install(appstate.settings.option("language"))
    app = wx.App(False)
    from ytx.mainframe import MainFrame  # after _() is installed
    frame = MainFrame()
    frame.Show()
    frame.Raise()
    app.MainLoop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
