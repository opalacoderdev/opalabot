"""YouTube transcripts for an agent: list the tracks, read one in pages, search it.

There is deliberately no translation: YouTube answers every request for a
machine-translated track (``Transcript.translate``) with HTTP 429, which the
library reports as ``IpBlocked``, while the untranslated track of the same
video loads (measured 2026-12-16). The agent translates the text itself.

This module holds the whole logic and does not import the MCP SDK, so it can be
tested on its own; ``server.py`` only registers ``TOOLS`` with FastMCP. Every
tool is an ``async`` wrapper that runs the network work in a worker thread, so
a slow YouTube request never blocks the server's event loop.

Failures raise (``ValueError`` for bad arguments, ``TranscriptError`` for what
YouTube answered), which the MCP server reports as a failed call, never as a
transcript that happens to contain an error message.
"""

from __future__ import annotations

import asyncio
import functools
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from typing import Annotated, Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from pydantic import Field

DEFAULT_MAX_CHARS = 20_000
MIN_MAX_CHARS = 1_000
MAX_MAX_CHARS = 100_000
MAX_SEARCH_RESULTS = 50
PROXY_ENV = "YOUTUBE_MCP_PROXY"

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
_NOCOOKIE_HOSTS = {"youtube-nocookie.com", "www.youtube-nocookie.com"}
# Path forms that carry the id as their second segment: /shorts/<id>, /embed/<id>, ...
_ID_PATH_PREFIXES = {"shorts", "embed", "live", "v", "e"}

_CACHE_SIZE = 16
_CACHE_TTL_S = 600.0
_cache: "OrderedDict[tuple, tuple[float, dict[str, Any]]]" = OrderedDict()
_cache_lock = threading.Lock()


class TranscriptError(RuntimeError):
    """YouTube could not give the transcript that was asked for; the message says why."""


# ── Arguments ────────────────────────────────────────────────────────────────

def video_id(value: str) -> str:
    """The 11-character video id of a YouTube link, or of a bare id.

    Accepts watch, youtu.be, shorts, embed, live and youtube-nocookie links,
    with or without the scheme. Anything else, including channel and playlist
    links and other sites, is refused rather than guessed at.
    """
    text = (value or "").strip()
    if _VIDEO_ID.match(text):
        return text
    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]
    candidate = ""
    if host in _SHORT_HOSTS:
        candidate = parts[0] if parts else ""
    elif host == "youtube.com" or host.endswith(".youtube.com") or host in _NOCOOKIE_HOSTS:
        if parts == ["watch"]:
            candidate = parse_qs(parsed.query).get("v", [""])[0]
        elif len(parts) >= 2 and parts[0] in _ID_PATH_PREFIXES:
            candidate = parts[1]
    if _VIDEO_ID.match(candidate):
        return candidate
    raise ValueError(
        f"Not a YouTube video link or id: {value!r}. Give a link such as "
        "https://www.youtube.com/watch?v=<id> or https://youtu.be/<id>, or the 11-character id. "
        "Channel and playlist links name no single video."
    )


def _languages(languages: Optional[list[str]]) -> tuple[str, ...]:
    if languages is None:
        return ()
    if isinstance(languages, str):  # a model may send "pt" instead of ["pt"]
        languages = [languages]
    codes = tuple(code.strip() for code in languages if code and code.strip())
    if not codes and languages:
        raise ValueError("languages must hold language codes such as \"pt\" or \"en\", or be left out.")
    return codes


def _clamp_max_chars(max_chars: int) -> int:
    return max(MIN_MAX_CHARS, min(int(max_chars), MAX_MAX_CHARS))


# ── YouTube ──────────────────────────────────────────────────────────────────

def _api():
    """A client, going through the proxy named by YOUTUBE_MCP_PROXY when it is set."""
    from youtube_transcript_api import YouTubeTranscriptApi

    proxy = os.environ.get(PROXY_ENV, "").strip()
    if proxy:
        from youtube_transcript_api.proxies import GenericProxyConfig

        return YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy))
    return YouTubeTranscriptApi()


def _youtube(call: Callable[[], Any], vid: str) -> Any:
    """Run one request to YouTube, turning its failures into a short TranscriptError."""
    import requests
    from youtube_transcript_api import CouldNotRetrieveTranscript, RequestBlocked, YouTubeTranscriptApiException

    try:
        return call()
    except RequestBlocked as exc:
        raise TranscriptError(
            f"YouTube is blocking transcript requests from this network ({type(exc).__name__}) for video {vid}. "
            "This happens on cloud and VPN addresses and after many requests; try again later, or set the "
            f"{PROXY_ENV} environment variable of the connector to a proxy URL (see the plugin README)."
        ) from None
    except CouldNotRetrieveTranscript as exc:
        cause = " ".join(str(exc.cause).split()) or "no reason given"
        raise TranscriptError(f"{type(exc).__name__} for video {vid}: {cause}") from None
    except YouTubeTranscriptApiException as exc:
        raise TranscriptError(f"{type(exc).__name__} for video {vid}: {' '.join(str(exc).split())}") from None
    except requests.RequestException as exc:
        raise TranscriptError(f"Could not reach YouTube for video {vid}: {exc}") from None


def _base(code: str) -> str:
    return code.lower().split("-")[0]


def _track(transcript) -> dict[str, Any]:
    return {
        "language": transcript.language,
        "language_code": transcript.language_code,
        "auto_generated": bool(transcript.is_generated),
    }


def _original_language(tracks: list) -> Optional[str]:
    """YouTube makes one automatic track, by speech recognition, in the spoken language."""
    generated = [t for t in tracks if t.is_generated]
    return generated[0].language_code if generated else None


def pick_track(tracks: list, languages: tuple[str, ...]):
    """The track to read, or None when none matches the requested languages.

    With languages: for each code in order, an exact code beats a same-language
    variant ("pt" also matches "pt-BR"), and a track made by people beats an
    automatic one. Without: the video's spoken language, preferring a track made
    by people in that language over the automatic one; with no automatic track
    to tell the spoken language, the first track made by people.
    """
    manual = [t for t in tracks if not t.is_generated]
    generated = [t for t in tracks if t.is_generated]
    for code in languages:
        wanted = code.lower()
        for same in (lambda t: t.language_code.lower() == wanted, lambda t: _base(t.language_code) == _base(wanted)):
            for group in (manual, generated):
                for transcript in group:
                    if same(transcript):
                        return transcript
    if languages:
        return None
    if generated:
        spoken = _base(generated[0].language_code)
        return next((t for t in manual if _base(t.language_code) == spoken), generated[0])
    return manual[0] if manual else None


def _available(tracks: list) -> str:
    return ", ".join(
        f"{t.language_code} ({t.language}{', automatic' if t.is_generated else ''})" for t in tracks
    ) or "none"


def _clean(text: str) -> str:
    return " ".join(text.split())


def _load(video: str, languages: Optional[list[str]]) -> dict[str, Any]:
    """Fetch (or reuse) the chosen transcript as its metadata and (start, text) snippets."""
    vid = video_id(video)
    codes = _languages(languages)
    key = (vid, codes)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL_S:
            _cache.move_to_end(key)
            return hit[1]

    api = _api()
    tracks = list(_youtube(lambda: api.list(vid), vid))
    if not tracks:
        raise TranscriptError(f"Video {vid} has no transcripts.")
    track = pick_track(tracks, codes)
    if track is None:
        raise TranscriptError(
            f"Video {vid} has no transcript in {', '.join(codes)}. Available: {_available(tracks)}. "
            "Read one of these and translate the text yourself if needed."
        )
    fetched = _youtube(lambda: track.fetch(), vid)
    snippets = [(float(s.start), _clean(s.text)) for s in fetched]
    entry = {
        "video_id": vid,
        "language": fetched.language,
        "language_code": fetched.language_code,
        "auto_generated": bool(fetched.is_generated),
        "snippets": [(start, text) for start, text in snippets if text],
    }
    with _cache_lock:
        _cache[key] = (now, entry)
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return entry


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


# ── Text ─────────────────────────────────────────────────────────────────────

def clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def render(snippets: list[tuple[float, str]], timestamps: bool) -> str:
    if timestamps:
        return "\n".join(f"[{clock(start)}] {text}" for start, text in snippets)
    return " ".join(text for _, text in snippets)


def page(text: str, offset: int, max_chars: int) -> dict[str, Any]:
    """The slice of ``text`` from ``offset``, ending on a word boundary, and where the next one starts."""
    offset = int(offset)
    if offset < 0 or offset > len(text):
        raise ValueError(f"offset must be between 0 and {len(text)} (the transcript's length); got {offset}.")
    end = offset + _clamp_max_chars(max_chars)
    if end < len(text):
        cut = max(text.rfind("\n", offset, end), text.rfind(" ", offset, end))
        if cut > offset:
            end = cut
        next_offset = end + 1 if text[end] in " \n" else end
    else:
        end = len(text)
        next_offset = None
    return {"text": text[offset:end], "offset": offset, "next_offset": next_offset, "total_chars": len(text)}


def _fold(text: str) -> str:
    """Lower case without accents, so "musica" finds "Música"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def find(snippets: list[tuple[float, str]], query: str) -> list[int]:
    """Indexes of the snippets where ``query`` starts, also when it runs on into the next snippet."""
    needle = " ".join(_fold(query).split())
    if not needle:
        raise ValueError("query must not be empty.")
    haystack: list[str] = []
    owner: list[int] = []
    for index, (_, text) in enumerate(snippets):
        folded = _fold(text) + " "
        haystack.append(folded)
        owner.extend([index] * len(folded))
    joined = "".join(haystack)
    hits: list[int] = []
    position = joined.find(needle)
    while position != -1:
        index = owner[position]
        if not hits or hits[-1] != index:
            hits.append(index)
        position = joined.find(needle, position + 1)
    return hits


# ── Tools ────────────────────────────────────────────────────────────────────

Video = Annotated[str, Field(description="A YouTube video link (watch, youtu.be, shorts, embed or live) or its 11-character id.")]
Languages = Annotated[Optional[list[str]], Field(
    description='Language codes in order of preference, e.g. ["pt", "en"]. "pt" also matches "pt-BR". '
                "Leave out to read the video's spoken language.")]


def list_transcripts(video: Video) -> dict[str, Any]:
    """List the transcripts (subtitles) a YouTube video has: language, code, and whether YouTube made it automatically.

    Call it when the video's language is unknown or get_transcript reports no transcript in the requested language.
    """
    vid = video_id(video)
    tracks = list(_youtube(lambda: _api().list(vid), vid))
    return {
        "video_id": vid,
        "original_language": _original_language(tracks),
        "transcripts": [_track(t) for t in tracks],
    }


def get_transcript(
    video: Video,
    languages: Languages = None,
    timestamps: Annotated[bool, Field(
        description="Start each line with its time in the video, e.g. [12:34]. Use it to say where something is said.")] = False,
    offset: Annotated[int, Field(
        description="Character position to read from: 0 first, then the next_offset of the previous answer.")] = 0,
    max_chars: Annotated[int, Field(
        description=f"Most characters to return ({MIN_MAX_CHARS}-{MAX_MAX_CHARS}).")] = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """Read the transcript (spoken text) of a YouTube video, a page at a time.

    Without languages it reads the video's spoken language. A long video comes in pages: when next_offset is not
    null, call again with offset=next_offset to read on. The answer names the language read and whether YouTube made
    the transcript automatically (speech recognition, so names and terms may be wrong). To get another language,
    read this one and translate it yourself.
    """
    entry = _load(video, languages)
    text = render(entry["snippets"], bool(timestamps))
    meta = {k: v for k, v in entry.items() if k != "snippets"}
    return {**meta, **page(text, offset, max_chars)}


def search_transcript(
    video: Video,
    query: Annotated[str, Field(description="Words to find; case and accents are ignored.")],
    languages: Languages = None,
    max_results: Annotated[int, Field(description=f"Most matches to return (1-{MAX_SEARCH_RESULTS}).")] = 20,
) -> dict[str, Any]:
    """Find where words are said in a YouTube video: each match gives its time and the surrounding text.

    Cheaper than reading a long transcript to answer "when does it mention X?". Searches the same transcript
    get_transcript would read with the same languages.
    """
    entry = _load(video, languages)
    snippets = entry["snippets"]
    hits = find(snippets, query)
    limit = max(1, min(int(max_results), MAX_SEARCH_RESULTS))
    matches = []
    for index in hits[:limit]:
        start = snippets[index][0]
        context = " ".join(text for _, text in snippets[max(0, index - 1):index + 2])
        matches.append({"time": clock(start), "start_seconds": round(start, 1), "text": context})
    meta = {k: v for k, v in entry.items() if k != "snippets"}
    return {**meta, "query": query, "total_matches": len(hits), "matches": matches}


def _in_thread(function: Callable[..., Any]) -> Callable[..., Any]:
    """The tool as a coroutine that runs ``function`` in a worker thread, with the same name, doc and signature."""

    @functools.wraps(function)
    async def tool(**kwargs: Any) -> Any:
        return await asyncio.to_thread(function, **kwargs)

    return tool


TOOLS = [_in_thread(list_transcripts), _in_thread(get_transcript), _in_thread(search_transcript)]
