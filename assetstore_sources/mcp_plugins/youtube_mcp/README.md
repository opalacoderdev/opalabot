# youtube_mcp

An MCP server (stdio) that lets an agent read what is said in a YouTube video:
it lists a video's transcripts (subtitles), reads one a page at a time, and
finds where words are said. It needs no Google account and no API key: it
reads the same transcripts the YouTube player shows.

## Tools

| Tool | What it does |
| --- | --- |
| `list_transcripts` | The video's transcripts: language, code, and whether YouTube made it automatically |
| `get_transcript` | The transcript text, in pages (`offset` / `next_offset`), optionally with a time on each line |
| `search_transcript` | Each place a phrase is said, with its time and the surrounding text; case and accents are ignored |

Every tool takes a video link (watch, `youtu.be`, shorts, embed, live,
youtube-nocookie) or the 11-character video id. Channel and playlist links, and
links to other sites, are refused rather than guessed at.

## Which transcript is read

- With `languages` (for example `["pt", "en"]`), each code is tried in order.
  An exact code is preferred to a variant of the same language (`pt` also
  matches `pt-BR`), and a transcript made by people to an automatic one. When
  none matches, the call fails and lists the transcripts the video has.
- Without `languages`, the video's spoken language is read: YouTube makes its
  automatic transcript in that language, and a transcript made by people in
  the same language is preferred to it.
- There is no translation option. YouTube offers machine-translated
  transcripts, but it answers every request for one with HTTP 429 ("too many
  requests") while the untranslated transcript of the same video loads, so the
  option would only ever fail. The agent reads the transcript in its language
  and translates the text itself.

Every answer names the language read and whether it is automatic (speech
recognition, so names and technical terms may be wrong).

A transcript is fetched once and kept for 10 minutes (16 at most), so reading
the next page or searching the same video sends no new request.

## Errors

A failed call is reported as a failed tool call with a short reason: no
transcript in the requested language (with the ones available), subtitles
disabled, video unavailable or age-restricted, YouTube unreachable, or
YouTube blocking requests.

## YouTube blocking requests

YouTube refuses transcript requests from many cloud and VPN addresses, and
from any address after many requests in a short time. On a home connection
this is rare. If it happens, wait, or route the requests through a proxy: set
the environment variable `YOUTUBE_MCP_PROXY` of the connector (Connectors
panel, environment) to the proxy URL, for example
`http://user:password@proxy.example.com:8080`.

## Security

The server only reads public YouTube pages; it has no access to any account.
OpalaBot registers it with the approval policy "always", like every plugin:
each call asks you first. Since it only reads public data, you may switch the
connector's approval to "Follow the chat mode" in the Connectors panel.

## Requirements

`mcp` and `youtube-transcript-api` (installed into the plugin's own virtual
environment by OpalaBot). Network access to YouTube.
