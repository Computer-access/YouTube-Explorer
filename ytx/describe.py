# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""How each kind of item reads in a list (one line) and in the details box (all fields)."""

from .common import number, when
from .flows import privacyName, utcToLocal
from .youtubeApi import duration, watchUrl


def _sn(item):
    return item.get("snippet", {}) or {}


def video(item):
    sn, st, stats = _sn(item), item.get("status", {}), item.get("statistics", {})
    parts = [sn.get("title", item.get("id", ""))]
    if st.get("privacyStatus") and st.get("privacyStatus") != "public":
        state = privacyName(st["privacyStatus"])
        if st.get("publishAt"):
            state += " " + _("until {time}").format(time=utcToLocal(st["publishAt"]))
        parts.append(state)
    if st.get("uploadStatus") and st["uploadStatus"] not in ("processed", "uploaded"):
        parts.append(_("upload {state}").format(state=st["uploadStatus"]))
    if "viewCount" in stats:
        parts.append(_("{n} views").format(n=number(stats["viewCount"])))
    if item.get("contentDetails", {}).get("duration"):
        parts.append(duration(item["contentDetails"]["duration"]))
    if sn.get("channelTitle") and item.get("_showChannel"):
        parts.append(sn["channelTitle"])
    parts.append(when(sn.get("publishedAt"))[:10])
    return ", ".join(p for p in parts if p)


def videoDetail(item, categoryName=lambda c: c):
    sn, st, stats, cd = _sn(item), item.get("status", {}), item.get("statistics", {}), item.get("contentDetails", {})
    lines = [
        _("Title: {v}").format(v=sn.get("title", "")),
        _("Channel: {v}").format(v=sn.get("channelTitle", "")),
        _("Visibility: {v}").format(v=privacyName(st.get("privacyStatus", ""))),
    ]
    if st.get("publishAt"):
        lines.append(_("Publishes at: {v}").format(v=utcToLocal(st["publishAt"])))
    lines += [
        _("Published: {v}").format(v=utcToLocal(sn.get("publishedAt", ""))),
        _("Length: {v}").format(v=duration(cd.get("duration", ""))),
        _("Views: {v}, likes: {l}, comments: {c}").format(v=number(stats.get("viewCount", 0)),
                                                          l=number(stats.get("likeCount", 0)),
                                                          c=number(stats.get("commentCount", 0))),
        _("Category: {v}").format(v=categoryName(sn.get("categoryId", ""))),
        _("Tags: {v}").format(v=", ".join(sn.get("tags") or []) or _("none")),
        _("Made for kids: {v}").format(v=_("yes") if st.get("madeForKids") else _("no")),
        _("Captions: {v}").format(v=_("yes") if cd.get("caption") == "true" else _("no")),
        _("Quality: {v}").format(v=(cd.get("definition") or "").upper()),
        _("Link: {v}").format(v=watchUrl(item.get("id", ""))),
        "",
        _("Description:"),
        sn.get("description", "") or _("none"),
    ]
    processing = item.get("processingDetails", {})
    if processing.get("processingStatus") and processing["processingStatus"] != "succeeded":
        lines.insert(3, _("Processing: {v}").format(v=processing["processingStatus"]))
    return "\n".join(lines)


def playlist(item):
    sn = _sn(item)
    count = item.get("contentDetails", {}).get("itemCount")
    parts = [sn.get("title", "")]
    if item.get("status", {}).get("privacyStatus") not in (None, "public"):
        parts.append(privacyName(item["status"]["privacyStatus"]))
    if count is not None:
        parts.append(_("{n} videos").format(n=count))
    return ", ".join(parts)


def playlistDetail(item):
    sn = _sn(item)
    return "\n".join([
        _("Title: {v}").format(v=sn.get("title", "")),
        _("Channel: {v}").format(v=sn.get("channelTitle", "")),
        _("Visibility: {v}").format(v=privacyName(item.get("status", {}).get("privacyStatus", ""))),
        _("Videos: {v}").format(v=item.get("contentDetails", {}).get("itemCount", "")),
        _("Made: {v}").format(v=utcToLocal(sn.get("publishedAt", ""))),
        _("Link: {v}").format(v=f"https://www.youtube.com/playlist?list={item.get('id', '')}"),
        "", _("Description:"), sn.get("description", "") or _("none"),
    ])


def comment(item):
    """A comment thread or a single comment."""
    top = item.get("snippet", {}).get("topLevelComment", item)
    sn = top.get("snippet", {})
    replies = item.get("snippet", {}).get("totalReplyCount")
    parts = [f"{sn.get('authorDisplayName', '')}: {sn.get('textDisplay') or sn.get('textOriginal', '')}"]
    if replies:
        parts.append(_("{n} replies").format(n=replies))
    if sn.get("likeCount"):
        parts.append(_("{n} likes").format(n=sn["likeCount"]))
    if sn.get("moderationStatus") and sn["moderationStatus"] != "published":
        parts.append(sn["moderationStatus"])
    parts.append(when(sn.get("publishedAt"))[:10])
    return ", ".join(parts).replace("\n", " ")


def commentDetail(item):
    top = item.get("snippet", {}).get("topLevelComment", item)
    sn = top.get("snippet", {})
    lines = [_("From: {v}").format(v=sn.get("authorDisplayName", "")),
             _("Written: {v}").format(v=utcToLocal(sn.get("publishedAt", "")))]
    if sn.get("updatedAt") and sn.get("updatedAt") != sn.get("publishedAt"):
        lines.append(_("Edited: {v}").format(v=utcToLocal(sn["updatedAt"])))
    videoId = item.get("snippet", {}).get("videoId") or sn.get("videoId")
    if videoId:
        lines.append(_("Video: {v}").format(v=watchUrl(videoId)))
    lines += [_("Likes: {v}").format(v=sn.get("likeCount", 0)), "", sn.get("textOriginal") or sn.get("textDisplay", "")]
    for reply in item.get("replies", {}).get("comments", []):
        rs = reply.get("snippet", {})
        lines += ["", _("Reply from {who}:").format(who=rs.get("authorDisplayName", "")),
                  rs.get("textOriginal") or rs.get("textDisplay", "")]
    return "\n".join(lines)


def channel(item):
    """A channel resource, a subscription or a search result for a channel."""
    sn = _sn(item)
    stats = item.get("statistics", {})
    parts = [sn.get("title") or item.get("subscriberSnippet", {}).get("title", "")]
    if stats.get("subscriberCount") and not stats.get("hiddenSubscriberCount"):
        parts.append(_("{n} subscribers").format(n=number(stats["subscriberCount"])))
    if item.get("contentDetails", {}).get("newItemCount"):
        parts.append(_("{n} new").format(n=item["contentDetails"]["newItemCount"]))
    return ", ".join(parts)


def channelDetail(item):
    sn = _sn(item) or item.get("subscriberSnippet", {})
    stats = item.get("statistics", {})
    lines = [_("Name: {v}").format(v=sn.get("title", ""))]
    if sn.get("customUrl"):
        lines.append(_("Handle: {v}").format(v=sn["customUrl"]))
    if stats:
        lines.append(_("Subscribers: {s}, videos: {v}, views: {w}").format(
            s=_("hidden") if stats.get("hiddenSubscriberCount") else number(stats.get("subscriberCount", 0)),
            v=number(stats.get("videoCount", 0)), w=number(stats.get("viewCount", 0))))
    if sn.get("country"):
        lines.append(_("Country: {v}").format(v=sn["country"]))
    if sn.get("publishedAt"):
        lines.append(_("Since: {v}").format(v=utcToLocal(sn["publishedAt"])[:10]))
    keywords = item.get("brandingSettings", {}).get("channel", {}).get("keywords")
    if keywords:
        lines.append(_("Keywords: {v}").format(v=keywords))
    lines += ["", sn.get("description", "") or _("No description.")]
    return "\n".join(lines)


def broadcast(item):
    sn, st = _sn(item), item.get("status", {})
    state = {"created": _("scheduled"), "ready": _("ready"), "testing": _("testing"), "live": _("LIVE"),
             "complete": _("finished"), "revoked": _("removed"), "testStarting": _("test starting"),
             "liveStarting": _("starting")}.get(st.get("lifeCycleStatus"), st.get("lifeCycleStatus", ""))
    start = sn.get("actualStartTime") or sn.get("scheduledStartTime")
    return ", ".join(p for p in [sn.get("title", ""), state, privacyName(st.get("privacyStatus", "")),
                                 utcToLocal(start)] if p)


def broadcastDetail(item):
    sn, st, cd = _sn(item), item.get("status", {}), item.get("contentDetails", {})
    return "\n".join([
        _("Title: {v}").format(v=sn.get("title", "")),
        _("State: {v}").format(v=st.get("lifeCycleStatus", "")),
        _("Visibility: {v}").format(v=privacyName(st.get("privacyStatus", ""))),
        _("Scheduled start: {v}").format(v=utcToLocal(sn.get("scheduledStartTime", ""))),
        _("Started: {v}").format(v=utcToLocal(sn.get("actualStartTime", "")) or _("not yet")),
        _("Ended: {v}").format(v=utcToLocal(sn.get("actualEndTime", "")) or _("not yet")),
        _("Stream connected: {v}").format(v=_("yes") if cd.get("boundStreamId") else _("no")),
        _("Link: {v}").format(v=watchUrl(item.get("id", ""))),
        "", sn.get("description", "") or "",
    ])


def caption(item):
    sn = _sn(item)
    parts = [sn.get("name") or _("(no name)"), sn.get("language", "")]
    if sn.get("trackKind") == "asr":
        parts.append(_("automatic"))
    if sn.get("isDraft"):
        parts.append(_("draft"))
    if sn.get("status") and sn["status"] != "serving":
        parts.append(sn["status"])
    return ", ".join(p for p in parts if p)
