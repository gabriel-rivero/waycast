# waycast

A KRunner control surface for local **agent harnesses**. Press `Alt+Space`, type
`wc <task>`, and drive a persistent agent that can actually act — install packages,
inspect a repo's build, react to a mic being connected — instead of a chat toy that
only answers questions.

First harness: **OpenCode** (already installed on this machine), with a **Command Code**
adapter as an alternative. The runner is harness-agnostic; Hermes/OpenClaw adapters are
planned.

## Why not just an LLM runner?

Inline KRunner LLM plugins (`krunner-llm`, "LLM Runner") are great for trivia and
useless for work: no tools, no sessions, no continuity, nothing to approve. `waycast`
is the missing control surface over an agent harness that already has tools, sessions,
permissions, and MCP.

## How it works

```
Alt+Space ─▶ KRunner ─▶ waycast D-Bus runner ─▶ router ─▶ OpenCode server
                                                        (sessions, tools, approvals)
```

- The runner is a ~D-Bus service (`org.kde.waycast.runner`) implementing
  `org.kde.krunner1` (`Match`/`Run`/`Actions`/`Teardown`) — no C++ build.
- It talks to the running OpenCode background server through the authenticated
  `opencode api` client, so it never stores credentials.
- `Match` is read-only and fast (`/status`, `/sessions` are cached); actions launch
  the harness in a terminal that stays open (`--hold`), never a window that vanishes.
- The harness owns session state. waycast only remembers the active session id.

## Requirements

- KDE Plasma 6 / KRunner 6
- `python-dbus` and `python-gobject` (present on CachyOS/Arch KDE)
- [OpenCode](https://opencode.ai) installed; its background service running
  (`opencode service status`)
- A terminal: Konsole, Alacritty, Kitty, WezTerm, or xterm

## Install (user-local)

```sh
./packaging/install.sh
```
Installs `~/.local/bin/waycast-runner`, the KRunner metadata under
`~/.local/share/krunner/`, and a D-Bus activation service; reloads the bus and
restarts KRunner. No root.

Verify without the GUI:

```sh
busctl --user call org.kde.waycast.runner /waycast org.kde.krunner1 Match s 'wc /status'
```

## Harnesses

waycast is a control surface, not an agent. Pick the harness in
`~/.config/waycast/config.toml`:

| adapter | What you get |
|---|---|
| `opencode` (default) | Live sessions, approvals, forms, synthetic events, transcript TUI |
| `commandcode` | Headless `cmd -p`, a local session registry, per-directory `--continue` continuity |
| `command` | Any CLI harness via templates; local session registry |
| `hermes` | Preset: `hermes chat -q` / `hermes --continue` |
| `openclaw` | Preset: `openclaw agent exec` / `openclaw resume` |

```toml
[harness]
adapter = "opencode"   # or "commandcode"

[commandcode]
yolo = false           # allow tools in headless Command Code (no confirmation!)
```

Command Code's headless mode blocks file writes and shell by default; `yolo = true`
enables them with no interactive approval. Events on the Command Code adapter are queued
and delivered on the next task (there is no live session to resume).

### Any CLI harness (Hermes, OpenClaw, …)

If a harness has a CLI, wire it with the `command` adapter — no vendor-specific code.
`hermes` and `openclaw` are built-in presets; `[command]` overrides any template:

```toml
[harness]
adapter = "hermes"     # or "openclaw", or "command"

[command]
generate = "hermes chat -q {prompt}"
task = "hermes chat -q {prompt}"
transcript = "hermes --continue"
```

`{prompt}` is always passed as a single argument and `{cwd}` is the session directory.
First-class adapters can be added later once a harness exposes a stable API; until then
this keeps waycast honest instead of guessing at someone else's flags.

### Forms

Pending forms appear in `wc /status` with an **Open transcript** action. Multi-field forms
are answered in the harness transcript; KRunner results are not a form UI, so waycast
does not pretend otherwise.

## Usage

Type `wc` in KRunner to see the hint. Default trigger is `wc`.

| Query | Effect |
|---|---|
| `wc <task>` | Send to the active session (create one if none) and open the harness in a terminal |
| `wc /new [title]` | Create a session in the active project |
| `wc /sessions` | List recent sessions; Enter makes one active |
| `wc /switch <n\|id\|title>` | Set the active session |
| `wc /status` | Running sessions, pending approvals, pending forms |
| `wc /approvals` | Pending permission requests as Approve/Deny results |
| `wc /events` | List configured event-bridge rules |
| `wc /transcript` | Open the active session's transcript (OpenCode TUI) |
| `wc /ask <question>` | One-shot answer, copied to the clipboard (not a session) |
| `wc /stop` | Interrupt the active session |

Sessions are per project directory, so "check the build on that repo" is a session in
that repo. Approvals and permission prompts happen in the harness's own terminal.

### Approvals

When the harness asks for permission, `/status` and `/approvals` show it as two results:
`✓ Approve …` (Enter approves once) and `✗ Deny …` (Enter rejects). The approve result
also exposes an **Approve always** action in the result's action menu. The runner never
auto-approves; you always make the call.

### One-shot answers

`wc /ask <q>` calls the harness statelessly, copies the answer to the clipboard (KDE
Klipper, or `wl-copy`/`xclip` if present), saves it to
`~/.local/state/waycast/last-answer.md`, and shows a notification. It does not touch the
active session.

### Event bridge

Turn system events into agent tasks. Rules live in `~/.config/waycast/events.toml`:

```toml
[[rule]]
name = "usb-mic"
kind = "device"
match = "mic"
prompt = "A microphone was connected ({device}). Make it the default input."
```

Send an event from a script, build hook, or CI job:

```sh
waycast-event send --kind build --status failed --directory "$PWD" --message "cargo build failed"
```

Watch device events (user service, no root):

```sh
systemctl --user enable --now waycast-watch.service
```

Events become injected messages in a per-directory **"waycast events"** session; with
`resume = true` the agent starts on them. That is how a mic can be auto-configured or a
failed build can be investigated without you typing anything. `wc /events` lists the
rules; `waycast-event send --dry-run` shows what would be sent.

### Environment

| Variable | Default | Purpose |
|---|---|---|
| `WAYCAST_TRIGGER` | `wc` | KRunner prefix (also edit `X-Plasma-Runner-Syntaxes` if you change it) |
| `WAYCAST_DIR` | `$HOME` | Default project directory for new sessions |
| `WAYCAST_TERMINAL` | auto-detect | Force a terminal binary |
| `WAYCAST_HARNESS` | `opencode` | Force the adapter (`opencode` / `commandcode`) |
| `WAYCAST_CMD` | auto-detect | Path to the `cmd` binary |
| `WAYCAST_CC_YOLO` | `false` | Allow tools in headless Command Code |

Set these where the Plasma session sees them, e.g. `~/.config/environment.d/waycast.conf`,
then log out/in.

## Multi-session model

- **Source of truth:** the harness. OpenCode stores sessions, transcripts, permissions,
  and events; waycast is a view.
- **Context:** a session carries a directory (repo/project), so tasks and builds map to
  the right workspace.
- **Active session:** stored in `~/.local/state/waycast/state.json`; `/switch` changes it,
  `/new` creates one, `wc <task>` continues it.
- **Concurrency:** the harness serializes per session; the runner does not spawn its own
  workers. `/status` shows what is running.
- **Long output:** the terminal handoff stays open (`--hold`), so nothing is lost.
- **Persistence:** sessions survive runner/KRunner restarts.

## Safety

- The runner never grants tools; it defers to the harness permission engine.
- No auto-approval. Do not run the harness in a permissive mode unattended.
- Approvals/forms surfaced as KRunner actions are on the roadmap.

## Status / roadmap

Phase 1: D-Bus runner, router grammar, OpenCode adapter, session switching, terminal
handoff, tests.

Phase 2: pending approvals as per-result KRunner actions, `/ask` one-shot answers copied
to the clipboard, `/status` with pending forms.

Phase 3: the event bridge — `waycast-event send/watch/rules`, per-directory event
sessions, a systemd user watcher, and `/events`.

Phase 4: harness adapters — Command Code (`cmd -p`, local session registry,
`--continue` continuity) and adapter selection via config/env.

Phase 5 (this): generic command-template adapter (Hermes/OpenClaw/any CLI), `PKGBUILD`,
and CI.

Next: publish, then first-class adapters for harnesses that expose stable APIs.

## Credits

The D-Bus runner pattern follows `Batushn/krunner-claude` (MIT).

## License

MIT — see `LICENSE`.
