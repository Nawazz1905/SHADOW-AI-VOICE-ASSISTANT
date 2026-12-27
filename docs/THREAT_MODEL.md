# Threat model

**Protected:** accounts, keys, files, private memories, the laptop, and the owner's name on anything sent outside.

| Threat | Defence | What remains |
|---|---|---|
| Instructions hidden in pages, mail or files | Content is fenced and scanned; the run is marked and its changes need approval. The mark stays with replies, memories, tasks and jobs, so it also counts in later messages. Private data plus outside content blocks addresses that a model made up | A misleading summary is still possible, and search words do reach the search engine. Read previews before approving |
| Compromised or confused agent | Fixed tool list per agent, denied by default; mail and YouTube use separate Google sign-ins | An agent can misuse the tools it has, within approval rules |
| Forged or replayed approval | Bound to an argument hash, single use, expires; browser approvals also to the form as shown; self-changes only on the laptop; widening access needs the PIN | Someone at your unlocked laptop can approve. Lock Windows, or use Guest Mode |
| Stolen Telegram account | Pairing code, private chat only, PIN for sensitive actions and for every camera picture, five tries, revocation, lockdown. Changes to SHADOW's own code stay on the laptop | By your choice, a paired phone can get screenshots and files from allowed folders without the PIN. A thief holding your unlocked phone could too, and could read messages the bot sends you. Revoke the phone in Integrations |
| Telegram reading private details | Notices carry no private details; the rest is sent only when you press Show or tick full details | Your chats with the bot, and what you ask to see, including files, screenshots and room pictures, do pass through Telegram and stay in the chat until you delete them |
| Somebody else talking to SHADOW | Optional voiceprint, made only with your consent and stored encrypted; other voices count as guests | Recordings and good imitations can fool it, and very short remarks cannot be judged. It never replaces the PIN |
| Files, voice notes and forwarded messages on Telegram | Read by a separate short-lived process with limits; their text counts as outside content and never as your order; copies are deleted after 30 days | Their content is sent to the AI providers you allowed. A misleading document can still mislead a summary |
| Remembered faces | Only with a yes and the PIN; an encrypted number pattern instead of photos; checked only when you ask; deleted in Security | Look-alikes, bad light and photos of a photo can fool it, so it never unlocks anything |
| SHADOW writing first | Only to your paired phone, at most three times a day, never at night, and "stop texting me first" ends it | Such a message shows a personal detail on your lock screen |
| Switching between AI providers | Only those you allowed for private data receive it; you are told on Telegram | A backup model can be weaker; the same rules and approvals apply to it |
| Secrets sent to an AI provider | Known key formats, card numbers and passwords in common wording are removed first; files that usually hold credentials are closed to agents | **A filter, not a guarantee.** Unusual wording, pictures and unusual file names get through |
| Someone reading the drive | Keys are encrypted; deleted text is overwritten in the database; old backups can be replaced | **Memories, conversations and backups are not encrypted.** Anyone using your Windows account, or holding the unencrypted drive, can read them |
| Key theft | Windows DPAPI encryption; keys never reach agents, logs or prompts | Malware running as your Windows user could decrypt them |
| Hostile website reaching the HUD | Loopback only, one-time login, strict cookie, Host and Origin checks, content policy | Same-user malware, as above |
| Requests to the home network | Addresses checked and pinned; redirects rechecked; browser requests filtered | The browser resolves names itself, so a small rebinding window remains in the browser tool |
| Harmful commands | Every command shows its exact text and needs approval, and so does creating any file that could be run; a standing permission ends when the project changes; clean environment; the whole process tree is stopped on timeout and by lockdown | **Commands are not sandboxed.** The check that a command leaves SHADOW's own files alone catches usual ways of writing a path, not every trick; hidden commands get a warning. Windows Home has no Windows Sandbox. An approved command has your rights |
| Surprise costs | No paid provider exists in the code; "no billing" must be confirmed per key; a billing reply switches the provider off | SHADOW cannot see a provider's billing page. Never add a card |
| Log tampering | Hash-chained audit log checked at start | Someone with file access could rebuild the whole chain |
| Drive failure | Exports for copying elsewhere | Backups are on the same drive |

## Mouse and keyboard (use_laptop)

What a window shows can be written by a stranger, so the model only proposes steps and `shadow/hands.py` decides. Out of reach: password fields, card numbers, windows about money, terminals, security windows, password managers, Claude and SHADOW itself. Anything named like send, post, buy, delete, allow or OK, and Enter outside a browser's search field, becomes a request that waits for the owner's yes and is bound to that window, button and text. After outside text was read, only the owner's literal words are the goal. Moving the mouse, lockdown, 14 steps or 150 seconds end it. The names of buttons and texts of the front window go to the AI in use.

Remaining risk: a button with a harmless name that does something harmful. Buttons without a name are never pressed. `tell_me_when` looks at the screen every 3 minutes, only after an order and for 2 hours at most.
