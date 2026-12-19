"""Core tests without a window: Google sign-in flow, resumable upload with a break, link parsing, form values.

Run:  python tests/test_core.py
"""
import http.server
import json
import os
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ytx.i18n  # noqa: E402,F401  installs _()
from ytx import appstate, flows, oauth, youtubeApi  # noqa: E402
from ytx.credstore import MemoryBackend  # noqa: E402

failures = []


def check(name, condition, detail=""):
    print(("ok   " if condition else "FAIL ") + name + (f"  ({detail})" if detail and not condition else ""))
    if not condition:
        failures.append(name)


class FakeResponse:
    def __init__(self, body, kind="application/json"):
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {"Content-Type": kind}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# ----- sign-in -----
client = oauth.parseClientFile(json.dumps({"installed": {"client_id": "123-abc.apps.googleusercontent.com",
                                                          "client_secret": "s3"}}))
check("client file read", client == {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "s3"})
try:
    oauth.parseClientFile('{"installed": {"client_id": "nope"}}')
    check("bad client file refused", False)
except oauth.OAuthError:
    check("bad client file refused", True)

sent = {}


def tokenOpener(request, timeout=0):
    sent["fields"] = dict(urllib.parse.parse_qsl(request.data.decode()))
    return FakeResponse({"access_token": "acc", "refresh_token": "ref", "expires_in": 3600})


import urllib.parse  # noqa: E402
flow = oauth.LoopbackFlow(client, opener=tokenOpener)
url = flow.start()
query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
check("auth url has PKCE and offline access", query.get("code_challenge_method") == "S256"
      and query.get("access_type") == "offline" and "youtube.force-ssl" in query.get("scope", ""))
page = urllib.request.urlopen(f"{flow.redirectUri}/?code=CODE1&state={flow.state}", timeout=10).read().decode()
check("browser gets a done page", "Signed in" in page)
tokens = flow.wait(timeout=5)
check("code exchanged with verifier", sent["fields"].get("code") == "CODE1"
      and sent["fields"].get("code_verifier") == flow.verifier and tokens["refresh_token"] == "ref")

flow2 = oauth.LoopbackFlow(client, opener=tokenOpener)
flow2.start()
urllib.request.urlopen(f"{flow2.redirectUri}/?code=X&state=WRONG", timeout=10).read()
try:
    flow2.wait(timeout=5)
    check("wrong state refused", False)
except oauth.OAuthError:
    check("wrong state refused", True)

# ----- accounts in a temporary data folder -----
tmp = tempfile.mkdtemp(prefix="ytx-test-")
backend = MemoryBackend()
appstate.init(tmp, backend)
appstate.setClient(client)
entry = appstate.addAccount({"id": "UCabc", "snippet": {"title": "My channel"}}, {"refresh_token": "R1",
                                                                                   "access_token": "A1",
                                                                                   "expires_at": 9e12})
check("account saved, token in credential store not in file", entry["title"] == "My channel"
      and backend.read("YouTubeExplorer/refresh/UCabc") == "R1"
      and "R1" not in Path(tmp, "settings.json").read_text(encoding="utf-8"))
check("api for active channel", appstate.api() is not None and appstate.api().myChannelId == "UCabc")

# ----- link parsing and small helpers -----
cases = {"https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10": "dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ":
         "dQw4w9WgXcQ", "youtube.com/shorts/abcDEF12345": "abcDEF12345", "dQw4w9WgXcQ": "dQw4w9WgXcQ",
         "https://www.youtube.com/live/abcDEF12345?si=x": "abcDEF12345", "hello world": None}
check("video links", all(youtubeApi.videoId(k) == v for k, v in cases.items()),
      str({k: youtubeApi.videoId(k) for k in cases}))
check("playlist link", youtubeApi.playlistId("https://www.youtube.com/playlist?list=PL123") == "PL123")
check("duration", youtubeApi.duration("PT1H2M3S") == "1:02:03" and youtubeApi.duration("PT45S") == "0:45")
utc = flows.localToUtc("2026-12-31 18:30")
check("local time round trip", flows.utcToLocal(utc) == "2026-12-31 18:30", utc)

values = {"title": " T ", "description": "D", "tags": "a, b ,,c", "category": 0, "privacy": 2,
          "publishAt": "2026-12-31 18:30", "kids": False, "synthetic": True, "embeddable": True, "stats": False,
          "license": 1, "language": "kn", "audioLanguage": ""}
check("form validation accepts", flows._validateVideo(values) is None)
snippet, status = flows.valuesToParts(values, flows.CATEGORIES)
check("form to API parts", snippet["tags"] == ["a", "b", "c"] and snippet["title"] == "T"
      and status["privacyStatus"] == "private" and status["publishAt"].endswith("Z")
      and status["license"] == "creativeCommon" and snippet["defaultLanguage"] == "kn")
bad = dict(values, privacy=0)
check("schedule needs private", flows._validateVideo(bad) is not None)


# ----- update merges current values (YouTube clears what a part leaves out) -----
class Recorder(youtubeApi.YouTubeApi):
    def request(self, method, url, params=None, body=None, raw=None, contentType=None, retry=True):
        self.last = (method, url, params, body)
        return body


class FakeSession:
    def accessToken(self):
        return "tok"


api = Recorder(FakeSession())
video = {"id": "v1", "snippet": {"title": "Old", "description": "keep", "tags": ["x"], "categoryId": "27"},
         "status": {"privacyStatus": "public", "embeddable": False, "license": "youtube"}}
api.updateVideo(video, status={"privacyStatus": "unlisted"})
check("status update keeps other status fields", api.last[3]["status"] == {
    "privacyStatus": "unlisted", "embeddable": False, "license": "youtube"} and api.last[2]["part"] == "status")
api.updateVideo(video, snippet={"title": "New"})
check("snippet update keeps description and category", api.last[3]["snippet"]["description"] == "keep"
      and api.last[3]["snippet"]["categoryId"] == "27" and api.last[3]["snippet"]["title"] == "New")

# ----- resumable upload with a break in the middle -----
store = {"data": b"", "failOnce": True, "meta": None}


class UploadServer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        store["meta"] = json.loads(self.rfile.read(length))
        store["size"] = int(self.headers["X-Upload-Content-Length"])
        self.send_response(200)
        self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/session/1")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PUT(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        rng = self.headers.get("Content-Range", "")
        if rng.startswith("bytes */"):
            self._status()
            return
        if store["failOnce"] and len(store["data"]) > 0:
            store["failOnce"] = False
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start = int(rng.split(" ")[1].split("-")[0])
        store["data"] = store["data"][:start] + body
        self._status()

    def _status(self):
        if len(store["data"]) >= store["size"]:
            body = json.dumps({"id": "NEWVIDEO"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(308)
            if store["data"]:
                self.send_header("Range", f"bytes=0-{len(store['data']) - 1}")
            self.send_header("Content-Length", "0")
            self.end_headers()


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), UploadServer)
threading.Thread(target=server.serve_forever, daemon=True).start()
youtubeApi.CHUNK = 256 * 1024
youtubeApi.time.sleep = lambda s: None
payload = os.urandom(700 * 1024)
videoPath = Path(tmp, "clip.mp4")
videoPath.write_bytes(payload)
uploader = youtubeApi.YouTubeApi(FakeSession(), upload=f"http://127.0.0.1:{server.server_port}/upload")
location = uploader.startUpload(str(videoPath), {"title": "Clip"}, {"privacyStatus": "private"}, False)
seen = []
result = uploader.sendFile(location, str(videoPath), lambda done, total: seen.append(done))
check("upload finished after a break", result.get("id") == "NEWVIDEO" and store["data"] == payload
      and store["meta"]["snippet"]["title"] == "Clip" and not store["failOnce"], str(len(store["data"])))
check("progress reported", seen and seen[-1] == len(payload))
server.shutdown()

# ----- easier sign-in: built-in client and the downloaded file -----
from ytx import signin  # noqa: E402
appstate.settings["client"] = {}
check("no built-in client: none without own client", appstate.client() is None)
appstate.setClient(client)
downloads = Path(tempfile.mkdtemp(prefix="ytx-dl-"))
appstate.settings["downloadFolder"] = str(downloads)
(downloads / "client_secret_1.json").write_text("not json", encoding="utf-8")
(downloads / "client_secret_2.apps.googleusercontent.com.json").write_text(json.dumps(
    {"installed": {"client_id": "5-dl.apps.googleusercontent.com", "client_secret": "d"}}), encoding="utf-8")
found = signin.findDownloadedClient()
check("downloaded client file found, broken one skipped", found and found[1]["client_id"].startswith("5-dl"))
check("guide steps have pages", len(signin.GUIDE) == 7 and all(u.startswith("https://") for _t, u, _x in signin.GUIDE))

# ----- upload queue: saving from two threads, Continue while a stopped upload is still ending -----
import time  # noqa: E402
jobsList = [{"state": "done", "snippet": {"title": f"V{i}"}, "path": "x"} for i in range(200)]
errors = []


def saver():
    for _i in range(30):
        try:
            appstate.saveQueue(jobsList)
        except Exception as exc:
            errors.append(exc)


writers = [threading.Thread(target=saver) for _i in range(4)]
for t in writers:
    t.start()
for t in writers:
    t.join()
check("queue saved from several threads at once", not errors and len(appstate.loadQueue()) == 200, str(errors[:1]))

queue = flows.UploadQueue()
queue.jobs = []
release = threading.Event()
ran = []


def slowRun():
    ran.append(1)
    release.wait(5)


queue._run = slowRun
queue.start()
time.sleep(0.05)
queue.stop()
queue.start()  # Continue pressed while the stopped upload is still ending
release.set()
deadline = time.time() + 5
while queue.busy() and time.time() < deadline:
    time.sleep(0.02)
check("Continue during Stop runs the queue again", len(ran) == 2 and not queue.busy(), str(ran))

# ----- video categories never wait for YouTube on the window's thread -----


class SlowCategories:
    def categories(self, region):
        time.sleep(1)
        return [("99", "Slow")]


began = time.time()
first = flows.categories(SlowCategories())
check("categories answer at once with the built-in list", time.time() - began < 0.2 and first == flows.CATEGORIES)
deadline = time.time() + 5
while flows.categories(None) == flows.CATEGORIES and time.time() < deadline:
    time.sleep(0.05)
check("categories from YouTube used once they arrive", flows.categories(None) == [("99", "Slow")])

# ----- translations: Kannada is complete, every {name} kept, the sign-in offer still recognised -----
sys.path.insert(0, str(ROOT / "tools"))
import translations  # noqa: E402
from ytx import i18n  # noqa: E402
found = translations.extract()
kn = {k: v for k, v in translations.readPo(ROOT / "locale/kn/LC_MESSAGES/ytexplorer.po").items() if k}
missing, broken = translations.problems(found, kn)
check("Kannada translation has every text", not missing, str(missing[:3]))
check("Kannada translation keeps every {name}", not broken, str(broken[:3]))
check("Kannada can be chosen", i18n.install("kn") == "kn")
check("a Kannada sign-in error is still known as one",
      _("Sign in again") in _("Google no longer accepts your sign-in. Sign in again (Account menu)."))
i18n.install("en")

print("FAILURES:", len(failures), failures)
sys.exit(1 if failures else 0)
