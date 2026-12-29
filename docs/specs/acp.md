# `opalabot acp`: the agent in an ACP editor

`opalabot acp` serves the agent over the **Agent Client Protocol v1** (JSON-RPC 2.0,
one message per line, on stdin/stdout), so an editor that speaks ACP can hold the
chat. It is a third way to reach the same turn engine (`agent_stdin.handle_run`),
beside the window and the terminal; `opalabot/acp_agent.py` only translates. The SDK
is the official `agent-client-protocol` (Apache-2.0).

An editor is configured with the command `opalabot` and the argument `acp`. A model
must be registered first (the window, `opalabot --cli` or `opalabot setup local`).

Written in the `opalabotcli` repository and brought here on 2026-12-29. Checked with
the SDK's own client, not yet with a real editor, nor on Windows and macOS.

## What it does

- **Offered:** `initialize` (`loadSession`, `promptCapabilities.image` and
  `embeddedContext`, `mcpCapabilities.http`, `sessionCapabilities.list`, `delete` and `title`),
  `session/new`, `session/load` (replays the chat's user and assistant
  messages), `session/list` (needs `cwd`), `session/prompt`, `session/cancel`,
  and `session/request_permission` for tool permissions and plan approvals.
- **Renaming and deleting:** `session/set_title` (a draft of ACP) and
  `session/delete` take a session of any project, open or not. The answer to a
  rename has the title as stored, on one line, and the automatic title no longer
  comes. A deletion is final and takes the messages, the working memory and the
  archive of the chat with it, never a file of the project. It is refused while
  the chat runs a turn, here or in another process. A session already gone is a
  success. A monitor that wakes a deleted chat stays, and its next wake-up
  fails saying so.
- **Session = chat.** `cwd` selects the project registered for that folder; a
  folder holding `.opalabot/` is imported, any other one gets a new project
  (as `opalabot --here`), with the catalog's default model. The session id is
  the chat id.
- **One turn at a time per process.** A `session/prompt` while another turn runs
  is refused with an error that says so; a client that needs two
  turns at once starts a second `opalabot acp`.
- **Session MCP servers** (stdio and http) are connected when the session opens,
  and a server that cannot be reached fails `session/new` with the reason. They
  are never written to the user's connector registry, are visible only to their
  session's turns, and their tools follow the session's permission mode.
- **Prompt content:** text; images (attached as the REPL attaches them);
  `resource_link` to a local file (attached: documents extracted, images
  compressed; another link is named in the prompt); embedded text resources
  (quoted with their URI) and blobs (attached). Another block type is an error.
- **Updates sent:** `agent_message_chunk` (answer; the final response adds only
  what the stream did not show; warnings and errors are shown in it, marked),
  `agent_thought_chunk` (reasoning and the engine's notices), `tool_call` /
  `tool_call_update` (id, tool name, kind, status, path locations, result
  preview). A plan approval is a permission request of kind `switch_mode`, with
  the plan as its text.
- **Not answered over ACP v1:** free-text questions (`ask_question`), secret
  prompts and interactive terminal commands. The tool fails at once with the
  reason, so the model goes on without an answer nobody gave.
- **The stdout channel carries only protocol.** Descriptors 0 and 1 are moved to
  private ones at start; descriptor 1 then goes to stderr and 0 to the null
  device, so neither a stray print nor a command the agent runs can reach the
  client's stream (`opalabot/acp_stdio.py`).
- **Config options** (`acp_options.py`), returned by `session/new` and
  `session/load`, accepted in their `configOptions`, and changed with
  `session/set_config_option`: `model` (category `model`), `worker_model` and
  `prompt_profile` (`model_config`), `effort` (`thought_level`), `mode`
  (`mode`). `default` clears a per-chat choice. `prompt_profile` is published
  only when the model is in the catalog, and `effort` only when a model of the
  chat reasons. Model, worker model and effort belong to the chat; the mode is
  the project's; the prompt profile is the model's catalog entry, so it changes
  for every chat that uses the model. A change applies from the next turn. The
  mode cannot change while a turn of the project runs (an error says so).
  Session modes (`session/set_mode`) are not published.
- **`config_option_update`, `available_commands_update` and
  `session_info_update`** are sent for every open session when a command, a turn
  or another session changed what the client was last told. After `session/new`
  they always follow its response.
- **Commands.** `available_commands_update` lists the commands, aliases and
  skills of the project. A prompt that is only `/name arguments` runs the
  command and answers with its output, without a model; its yes/no questions are
  `session/request_permission`. A skill is a turn. Commands that open, switch or
  delete chats and projects (`/clear`, `/load`, `/list`, `/delete`,
  `/clear_project_data`, `/exit` and their aliases) are not listed and are
  refused: the client does that with sessions. A command sent with other content
  is refused.
- **Usage.** `usage_update` carries the tokens in the main agent's context and
  the window's size, during the turn and after `session/load`. It is not sent
  while the window's size is unknown, and carries no cost.
- **Title.** After its first answered turn a session is titled by the chat's
  model; the title arrives as `session_info_update`, after the turn's response.
- **Client files** (`text_files.py`). With `fs.readTextFile` / `fs.writeTextFile`,
  the file tools (`read_file`, `read_content_pos`, `diff_files`, `write_file`,
  `edit_file`, `write_content_pos`, `replace_content_range`) use the client for
  the project's files, except `.opalabot/` and `.git/`. A client error is the
  tool's error; the disk is never read instead. `search_code`, `find_symbol`,
  `code_outline`, document extraction, commands and the files restored after a
  compaction still see the **saved** files, and a file that exists only as an
  unsaved buffer is not found.
- **Plan.** `plan` carries the agent's task list each time the model updates it
  with `update_task_list` (whole list, status per step; the priority ACP
  requires is always `medium`, since the agent sets none). The tool is the
  `tasks` feature, off by default: `/features +tasks` turns it on for a model.
  The list is not stored, so `session/load` does not replay it.
- **No window tools.** The reply surface is `client` (`agent_stdin.REPLY_SURFACE_CLIENT`):
  the agent does not get the tools that read or move OpalaBot's window
  (`get_editor_state`, `open_file`, ...), even while a window is open.

## Not supported

Client terminals, `session/resume`, `session/set_mode`, audio and `sse` MCP servers.
