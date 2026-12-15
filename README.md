# YouTube Explorer

A portable Windows program to manage a YouTube channel with menus and lists, made for screen reader users
(NVDA, JAWS). Licence: GNU GPL version 3.

## What it does

- **My videos**: edit title, description, tags, category, visibility, scheduled publishing, made for kids,
  licence, languages; set thumbnails; delete; copy links and embed code.
- **Uploads**: upload one or many videos in the background with all details, thumbnail, captions and playlist.
  A broken upload continues where it stopped (also after closing the program).
- **Playlists**: make, edit, delete; add, remove and reorder videos (Alt+Up, Alt+Down).
- **Captions**: add, replace, download (SRT, WebVTT, SBV), publish or keep as draft, delete.
- **Comments**: read, reply, edit, delete; publish, hold, hide, ban; held-for-review and spam lists; search.
- **Subscriptions, subscribers, liked videos, search** (videos, channels, playlists), other channels.
- **Live streams**: schedule, stream key, test, go live, end.
- **Reports**: views, watch time, top videos, day by day, countries, traffic sources, devices, age and gender.
- **Channel**: description, keywords, country, language, trailer. Several channels (Account, Switch channel).

## Signing in

Account, Sign in (Ctrl+Shift+I). The browser opens Google's page; choose your channel and allow access.

YouTube needs a Google "client". Everyone makes their own, once, free, in about five minutes (the program
comes without one, so your daily quota is only yours): Account, Set up the Google client, Guided setup. It
opens each Google Cloud page and says what to press. At the last step press Download JSON: the program finds
the file in Downloads by itself. A `client_secret...json` already in Downloads is also found at sign-in.

The Google app stays in **Testing** with your own address as a test user: no logo, domain or Google
check is needed. Google then asks for a new sign-in every 7 days; the program offers it with one Yes.
Google says the app is not verified: choose Continue, it is your own client.

## Daily quota

10,000 units a day: a list costs 1, a change 50, captions 400, a search 100, a video upload 1600.

## Language

The program speaks English or Kannada (ಕನ್ನಡ): Tools, Settings, Program language, then start the program
again. "Windows language" picks Kannada when Windows itself is in Kannada.

To change or add a translation, edit `locale/<language code>/LC_MESSAGES/ytexplorer.po` (start from
`locale/ytexplorer.pot`) and run `python tools/translations.py`: it updates the template, adds new texts to
every translation and makes the `.mo` files the program reads. Keep every `{name}` of a text as it is.

## Run and build

- From source: `run_from_source.bat` (Python 3.10 or later with `pip install -r requirements.txt`).
- Tests: `run_tests.bat`.
- Portable program: `build_exe.bat` makes `dist\YouTubeExplorer`. Installer: `build_installer.cmd` (NSIS 3).

Settings and the upload queue are kept in the `data` folder next to the program. Sign-ins are kept in Windows
Credential Manager, never in a file.
