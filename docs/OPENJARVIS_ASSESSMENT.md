# OpenJarvis assessment

Inspected: github.com/open-jarvis/OpenJarvis, commit 7a012ddb75e1 (22 December 2026), by reading its README, package metadata, module layout and the event, tool, capability, approval, injection and network-guard source. It was not installed or run.

**Decision:** SHADOW is an independent package that adapts small, verified parts. It does not embed the framework.

| Area | What exists | Decision |
|---|---|---|
| Purpose | Local-first: Ollama and local models by default, cloud when needed | Opposite of SHADOW's online-only reasoning |
| Dependencies | Core install includes `datasets`, `pyarrow` and the PostHog analytics SDK (analytics off by default) | Too heavy for 8 GB of RAM |
| Python | 3.11 to 3.13; the laptop had 3.10 | SHADOW carries its own 3.12 |
| Permissions | Role-based policy, open by default unless `default_deny` is set | Rewritten: deny by default, exact-argument approvals |
| Approvals | SQLite store with tiers and remembered decisions | Idea kept, rewritten with argument hashes, single use, expiry and crash states |
| Injection scanner, network guard | Good pure-Python fallbacks | Adapted in `shadow/security.py`, see NOTICE |
| Agents, tools, events | Registry, event bus, tool specification | Same concepts, smaller implementation |
| Windows control, wake word, HUD approvals, Telegram pairing | Missing or not suited | Built independently |
| Also included | Crypto-mining modules and training code | Not used |

**Licence:** Apache-2.0. The licence text and a notice of changes are included.
