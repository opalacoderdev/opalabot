"""Google Docs, Sheets and Slides for an agent: the logic behind ``server.py``.

Kept free of the MCP SDK so it can be tested with ``googleapiclient``'s
``HttpMockSequence`` and no server. ``server.py`` registers the public
functions below as MCP tools.

OAuth scopes: documents, spreadsheets, presentations (read and edit those
files) and drive.readonly (find files, read comments). There is no full
``drive`` scope, so nothing here can delete, move or share a file.

Setup (once):
1. In Google Cloud Console enable the Google Docs, Sheets, Slides and Drive APIs,
   create an OAuth client of type "Desktop app" and download its JSON.
2. Save it as ``credentials.json`` in the data folder (``~/.google_workspace_mcp``
   by default, or the folder named by GOOGLE_WORKSPACE_MCP_HOME).
3. Run ``python server.py --auth`` once. A browser opens to authorize the account
   and the token is saved next to credentials.json, readable only by you.
"""

from __future__ import annotations

import os
import re
import stat
import uuid
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("GOOGLE_WORKSPACE_MCP_HOME") or Path.home() / ".google_workspace_mcp")
CREDENTIALS_FILE = DATA_DIR / "credentials.json"
TOKEN_FILE = DATA_DIR / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
    "https://www.googleapis.com/auth/drive.readonly",
]

_API_VERSIONS = {"docs": "v1", "sheets": "v4", "slides": "v1", "drive": "v3"}
_KIND_MIME = {
    "document": "application/vnd.google-apps.document",
    "spreadsheet": "application/vnd.google-apps.spreadsheet",
    "presentation": "application/vnd.google-apps.presentation",
}
_MIME_KIND = {mime: kind for kind, mime in _KIND_MIME.items()}
_MAX_SEARCH_RESULTS = 50
_DEFAULT_MAX_CHARS = 50000

_services: dict[str, Any] = {}


class NotAuthorized(RuntimeError):
    pass


# ── authorization ────────────────────────────────────────────────────────────

def _save_token(creds) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    try:
        TOKEN_FILE.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def authorize() -> None:
    """Run the browser consent flow and store the token. Used by ``--auth`` only."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CREDENTIALS_FILE.is_file():
        raise SystemExit(f"credentials.json not found at {CREDENTIALS_FILE}. See the setup steps in the README.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
    _save_token(flow.run_local_server(port=0))
    print(f"Authorized. Token saved to {TOKEN_FILE}")


def _credentials():
    """Stored credentials, refreshed if needed. Never opens a browser: a tool call must not block on consent."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    server = Path(__file__).resolve().with_name("server.py")
    if not TOKEN_FILE.is_file():
        raise NotAuthorized(
            f"Google Docs/Sheets/Slides are not authorized yet. Put credentials.json in {DATA_DIR} "
            f"and run `python {server} --auth` once."
        )
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if not creds.valid:
        if not (creds.expired and creds.refresh_token):
            raise NotAuthorized("The saved Google token is unusable. Run the server with --auth again.")
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise NotAuthorized(f"Google rejected the saved token ({exc}). Run the server with --auth again.") from exc
        _save_token(creds)
    return creds


def _service(api: str):
    if api not in _services:
        from googleapiclient.discovery import build

        _services[api] = build(api, _API_VERSIONS[api], credentials=_credentials(), cache_discovery=False)
    return _services[api]


def _execute(request) -> dict:
    """Run a request, turning Google's HTTP errors into one readable line."""
    from googleapiclient.errors import HttpError

    try:
        return request.execute()
    except HttpError as exc:
        status = getattr(getattr(exc, "resp", None), "status", "?")
        raise RuntimeError(f"Google API error {status}: {exc._get_reason()}") from None


# ── pure helpers ─────────────────────────────────────────────────────────────

def file_id(value: str) -> str:
    """Accept an id or a docs.google.com / drive.google.com URL and return the id."""
    value = (value or "").strip()
    match = re.search(r"/d/([A-Za-z0-9_-]{10,})", value) or re.search(r"[?&]id=([A-Za-z0-9_-]{10,})", value)
    if match:
        return match.group(1)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError(f"Not a Google file id or URL: {value!r}")
    return value


def _drive_query_literal(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def drive_query(query: str, kind: str) -> str:
    kind = (kind or "").strip().lower()
    if kind and kind not in _KIND_MIME:
        raise ValueError(f"kind must be one of: {', '.join(_KIND_MIME)} (or empty for all three).")
    mimes = [_KIND_MIME[kind]] if kind else list(_KIND_MIME.values())
    clauses = ["trashed = false", "(" + " or ".join(f"mimeType = '{m}'" for m in mimes) + ")"]
    if query.strip():
        literal = _drive_query_literal(query.strip())
        clauses.append(f"(name contains {literal} or fullText contains {literal})")
    return " and ".join(clauses)


def _paragraph_text(paragraph: dict) -> str:
    return "".join(el["textRun"].get("content", "") for el in paragraph.get("elements", []) if "textRun" in el)


def _cell_text(cell: dict) -> str:
    parts = [_paragraph_text(el["paragraph"]).strip() for el in cell.get("content", []) if "paragraph" in el]
    return " ".join(p for p in parts if p).replace("|", "\\|")


def document_markdown(document: dict) -> str:
    """The body as Markdown-like text: headings, bullets and tables kept, styling dropped."""
    lists = document.get("lists", {})
    lines: list[str] = []
    for element in document.get("body", {}).get("content", []):
        if "paragraph" in element:
            paragraph = element["paragraph"]
            text = _paragraph_text(paragraph).rstrip("\n")
            style = paragraph.get("paragraphStyle", {}).get("namedStyleType", "")
            heading = re.fullmatch(r"HEADING_([1-6])", style)
            if style == "TITLE":
                text = "# " + text
            elif heading:
                text = "#" * int(heading.group(1)) + " " + text
            elif "bullet" in paragraph:
                bullet = paragraph["bullet"]
                level = bullet.get("nestingLevel", 0)
                levels = lists.get(bullet.get("listId", ""), {}).get("listProperties", {}).get("nestingLevels", [])
                ordered = level < len(levels) and "glyphType" in levels[level] and levels[level]["glyphType"] not in ("", "GLYPH_TYPE_UNSPECIFIED")
                text = "  " * level + ("1. " if ordered else "- ") + text
            lines.append(text)
        elif "table" in element:
            rows = element["table"].get("tableRows", [])
            for i, row in enumerate(rows):
                cells = [_cell_text(c) for c in row.get("tableCells", [])]
                lines.append("| " + " | ".join(cells) + " |")
                if i == 0:
                    lines.append("|" + "---|" * len(cells))
            lines.append("")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def _body_characters(document: dict) -> tuple[str, list[int]]:
    """The body's text and, for each character, its index in the document.

    Table cells are included, in reading order. The indices are what Docs API
    requests address (``insertText.location.index``).
    """
    chars: list[str] = []
    indices: list[int] = []

    def walk(content: list[dict]) -> None:
        for element in content:
            if "paragraph" in element:
                for run in element["paragraph"].get("elements", []):
                    if "textRun" not in run or "startIndex" not in run:
                        continue
                    for offset, ch in enumerate(run["textRun"].get("content", "")):
                        chars.append(ch)
                        indices.append(run["startIndex"] + offset)
            elif "table" in element:
                for row in element["table"].get("tableRows", []):
                    for cell in row.get("tableCells", []):
                        walk(cell.get("content", []))

    walk(document.get("body", {}).get("content", []))
    return "".join(chars), indices


def index_after_unique_text(document: dict, anchor: str) -> int:
    """The document index just after ``anchor``, which must occur exactly once."""
    if not anchor:
        raise ValueError("anchor must not be empty.")
    text, indices = _body_characters(document)
    positions = [m.start() for m in re.finditer(re.escape(anchor), text)]
    if len(positions) != 1:
        found = "does not occur" if not positions else f"occurs {len(positions)} times"
        raise ValueError(f"The anchor text {found} in the document; give a passage that occurs exactly once.")
    return indices[positions[0] + len(anchor) - 1] + 1


def _shape_text(element: dict) -> list[str]:
    texts: list[str] = []
    if "shape" in element:
        content = "".join(te["textRun"].get("content", "") for te in element["shape"].get("text", {}).get("textElements", []) if "textRun" in te)
        if content.strip():
            texts.append(content.strip())
    elif "table" in element:
        for row in element["table"].get("tableRows", []):
            cells = []
            for cell in row.get("tableCells", []):
                cells.append("".join(te["textRun"].get("content", "") for te in cell.get("text", {}).get("textElements", []) if "textRun" in te).strip())
            texts.append("| " + " | ".join(cells) + " |")
    elif "elementGroup" in element:
        for child in element["elementGroup"].get("children", []):
            texts.extend(_shape_text(child))
    return texts


def presentation_outline(presentation: dict) -> list[dict[str, Any]]:
    """Each slide's id, text boxes in order and speaker notes."""
    slides = []
    for number, slide in enumerate(presentation.get("slides", []), start=1):
        texts: list[str] = []
        for element in slide.get("pageElements", []):
            texts.extend(_shape_text(element))
        notes_page = slide.get("slideProperties", {}).get("notesPage", {})
        notes_id = notes_page.get("notesProperties", {}).get("speakerNotesObjectId")
        notes = ""
        for element in notes_page.get("pageElements", []):
            if element.get("objectId") == notes_id:
                notes = "\n".join(_shape_text(element))
        slides.append({"number": number, "objectId": slide.get("objectId"), "texts": texts, "notes": notes})
    return slides


def _check_values(values: Any) -> list[list[Any]]:
    if not isinstance(values, list) or not all(isinstance(row, list) for row in values):
        raise ValueError("values must be a list of rows, each row a list of cell values, e.g. [[\"Name\", \"Total\"], [\"Ana\", 3]].")
    return values


def _truncate(text: str, max_chars: int) -> tuple[str, bool]:
    max_chars = max(1, int(max_chars))
    return text[:max_chars], len(text) > max_chars


# ── Drive ────────────────────────────────────────────────────────────────────

def search_files(query: str = "", kind: str = "", max_results: int = 20) -> list[dict[str, Any]]:
    """Find Google Docs, Sheets and Slides files by name or content, most recently modified first.

    `kind` is "document", "spreadsheet", "presentation", or empty for all three.
    Returns id, name, kind, modifiedTime and webViewLink (the URL to open it).
    """
    response = _execute(_service("drive").files().list(
        q=drive_query(query, kind),
        pageSize=max(1, min(int(max_results), _MAX_SEARCH_RESULTS)),
        orderBy="modifiedTime desc",
        fields="files(id,name,mimeType,modifiedTime,webViewLink)",
        supportsAllDrives=True,
        includeItemsFromAllDrives=True,
    ))
    return [
        {"id": f["id"], "name": f.get("name", ""), "kind": _MIME_KIND.get(f.get("mimeType", ""), f.get("mimeType", "")),
         "modifiedTime": f.get("modifiedTime", ""), "webViewLink": f.get("webViewLink", "")}
        for f in response.get("files", [])
    ]


def list_comments(file_id_or_url: str, include_resolved: bool = False) -> list[dict[str, Any]]:
    """The comments on a Doc, Sheet or Slides file, with the text they refer to and their replies."""
    response = _execute(_service("drive").comments().list(
        fileId=file_id(file_id_or_url),
        pageSize=100,
        includeDeleted=False,
        fields="comments(id,content,resolved,createdTime,author/displayName,quotedFileContent/value,"
               "replies(content,author/displayName))",
    ))
    comments = []
    for c in response.get("comments", []):
        if c.get("resolved") and not include_resolved:
            continue
        comments.append({
            "id": c.get("id"), "author": c.get("author", {}).get("displayName", ""), "content": c.get("content", ""),
            "quoted": c.get("quotedFileContent", {}).get("value", ""), "resolved": bool(c.get("resolved")),
            "createdTime": c.get("createdTime", ""),
            "replies": [{"author": r.get("author", {}).get("displayName", ""), "content": r.get("content", "")}
                        for r in c.get("replies", [])],
        })
    return comments


# ── Docs ─────────────────────────────────────────────────────────────────────

def _document_url(document_id: str) -> str:
    return f"https://docs.google.com/document/d/{document_id}/edit"


def read_document(document_id: str, max_chars: int = _DEFAULT_MAX_CHARS) -> dict[str, Any]:
    """Read a Google Doc as Markdown-like text (headings, bullets, tables). Accepts an id or URL."""
    doc_id = file_id(document_id)
    document = _execute(_service("docs").documents().get(documentId=doc_id))
    text, truncated = _truncate(document_markdown(document), max_chars)
    return {"documentId": doc_id, "title": document.get("title", ""), "text": text, "truncated": truncated,
            "url": _document_url(doc_id)}


def create_document(title: str, text: str = "") -> dict[str, Any]:
    """Create a new Google Doc in the user's Drive, optionally with initial plain text."""
    if not title.strip():
        raise ValueError("title is required.")
    created = _execute(_service("docs").documents().create(body={"title": title}))
    doc_id = created["documentId"]
    if text:
        _execute(_service("docs").documents().batchUpdate(documentId=doc_id, body={"requests": [
            {"insertText": {"endOfSegmentLocation": {}, "text": text}}]}))
    return {"documentId": doc_id, "title": title, "url": _document_url(doc_id)}


def append_to_document(document_id: str, text: str) -> dict[str, Any]:
    """Append plain text at the end of a Google Doc. Start `text` with a newline to begin a new paragraph."""
    if not text:
        raise ValueError("text must not be empty.")
    doc_id = file_id(document_id)
    _execute(_service("docs").documents().batchUpdate(documentId=doc_id, body={"requests": [
        {"insertText": {"endOfSegmentLocation": {}, "text": text}}]}))
    return {"documentId": doc_id, "appended_chars": len(text), "url": _document_url(doc_id)}


def insert_text_after(document_id: str, anchor: str, text: str) -> dict[str, Any]:
    """Insert plain text right after a passage of a Google Doc.

    `anchor` is text copied from read_document's output (without Markdown markers such as '#' or '- ')
    and must occur exactly once in the document. Start `text` with a newline to put it in a new paragraph.
    """
    if not text:
        raise ValueError("text must not be empty.")
    doc_id = file_id(document_id)
    docs = _service("docs").documents()
    index = index_after_unique_text(_execute(docs.get(documentId=doc_id)), anchor)
    _execute(docs.batchUpdate(documentId=doc_id, body={"requests": [
        {"insertText": {"location": {"index": index}, "text": text}}]}))
    return {"documentId": doc_id, "inserted_at_index": index, "url": _document_url(doc_id)}


def replace_text_in_document(document_id: str, find: str, replace: str, match_case: bool = True) -> dict[str, Any]:
    """Replace every occurrence of `find` with `replace` in a Google Doc. Formatting around it is kept."""
    if not find:
        raise ValueError("find must not be empty.")
    doc_id = file_id(document_id)
    response = _execute(_service("docs").documents().batchUpdate(documentId=doc_id, body={"requests": [
        {"replaceAllText": {"containsText": {"text": find, "matchCase": bool(match_case)}, "replaceText": replace}}]}))
    changed = (response.get("replies") or [{}])[0].get("replaceAllText", {}).get("occurrencesChanged", 0)
    return {"documentId": doc_id, "occurrences_changed": changed, "url": _document_url(doc_id)}


# ── Sheets ───────────────────────────────────────────────────────────────────

def _spreadsheet_url(spreadsheet_id: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"


def list_sheets(spreadsheet_id: str) -> dict[str, Any]:
    """A spreadsheet's title and its sheets (tabs) with their sizes. Accepts an id or URL."""
    sid = file_id(spreadsheet_id)
    data = _execute(_service("sheets").spreadsheets().get(
        spreadsheetId=sid, fields="properties/title,sheets/properties(sheetId,title,index,gridProperties)"))
    sheets = []
    for sheet in data.get("sheets", []):
        props = sheet.get("properties", {})
        grid = props.get("gridProperties", {})
        sheets.append({"title": props.get("title"), "sheetId": props.get("sheetId"),
                       "rows": grid.get("rowCount"), "columns": grid.get("columnCount")})
    return {"spreadsheetId": sid, "title": data.get("properties", {}).get("title", ""), "sheets": sheets,
            "url": _spreadsheet_url(sid)}


def read_range(spreadsheet_id: str, range: str, max_rows: int = 500) -> dict[str, Any]:
    """Read cell values in A1 notation (e.g. "Sheet1!A1:D20", or just "Sheet1"). Values as displayed."""
    sid = file_id(spreadsheet_id)
    data = _execute(_service("sheets").spreadsheets().values().get(spreadsheetId=sid, range=range))
    rows = data.get("values", [])
    limit = max(1, int(max_rows))
    return {"range": data.get("range", range), "values": rows[:limit], "rows_returned": min(len(rows), limit),
            "truncated": len(rows) > limit}


def write_range(spreadsheet_id: str, range: str, values: list[list[Any]]) -> dict[str, Any]:
    """Write rows of values starting at a range in A1 notation (e.g. "Sheet1!B2").

    Values are entered as if typed by the user, so "=SUM(A1:A3)" becomes a formula and "3" a number.
    """
    sid = file_id(spreadsheet_id)
    result = _execute(_service("sheets").spreadsheets().values().update(
        spreadsheetId=sid, range=range, valueInputOption="USER_ENTERED", body={"values": _check_values(values)}))
    return {"updatedRange": result.get("updatedRange"), "updatedCells": result.get("updatedCells", 0)}


def append_rows(spreadsheet_id: str, range: str, values: list[list[Any]]) -> dict[str, Any]:
    """Append rows after the last row of the table found in `range` (e.g. "Sheet1!A:D")."""
    sid = file_id(spreadsheet_id)
    result = _execute(_service("sheets").spreadsheets().values().append(
        spreadsheetId=sid, range=range, valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
        body={"values": _check_values(values)}))
    updates = result.get("updates", {})
    return {"updatedRange": updates.get("updatedRange"), "updatedRows": updates.get("updatedRows", 0)}


def create_spreadsheet(title: str, sheet_titles: list[str] | None = None) -> dict[str, Any]:
    """Create a new Google Sheets spreadsheet, optionally naming its sheets (tabs)."""
    if not title.strip():
        raise ValueError("title is required.")
    body: dict[str, Any] = {"properties": {"title": title}}
    if sheet_titles:
        body["sheets"] = [{"properties": {"title": name}} for name in sheet_titles]
    created = _execute(_service("sheets").spreadsheets().create(body=body, fields="spreadsheetId"))
    sid = created["spreadsheetId"]
    return {"spreadsheetId": sid, "title": title, "url": _spreadsheet_url(sid)}


# ── Slides ───────────────────────────────────────────────────────────────────

def _presentation_url(presentation_id: str) -> str:
    return f"https://docs.google.com/presentation/d/{presentation_id}/edit"


def read_presentation(presentation_id: str) -> dict[str, Any]:
    """Read a Google Slides presentation: each slide's text boxes in order and its speaker notes."""
    pid = file_id(presentation_id)
    presentation = _execute(_service("slides").presentations().get(presentationId=pid))
    return {"presentationId": pid, "title": presentation.get("title", ""),
            "slides": presentation_outline(presentation), "url": _presentation_url(pid)}


def create_presentation(title: str) -> dict[str, Any]:
    """Create a new, empty Google Slides presentation."""
    if not title.strip():
        raise ValueError("title is required.")
    created = _execute(_service("slides").presentations().create(body={"title": title}))
    pid = created["presentationId"]
    return {"presentationId": pid, "title": title, "url": _presentation_url(pid)}


def add_slide(presentation_id: str, title: str = "", body: str = "", position: int = -1) -> dict[str, Any]:
    """Add a slide with the "Title and body" layout. `body` lines become separate paragraphs.

    `position` is the 0-based place among the slides; -1 adds it at the end.
    """
    pid = file_id(presentation_id)
    suffix = uuid.uuid4().hex[:12]
    slide_id, title_id, body_id = f"s_{suffix}", f"t_{suffix}", f"b_{suffix}"
    create: dict[str, Any] = {
        "objectId": slide_id,
        "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
        "placeholderIdMappings": [
            {"layoutPlaceholder": {"type": "TITLE", "index": 0}, "objectId": title_id},
            {"layoutPlaceholder": {"type": "BODY", "index": 0}, "objectId": body_id},
        ],
    }
    if int(position) >= 0:
        create["insertionIndex"] = int(position)
    requests: list[dict[str, Any]] = [{"createSlide": create}]
    if title:
        requests.append({"insertText": {"objectId": title_id, "text": title}})
    if body:
        requests.append({"insertText": {"objectId": body_id, "text": body}})
    _execute(_service("slides").presentations().batchUpdate(presentationId=pid, body={"requests": requests}))
    return {"presentationId": pid, "slideObjectId": slide_id, "url": _presentation_url(pid)}


def replace_text_in_presentation(presentation_id: str, find: str, replace: str, match_case: bool = True) -> dict[str, Any]:
    """Replace every occurrence of `find` with `replace` on every slide."""
    if not find:
        raise ValueError("find must not be empty.")
    pid = file_id(presentation_id)
    response = _execute(_service("slides").presentations().batchUpdate(presentationId=pid, body={"requests": [
        {"replaceAllText": {"containsText": {"text": find, "matchCase": bool(match_case)}, "replaceText": replace}}]}))
    changed = (response.get("replies") or [{}])[0].get("replaceAllText", {}).get("occurrencesChanged", 0)
    return {"presentationId": pid, "occurrences_changed": changed, "url": _presentation_url(pid)}


#: The functions server.py exposes as tools, in the order an agent reads them.
TOOLS = [
    search_files,
    list_comments,
    read_document,
    create_document,
    append_to_document,
    insert_text_after,
    replace_text_in_document,
    list_sheets,
    read_range,
    write_range,
    append_rows,
    create_spreadsheet,
    read_presentation,
    create_presentation,
    add_slide,
    replace_text_in_presentation,
]
