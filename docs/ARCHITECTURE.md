# Architecture

One background process (`shadow run`), one small widget process, and a Chrome window for the HUD that can be closed at any time.

```
Voice   Telegram   HUD / floating core
   \        |        /
        SHADOW Core  ---- Memory, search, graph
   (chat, tasks, schedules, review)
        |            |
  Agent runs     AI gateway ---- free providers only
        |            |
   Action engine   Vault (Windows DPAPI)
        |
      Tools: files, apps, browser, web, mail, calendar, video, health
        |
  SQLite: tasks, actions, audit
```

| Module | Responsibility |
|---|---|
| `core.py` | Conversations, agent loop, delegation, review, schedules, recovery |
| `actions.py` | The only way to run a tool: permission, approval, once-only execution, verification |
| `agents.py` | 14 roles (Core and 13 specialists), each with its own list of permitted tools |
| `gateway.py` | Provider choice, failover, quotas, redaction, private-data rule |
| `vault.py`, `auth.py` | Encrypted keys; PIN and Telegram pairing |
| `memory.py`, `tasks.py`, `backup.py` | Layered memory and search; task board; backup, export, restore |
| `tools_*.py`, `browser.py`, `google_tools.py`, `youtube.py`, `vision.py` | Capabilities |
| `voice.py`, `telegram.py`, `server.py`, `widget.py`, `ui/` | Ways to talk to SHADOW |

**Rules that hold everywhere**

- Decisions use a tool's declared risk and arguments, never model output.
- An approval covers one exact set of arguments, once, for a limited time.
- After reading outside content, an agent's changes need approval, with a few harmless exceptions. This follows delegated work too.
- An action interrupted by a crash is checked or reported as uncertain. It is never repeated.
- An agent's state is saved before each step, so it can wait for approval, a provider or the internet across restarts.
- Below 600 MB of free memory only one urgent task runs; below 900 MB, one task.
