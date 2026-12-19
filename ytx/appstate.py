# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""State of the running program: data folder, settings, Google client, signed-in channels, upload queue.

Portable: data is kept in a "data" folder next to the program; %APPDATA%\\YouTubeExplorer when that folder
cannot be written. Refresh tokens are never kept in files: they live in Windows Credential Manager.
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

from . import oauth
from .credstore import TokenStore
from .youtubeApi import YouTubeApi

dataDir = None
settings = None
tokens = None
_sessions = {}
signInHandler = None  # set by the main window: signInHandler(parent)

DEFAULTS = {
    "language": "auto",
    "accounts": [],            # [{"id": channel id, "title": channel name, "email": ""}]
    "active": "",              # channel id
    "client": {},              # {"client_id", "client_secret"} of the person's own Google OAuth client
    "region": "IN",
    "defaultPrivacy": "private",
    "defaultCategory": "22",
    "defaultLanguage": "",
    "notifySubscribers": True,
    "madeForKids": False,
    "downloadFolder": "",
    "descriptionFooter": "",
    "speakProgress": True,
}


def programDir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _writable(folder):
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def chooseDataDir(override=None):
    if override:
        return Path(override)
    portable = programDir() / "data"
    if _writable(portable):
        return portable
    return Path(os.environ.get("APPDATA") or Path.home()) / "YouTubeExplorer"


class Settings(dict):
    def __init__(self, folder):
        super().__init__(DEFAULTS)
        self.path = Path(folder) / "settings.json"
        self._lock = threading.Lock()
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                self.update(stored)
        except (OSError, ValueError):
            pass

    def option(self, key):
        return self.get(key, DEFAULTS.get(key))

    def save(self):
        with self._lock:
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(self.path)

    def set(self, key, value):
        self[key] = value
        self.save()


def init(dataFolder=None, credentialBackend=None):
    global dataDir, settings, tokens
    dataDir = chooseDataDir(dataFolder)
    dataDir.mkdir(parents=True, exist_ok=True)
    settings = Settings(dataDir)
    tokens = TokenStore(credentialBackend)
    _sessions.clear()


# ----- Google client and sign-in -----

def client():
    """The person's own Google client (Account, Set up the Google client). The program ships none."""
    value = settings.option("client") or {}
    return value if value.get("client_id") else None


def setClient(value):
    settings.set("client", value)


class Session:
    """The access key of one channel; refreshed from its refresh token when it runs out."""

    def __init__(self, clientInfo, refreshToken, accessToken="", expiresAt=0.0):
        self.client, self.refreshToken = clientInfo, refreshToken
        self._access, self._expires = accessToken, expiresAt
        self._lock = threading.Lock()

    def accessToken(self):
        with self._lock:
            if not self._access or time.time() >= self._expires:
                answer = oauth.refresh(self.client, self.refreshToken)
                self._access, self._expires = answer["access_token"], answer["expires_at"]
            return self._access

    def forceRefresh(self):
        with self._lock:
            self._access, self._expires = "", 0.0


def accounts():
    return list(settings.option("accounts") or [])


def activeAccount():
    active = settings.option("active")
    return next((a for a in accounts() if a.get("id") == active), None)


def addAccount(channel, tokensAnswer):
    """After a sign-in: remember the channel, keep its refresh token, make it active."""
    channelId = channel["id"]
    refreshToken = tokensAnswer.get("refresh_token") or tokens.load(channelId)
    if not refreshToken:
        raise oauth.OAuthError(_("Google sent no refresh key. Remove YouTube Explorer from your Google "
                                 "account's third-party access and sign in again."))
    tokens.save(channelId, refreshToken)
    entry = {"id": channelId, "title": channel.get("snippet", {}).get("title", channelId)}
    rest = [a for a in accounts() if a.get("id") != channelId]
    settings["accounts"] = rest + [entry]
    settings["active"] = channelId
    settings.save()
    _sessions[channelId] = Session(client(), refreshToken, tokensAnswer.get("access_token", ""),
                                   tokensAnswer.get("expires_at", 0))
    return entry


def switchTo(channelId):
    settings.set("active", channelId)


def removeAccount(channelId):
    refreshToken = tokens.load(channelId)
    if refreshToken:
        oauth.revoke(refreshToken)
    tokens.delete(channelId)
    _sessions.pop(channelId, None)
    settings["accounts"] = [a for a in accounts() if a.get("id") != channelId]
    if settings.get("active") == channelId:
        settings["active"] = settings["accounts"][0]["id"] if settings["accounts"] else ""
    settings.save()


apiFactory = YouTubeApi


def api():
    """The YouTube client of the active channel, or None when nobody is signed in."""
    account = activeAccount()
    info = client()
    if not account or not info:
        return None
    session = _sessions.get(account["id"])
    if session is None:
        refreshToken = tokens.load(account["id"])
        if not refreshToken:
            return None
        session = _sessions[account["id"]] = Session(info, refreshToken)
    result = apiFactory(session)
    result.myChannelId = account["id"]
    return result


# ----- upload queue (data\uploads.json), so a broken upload can go on later -----

def queuePath():
    return dataDir / "uploads.json"


def loadQueue():
    try:
        items = json.loads(queuePath().read_text(encoding="utf-8"))
        return items if isinstance(items, list) else []
    except (OSError, ValueError):
        return []


_queueLock = threading.Lock()


def saveQueue(items):
    # the window and the upload thread both save; one at a time, or the two writes break each other
    with _queueLock:
        text = json.dumps(list(items), ensure_ascii=False, indent=2)
        temp = queuePath().with_suffix(".tmp")
        temp.write_text(text, encoding="utf-8")
        temp.replace(queuePath())
