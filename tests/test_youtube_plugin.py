"""The YouTube transcripts MCP plugin (assetstore_sources/mcp_plugins/youtube_mcp).

YouTube is replaced by fakes with the shape of ``youtube_transcript_api``'s
objects, so nothing here touches the network. The plugin's dependencies
(``youtube-transcript-api``, the MCP SDK 1.x ``FastMCP`` server) live in its own
virtual environment, so the tests that need them skip where they are missing.
"""

import asyncio
import importlib.util
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from opalabot.assetstore import list_assets

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = ROOT / "assetstore_sources" / "mcp_plugins" / "youtube_mcp"
VID = "dQw4w9WgXcQ"


@pytest.fixture(scope="module")
def yt():
    pytest.importorskip("pydantic")
    spec = importlib.util.spec_from_file_location("youtube_mcp_transcripts", PLUGIN_DIR / "transcripts.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ── Fakes with the shape of youtube_transcript_api's objects ─────────────────


@dataclass
class Snippet:
    text: str
    start: float
    duration: float = 1.0


@dataclass
class Fetched:
    snippets: list
    language: str
    language_code: str
    is_generated: bool

    def __iter__(self):
        return iter(self.snippets)


@dataclass
class Track:
    language: str
    language_code: str
    is_generated: bool
    lines: list = field(default_factory=list)
    fetches: list = field(default_factory=list)

    def fetch(self):
        self.fetches.append(self.language_code)
        return Fetched([Snippet(t, s) for s, t in self.lines], self.language, self.language_code, self.is_generated)


class FakeApi:
    def __init__(self, tracks=None, error=None):
        self.tracks = tracks or []
        self.error = error
        self.listed = []

    def list(self, vid):
        self.listed.append(vid)
        if self.error:
            raise self.error
        return iter(self.tracks)


LINES = [(0.0, "Olá, hoje vamos falar de música"), (4.5, "e de como\ncompor"), (3725.0, "uma canção nova")]


@pytest.fixture
def youtube(yt, monkeypatch):
    pytest.importorskip("youtube_transcript_api")
    yt.clear_cache()
    api = FakeApi([
        Track("English", "en", False, [(0.0, "Hello")]),
        Track("Portuguese (Brazil)", "pt-BR", False, LINES),
        Track("Portuguese (auto-generated)", "pt", True, [(0.0, "ola automatico")]),
    ])
    monkeypatch.setattr(yt, "_api", lambda: api)
    return api


# ── Video ids ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", [
    VID,
    f"https://www.youtube.com/watch?v={VID}",
    f"https://www.youtube.com/watch?feature=share&v={VID}&t=42s",
    f"youtube.com/watch?v={VID}",
    f"https://m.youtube.com/watch?v={VID}",
    f"https://music.youtube.com/watch?v={VID}",
    f"https://youtu.be/{VID}?si=abc",
    f"https://www.youtube.com/shorts/{VID}",
    f"https://www.youtube.com/embed/{VID}?start=3",
    f"https://www.youtube.com/live/{VID}",
    f"https://www.youtube-nocookie.com/embed/{VID}",
    f"  {VID}  ",
])
def test_video_id_accepts_every_youtube_form(yt, value):
    assert yt.video_id(value) == VID


@pytest.mark.parametrize("value", [
    "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw",
    "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI",
    "https://example.com/somethinglong/page",
    "https://vimeo.com/channels/staffpicks123",
    f"https://notyoutube.com/watch?v={VID}",
    "https://www.youtube.com/watch?v=short",
    "",
    "hello world",
])
def test_video_id_refuses_what_is_not_one_video(yt, value):
    with pytest.raises(ValueError, match="Not a YouTube video"):
        yt.video_id(value)


# ── Choosing the transcript ──────────────────────────────────────────────────


def test_without_languages_the_spoken_language_is_read_preferring_people_made(yt, youtube):
    result = yt.get_transcript(VID)
    assert result["language_code"] == "pt-BR"  # same language as the automatic track, made by people
    assert result["auto_generated"] is False


def test_without_an_automatic_track_the_first_people_made_one_is_read(yt, youtube):
    youtube.tracks = youtube.tracks[:2]
    assert yt.get_transcript(VID)["language_code"] == "en"


def test_with_only_an_automatic_track_it_is_read_and_said_so(yt, youtube):
    youtube.tracks = youtube.tracks[2:]
    result = yt.get_transcript(VID)
    assert (result["language_code"], result["auto_generated"]) == ("pt", True)


def test_languages_are_tried_in_order_exact_code_first(yt, youtube):
    assert yt.get_transcript(VID, languages=["de", "en"])["language_code"] == "en"
    # "pt" exists only as the automatic track: an exact code beats a people-made variant.
    assert yt.get_transcript(VID, languages=["pt"])["language_code"] == "pt"


def test_a_language_matches_its_regional_variant(yt, youtube):
    youtube.tracks = youtube.tracks[:2]
    assert yt.get_transcript(VID, languages=["pt"])["language_code"] == "pt-BR"


def test_a_single_code_string_is_taken_as_a_list(yt, youtube):
    assert yt.get_transcript(VID, languages="en")["language_code"] == "en"


def test_a_missing_language_fails_with_what_is_available(yt, youtube):
    with pytest.raises(yt.TranscriptError) as info:
        yt.get_transcript(VID, languages=["de"])
    message = str(info.value)
    assert "no transcript in de" in message
    assert "pt-BR" in message and "pt (Portuguese (auto-generated), automatic)" in message
    assert "translate the text yourself" in message


def test_bad_language_codes_are_refused(yt, youtube):
    with pytest.raises(ValueError, match="language codes"):
        yt.get_transcript(VID, languages=["", " "])


# ── Text, pages and cache ────────────────────────────────────────────────────


def test_text_is_joined_with_whitespace_normalized(yt, youtube):
    result = yt.get_transcript(VID)
    assert result["text"] == "Olá, hoje vamos falar de música e de como compor uma canção nova"
    assert result["next_offset"] is None
    assert result["total_chars"] == len(result["text"])


def test_timestamps_put_the_time_on_each_line(yt, youtube):
    lines = yt.get_transcript(VID, timestamps=True)["text"].splitlines()
    assert lines == ["[0:00] Olá, hoje vamos falar de música", "[0:04] e de como compor", "[1:02:05] uma canção nova"]


def test_pages_cover_the_text_without_splitting_words(yt):
    text = " ".join(f"word{i:04d}" for i in range(1000))  # 8999 characters
    pieces, offset = [], 0
    while offset is not None:
        part = yt.page(text, offset, 1000)
        assert len(part["text"]) <= 1000
        assert not part["text"].startswith(" ") and not part["text"].endswith(" ")
        pieces.append(part["text"])
        offset = part["next_offset"]
    assert " ".join(pieces) == text


def test_max_chars_is_clamped_and_a_bad_offset_refused(yt):
    text = "a" * 5000
    assert len(yt.page(text, 0, 10)["text"]) == yt.MIN_MAX_CHARS
    with pytest.raises(ValueError, match="offset must be between 0 and 5000"):
        yt.page(text, 5001, 1000)
    with pytest.raises(ValueError):
        yt.page(text, -1, 1000)


def test_reading_on_reuses_the_fetched_transcript(yt, youtube):
    yt.get_transcript(VID)
    yt.get_transcript(f"https://youtu.be/{VID}", offset=10)
    yt.search_transcript(VID, "canção")
    assert youtube.listed == [VID]


def test_a_different_choice_is_fetched_again(yt, youtube):
    yt.get_transcript(VID)
    yt.get_transcript(VID, languages=["en"])
    assert youtube.listed == [VID, VID]


# ── Search ───────────────────────────────────────────────────────────────────


def test_search_ignores_case_and_accents_and_gives_times(yt, youtube):
    result = yt.search_transcript(VID, "MUSICA")
    assert result["total_matches"] == 1
    match = result["matches"][0]
    assert (match["time"], match["start_seconds"]) == ("0:00", 0.0)
    assert match["text"] == "Olá, hoje vamos falar de música e de como compor"


def test_search_finds_a_phrase_split_across_snippets(yt, youtube):
    result = yt.search_transcript(VID, "como compor uma cancao")
    assert [m["time"] for m in result["matches"]] == ["0:04"]


def test_search_limits_results_and_refuses_an_empty_query(yt, youtube):
    youtube.tracks = [Track("English", "en", True, [(float(i), "again") for i in range(80)])]
    result = yt.search_transcript(VID, "again", max_results=500)
    assert result["total_matches"] == 80 and len(result["matches"]) == yt.MAX_SEARCH_RESULTS
    with pytest.raises(ValueError, match="query"):
        yt.search_transcript(VID, "   ")


def test_list_transcripts_reports_the_tracks_and_the_spoken_language(yt, youtube):
    result = yt.list_transcripts(VID)
    assert result["original_language"] == "pt"
    assert [t["language_code"] for t in result["transcripts"]] == ["en", "pt-BR", "pt"]
    assert result["transcripts"][2] == {
        "language": "Portuguese (auto-generated)", "language_code": "pt", "auto_generated": True}


# ── YouTube's failures ───────────────────────────────────────────────────────


def test_youtube_failures_become_short_errors(yt, monkeypatch):
    ytapi = pytest.importorskip("youtube_transcript_api")
    yt.clear_cache()
    monkeypatch.setattr(yt, "_api", lambda: FakeApi(error=ytapi.TranscriptsDisabled(VID)))
    with pytest.raises(yt.TranscriptError) as info:
        yt.get_transcript(VID)
    assert str(info.value) == f"TranscriptsDisabled for video {VID}: Subtitles are disabled for this video"
    assert "github" not in str(info.value).lower()


def test_a_blocked_network_points_to_the_proxy_setting(yt, monkeypatch):
    ytapi = pytest.importorskip("youtube_transcript_api")
    monkeypatch.setattr(yt, "_api", lambda: FakeApi(error=ytapi.IpBlocked(VID)))
    with pytest.raises(yt.TranscriptError, match="YOUTUBE_MCP_PROXY"):
        yt.list_transcripts(VID)


def test_an_unreachable_youtube_is_reported(yt, monkeypatch):
    requests = pytest.importorskip("requests")
    pytest.importorskip("youtube_transcript_api")
    monkeypatch.setattr(yt, "_api", lambda: FakeApi(error=requests.ConnectionError("no route")))
    with pytest.raises(yt.TranscriptError, match="Could not reach YouTube"):
        yt.list_transcripts(VID)


def test_the_proxy_variable_configures_the_client(yt, monkeypatch):
    pytest.importorskip("youtube_transcript_api")
    monkeypatch.setenv(yt.PROXY_ENV, "http://proxy.local:8080")
    api = yt._api()
    assert api._fetcher._proxy_config.http_url == "http://proxy.local:8080"


# ── The MCP server ───────────────────────────────────────────────────────────


def test_the_server_exposes_documented_async_tools(yt, youtube):
    pytest.importorskip("mcp.server.fastmcp")
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("youtube")
    for function in yt.TOOLS:
        assert asyncio.iscoroutinefunction(function)
        mcp.tool()(function)
    tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    assert set(tools) == {"list_transcripts", "get_transcript", "search_transcript"}
    schema = tools["get_transcript"].inputSchema
    assert schema["required"] == ["video"]
    assert set(schema["properties"]) == {"video", "languages", "timestamps", "offset", "max_chars"}
    for name in schema["properties"]:
        assert schema["properties"][name].get("description"), name

    result = asyncio.run(mcp.call_tool("get_transcript", {"video": VID, "languages": ["en"]}))
    assert "Hello" in result[0][0].text


def test_a_failed_call_is_an_mcp_error_not_a_transcript(yt, youtube):
    pytest.importorskip("mcp.server.fastmcp")
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError

    mcp = FastMCP("youtube")
    for function in yt.TOOLS:
        mcp.tool()(function)
    with pytest.raises(ToolError, match="no transcript in de"):
        asyncio.run(mcp.call_tool("get_transcript", {"video": VID, "languages": ["de"]}))


def test_the_plugin_is_in_the_catalog():
    plugin = next(a for a in list_assets("mcp_plugin") if a["id"] == "youtube_mcp")
    assert plugin["connector_id"] == "youtube"
    assert plugin["platforms"] == ["windows", "linux", "macos"]
    with zipfile.ZipFile(plugin["_zip"]) as zf:
        assert {"server.py", "transcripts.py", "requirements.txt", "README.md"} <= set(zf.namelist())
