# Shadow, an AI voice assistant

Shadow is a voice-first personal AI assistant for Windows that talks like a friend, not a robot. She opens apps, plays music, plans your day, tracks workouts and deadlines, and works from Telegram too. Built in Python on free AI models, with her memory stored on your own laptop.

## What she does

- **Talks.** Say "Shadow", then speak normally. You can interrupt her. Speak any language, she answers in English; in text she answers in English or Hinglish, like you.
- **Uses the laptop.** Opens and closes apps, tabs and sites, controls volume, brightness and windows, clicks and types on request, and explains what is on your screen.
- **Plays music.** One song, a mix, or your own playlist, and she checks that sound really comes out.
- **Runs your day.** Planner, reminders, timers, event calendar, assignments, workouts, water, spending, habits and flashcards.
- **Works from your phone.** Through your own private Telegram bot: ask questions, get screenshots, send orders, approve requests.
- **Remembers.** Facts you mention stay in a local database that you can read and delete.
- **Has a team.** One core and 13 specialist agents for research, coding, documents, study and more, each with a fixed list of tools.

## How she works

```
Voice   Telegram   HUD / floating core
   \        |        /
        Shadow Core  ---- memory, search
            |
     Specialist agents ---- AI gateway: Groq, Gemini, NVIDIA, OpenRouter
            |
      Action engine: permission, approval, audit
            |
     Apps, files, browser, calendar, music
```

- **Free models only.** When one provider reaches its free limit, the gateway moves to the next one.
- **Honest by design.** The program checks what was really done before she may say that it was done.
- **Local first.** The app listens only on `127.0.0.1`. API keys are encrypted with Windows DPAPI.
- **Safe by default.** Your own direct order counts as the approval. What she wants to do by herself, or after reading outside content, needs your yes. Text from web pages and files is never treated as an order.

More in [Architecture](docs/ARCHITECTURE.md) and the [threat model](docs/THREAT_MODEL.md).

## Built with

Python 3.12, aiohttp, SQLite, sherpa-onnx (wake word, voiceprint and her Piper voice), Playwright, Windows UI Automation, and plain HTML, CSS and JavaScript for the interface.

## Try it

You need Windows 11, any Python 3 to start with, and a free API key, for example from Groq.

```powershell
git clone https://github.com/Nawazz1905/SHADOW-AI-VOICE-ASSISTANT.git
cd SHADOW-AI-VOICE-ASSISTANT
.\build_env.ps1
.\install.ps1
```

`build_env.ps1` downloads about 700 MB: Python, the packages and the speech models. `install.ps1` makes a desktop shortcut and starts Shadow when you sign in; use `-NoStartup` to skip that. Then follow [Setup](docs/SETUP.md).

Run the tests with `.venv\Scripts\python.exe check.py`.

## Good to know

- She sends what you say, and what you ask her to look at, to the AI providers you allow. Some free plans may use that data to improve their products.
- Memories and conversations are stored unencrypted on your laptop.
- Free models have limits and make mistakes, so replies can be slow or wrong at times.
- This is a personal project, built for one Windows laptop. It has not been tested on others.

## Credits

Parts of `shadow/security.py` are adapted from OpenJarvis, Apache License 2.0. See [NOTICE](NOTICE).
