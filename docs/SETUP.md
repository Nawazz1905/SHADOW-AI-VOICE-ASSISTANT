# Setting up SHADOW

Open SHADOW with the desktop shortcut or the floating purple core.

1. **PIN.** SHADOW asks for one first and stays closed until it is set. It asks again before anything that gives it more access.
2. **AI key.** AI Providers. Start with Groq: it covers chat and speech recognition. Create a key at console.groq.com/keys, do not add a payment card, tick "This account has no billing", then Save and test. Groq answers first because it is the fastest; Gemini and NVIDIA step in when its free limits are used up.
3. **Private data.** Mail, files, memories, screen pictures and voice recordings are sent to a provider only if you tick "May receive private data" for it. Google may use free-tier content to improve its products.
4. **Folders.** Projects, then allow the folders agents may see, and scan.
5. **Telegram.** Message @BotFather, send `/newbot`, copy the token into Integrations, create a pairing code and send it to your bot as `/pair 12345678`. You get short notices there; press Show for the rest. Telegram itself can read whatever a bot sends, so full details are off unless you tick them in Integrations.
6. **From your phone.** In Telegram you can ask for a file from an allowed folder, a screenshot, or a picture of the room, for example "send me a pic of my room". The camera must be allowed under Voice or Security in the HUD, takes one picture per request, and asks for your PIN on the phone. The laptop must be on, awake and online; pictures of the screen are not possible while Windows is locked.
7. **Browser.** SHADOW uses Chrome for everything it opens. Tell it "use Edge from now on" to change that. Its own browser window has a separate profile, so it is not signed in to your accounts.
8. **Microphone.** Use the Mic button. A green dot on the floating core means the microphone is on. Say "Shadow", wait for "Listening", then talk normally. After an answer you have 8 seconds to go on without the name, up to eight times. Talk over SHADOW, or say "stop", to interrupt it. If the HUD says "Mic problem", the microphone is muted in Windows; the button next to it switches it on again. Voice needs a provider that may receive private data.
   **Your voice (optional).** Under Voice you can enrol your voice. Only an encrypted voiceprint is kept, never the recordings, and you can delete it there. Other voices are then treated as guests. A good imitation can fool it, so it never replaces the PIN.
9. **Google (optional).** At console.cloud.google.com create a project without billing. Enable the Gmail, Calendar, Google Classroom and YouTube Data APIs. Set up the consent screen for External users, add every account you want to connect as a test user, create an OAuth client of type "Desktop app" and download its JSON file. Load it in Integrations and press Connect. Gmail, Calendar and Classroom are connected separately and may be different accounts; use the university account for Classroom. A school or company may block this for its accounts; only its administrator can allow it. SHADOW never sees your Google password. While the project is in testing, Google asks you to sign in again about every 7 days.
10. **YouTube (optional).** You must create the Google account and channel yourself, because Google requires human verification. Then connect it and turn on the daily routine under Tasks. YouTube keeps API uploads private until it has audited your Google project.

**Everyday phrases that work without AI:** "screenshot bhejo", "what's on my screen" (looks once), "open YouTube", "play lofi on YouTube", "close all Chrome tabs", "brief me", "text me", "stop texting me first", "show your settings", status, tasks, "bench press, 40 kg, 3 sets, 10 reps", pause the YouTube agent, new topic, danger mode, guest mode, lockdown.

**Protocols:** say "make a study mode protocol: set the volume low and open VS Code". After that "study mode" does it.

**Free limits:** when one is reached, SHADOW goes on with the next AI you allowed, tells you on Telegram (at most every 30 minutes) and returns to the first by itself.

**Deleting what SHADOW knows:** Memory deletes single memories. Security deletes all conversations, sets how long they are kept, and replaces old backups, which would otherwise still hold deleted text. Exports, and the earlier file versions in `data\file-checkpoints`, you delete yourself.

**Rebuild the environment:** the Python environment and the speech models are not in Git. In a fresh copy of the project run `build_env.ps1`, then `install.ps1`. To rebuild here, stop SHADOW and rename `.venv` first.

**Remove:** run `uninstall.ps1`. Your data stays in `data` unless you add `-DeleteMyData`.

**Tests:** `.venv\Scripts\python.exe check.py`
