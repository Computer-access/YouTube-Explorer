# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Google sign-in for a desktop program (OAuth 2.0 "installed app" flow with PKCE and a loopback address).

1. The person makes a free OAuth client of type "Desktop app" in Google Cloud Console and imports its
   client_secret_*.json file once (Account menu). Google calls the secret of a desktop client "not secret".
2. Sign in: the browser opens Google's page; after the person agrees, Google sends the browser to
   http://127.0.0.1:<port>/ where this module listens once and takes the code.
3. The code is exchanged for an access token (one hour) and a refresh token (kept in Credential Manager).
No wx here, so the tests can run it without a window.
"""

import base64
import hashlib
import http.server
import json
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

SCOPES = (
    "https://www.googleapis.com/auth/youtube.force-ssl",       # read and change everything, captions too
    "https://www.googleapis.com/auth/youtube.upload",          # upload videos and thumbnails
    "https://www.googleapis.com/auth/yt-analytics.readonly",   # reports (views, watch time)
)


class OAuthError(Exception):
    pass


def parseClientFile(text):
    """client_id and client_secret from the JSON file Google Cloud Console downloads ("installed" or "web")."""
    try:
        data = json.loads(text)
    except ValueError:
        raise OAuthError(_("This is not a Google client file (it is not JSON)."))
    section = data.get("installed") or data.get("web") or data
    clientId, secret = section.get("client_id"), section.get("client_secret", "")
    if not clientId or not str(clientId).endswith(".apps.googleusercontent.com"):
        raise OAuthError(_("No Google OAuth client ID was found in this file. Download the JSON of a "
                           "\"Desktop app\" client from Google Cloud Console, Credentials."))
    return {"client_id": clientId, "client_secret": secret}


def _pkce():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=")
    return verifier, challenge.decode("ascii")


def authorizationUrl(clientId, redirectUri, state, challenge, loginHint=""):
    query = {
        "client_id": clientId, "redirect_uri": redirectUri, "response_type": "code",
        "scope": " ".join(SCOPES), "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent select_account",
        "include_granted_scopes": "true",
    }
    if loginHint:
        query["login_hint"] = loginHint
    return AUTH_URL + "?" + urllib.parse.urlencode(query)


DONE_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title></head>
<body><h1>{title}</h1><p>{text}</p></body></html>"""


class _Catcher(http.server.BaseHTTPRequestHandler):
    """Answers the one request the browser makes after Google's page."""

    def do_GET(self):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        flow = self.server.flow
        if "code" not in query and "error" not in query:
            self.send_response(404)
            self.end_headers()
            return
        flow.result = {key: values[0] for key, values in query.items()}
        ok = "code" in query and query.get("state", [""])[0] == flow.state
        title = "YouTube Explorer"
        text = ("Signed in. You can close this browser tab and go back to YouTube Explorer." if ok else
                "Sign-in was not completed. Go back to YouTube Explorer.")
        body = DONE_PAGE.format(title=title, text=text).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        flow.event.set()

    def log_message(self, *args):  # quiet
        pass


class LoopbackFlow:
    """One sign-in. start() returns the address to open in the browser; wait() returns the tokens."""

    def __init__(self, client, opener=None):
        self.client = client
        self.state = secrets.token_urlsafe(24)
        self.verifier, self.challenge = _pkce()
        self.event = threading.Event()
        self.result = None
        self.cancelled = False
        self._server = None
        self._opener = opener or urllib.request.urlopen

    def start(self, loginHint=""):
        self._server = http.server.HTTPServer(("127.0.0.1", 0), _Catcher)
        self._server.flow = self
        self._server.timeout = 0.5
        port = self._server.server_address[1]
        self.redirectUri = f"http://127.0.0.1:{port}"
        threading.Thread(target=self._serve, daemon=True).start()
        return authorizationUrl(self.client["client_id"], self.redirectUri, self.state, self.challenge, loginHint)

    def _serve(self):
        try:
            while not self.event.is_set() and not self.cancelled:
                self._server.handle_request()
        except (OSError, socket.error):
            pass
        finally:
            try:
                self._server.server_close()
            except OSError:
                pass

    def cancel(self):
        self.cancelled = True
        self.event.set()

    def wait(self, timeout=600):
        """Block until the browser comes back (or cancel/timeout); then exchange the code for tokens."""
        self.event.wait(timeout)
        if self.cancelled:
            raise OAuthError(_("Sign-in was cancelled."))
        if not self.result:
            raise OAuthError(_("Google did not answer in time. Try signing in again."))
        if "error" in self.result:
            raise OAuthError(_("Google refused the sign-in: {err}").format(err=self.result["error"]))
        if self.result.get("state") != self.state:
            raise OAuthError(_("The answer from the browser did not belong to this sign-in. Try again."))
        return exchangeCode(self.client, self.result["code"], self.redirectUri, self.verifier, self._opener)


def _post(url, fields, opener):
    data = urllib.parse.urlencode(fields).encode("ascii")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with opener(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        try:
            body = json.loads(error.read().decode("utf-8") or "{}")
        except ValueError:
            body = {}
        reason = body.get("error_description") or body.get("error") or str(error)
        if body.get("error") == "invalid_grant":
            raise OAuthError(_("Google no longer accepts this sign-in ({reason}). Sign in again.").format(
                reason=reason))
        raise OAuthError(_("Google sign-in failed: {reason}").format(reason=reason))
    except urllib.error.URLError as error:
        raise OAuthError(_("Google could not be reached: {reason}").format(reason=error.reason))


def exchangeCode(client, code, redirectUri, verifier, opener=urllib.request.urlopen):
    tokens = _post(TOKEN_URL, {
        "code": code, "client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
        "redirect_uri": redirectUri, "grant_type": "authorization_code", "code_verifier": verifier,
    }, opener)
    if "access_token" not in tokens:
        raise OAuthError(_("Google sent no access key."))
    tokens["expires_at"] = time.time() + int(tokens.get("expires_in", 3600)) - 60
    return tokens


def refresh(client, refreshToken, opener=urllib.request.urlopen):
    tokens = _post(TOKEN_URL, {
        "client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
        "refresh_token": refreshToken, "grant_type": "refresh_token",
    }, opener)
    tokens["expires_at"] = time.time() + int(tokens.get("expires_in", 3600)) - 60
    return tokens


def revoke(token, opener=urllib.request.urlopen):
    try:
        _post(REVOKE_URL, {"token": token}, opener)
    except OAuthError:
        pass  # already invalid: nothing to remove at Google
