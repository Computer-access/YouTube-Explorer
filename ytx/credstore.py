# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Secrets in Windows Credential Manager (never in files): the Google refresh token of each signed-in channel.

Entries: "YouTubeExplorer/refresh/<channel id>". A MemoryBackend is used by the tests and on other systems.
"""

import ctypes
import sys

TARGET = "YouTubeExplorer/refresh"


class CredentialError(Exception):
    pass


class MemoryBackend:
    def __init__(self):
        self.items = {}

    def write(self, target, secret):
        self.items[target] = secret

    def read(self, target):
        return self.items.get(target)

    def delete(self, target):
        self.items.pop(target, None)


if sys.platform == "win32":
    from ctypes import wintypes

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)), ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
        ]

    class WindowsBackend:
        CRED_TYPE_GENERIC = 1
        CRED_PERSIST_LOCAL_MACHINE = 2

        def __init__(self):
            api = ctypes.WinDLL("Advapi32.dll")
            api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
            api.CredWriteW.restype = wintypes.BOOL
            api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
            api.CredReadW.restype = wintypes.BOOL
            api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
            api.CredDeleteW.restype = wintypes.BOOL
            api.CredFree.argtypes = [ctypes.c_void_p]
            self._api = api

        def write(self, target, secret):
            blob = secret.encode("utf-16-le")
            buffer = (ctypes.c_byte * len(blob)).from_buffer_copy(blob)
            cred = _CREDENTIAL()
            cred.Type = self.CRED_TYPE_GENERIC
            cred.TargetName = target
            cred.CredentialBlobSize = len(blob)
            cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
            cred.Persist = self.CRED_PERSIST_LOCAL_MACHINE
            cred.UserName = "token"
            if not self._api.CredWriteW(ctypes.byref(cred), 0):
                raise CredentialError("The sign-in could not be saved to Windows Credential Manager.")

        def read(self, target):
            pointer = ctypes.POINTER(_CREDENTIAL)()
            if not self._api.CredReadW(target, self.CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
                return None
            try:
                cred = pointer.contents
                return ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize).decode("utf-16-le")
            finally:
                self._api.CredFree(pointer)

        def delete(self, target):
            self._api.CredDeleteW(target, self.CRED_TYPE_GENERIC, 0)


def defaultBackend():
    if sys.platform == "win32":
        try:
            return WindowsBackend()
        except OSError:
            pass
    return MemoryBackend()


class TokenStore:
    """Refresh tokens by channel id."""

    def __init__(self, backend=None):
        self.backend = backend or defaultBackend()

    def save(self, channelId, refreshToken):
        self.backend.write(f"{TARGET}/{channelId}", refreshToken)

    def load(self, channelId):
        return self.backend.read(f"{TARGET}/{channelId}") if channelId else None

    def delete(self, channelId):
        self.backend.delete(f"{TARGET}/{channelId}")
