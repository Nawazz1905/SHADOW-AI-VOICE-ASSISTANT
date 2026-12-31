# Shadow, an AI voice assistant

Shadow is a voice-first personal AI assistant for Windows that talks like a friend, not a robot. She opens apps, plays music, plans your day, tracks workouts and deadlines, and works from Telegram too. Built in Python on free AI models, with her memory stored on your own laptop.

## What she does

- **Talks.** Say "Shadow", then speak normally. You can interrupt her. Speak any language, she answers in English; in text she answers in English or Hinglish, like you.
- **Uses the laptop.** Opens and closes apps, tabs and sites, controls volume, brightness and windows, clicks and types on request, and explains what is on your screen.
- **Plays music.** One song, a mix, or your own playlist, and she checks that sound really comes out.
- **Teaches on a whiteboard.** "Teach me this" turns a topic, or the question on your screen, into a drawn lesson: automata, parsing tables, trees. Say "next", "go back" or "why?".
- **Circle and ask.** Press Ctrl+Alt+A, draw a box around anything on the screen and ask about it. Only that part is looked at.
- **Live subtitles.** "Turn on subtitles" puts English text over a video in another language, a few seconds behind. It uses the laptop's sound, never the microphone.
- **Job radar.** Each morning she sends new internships and first jobs that fit your skills, with a short reason. Openings come from public feeds and from companies' own career pages, and she looks again whether each is still open.
- **Career assistant.** Reviews your resume, reads job descriptions, tailors a resume per job, writes mails to HR, cover letters and LinkedIn notes, fills in application forms, tracks applications and follow-ups. You see every mail in full, and nothing goes out without your yes.
- **Placement coach.** Practice questions that adapt to your weak areas, mock interviews with a history, cloud roadmaps, a week plan and a weekly career report.
- **Research reports.** "Make a proper report on ..." gives a Word file and a PDF with a cover, sections, tables and numbered sources.
- **Showcase mode.** She introduces herself to visitors, shows how she works and answers questions, while everything private stays hidden.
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

## Things to say

| Say | What happens |
|---|---|
| "Teach me shift reduce parsing" | A lesson on the whiteboard, step by step |
| "Teach me this" | The same for the question on your screen |
| "Let me circle something" or Ctrl+Alt+A | Draw a box, then type or say your question |
| "Telugu subtitles" / "stop subtitles" | Live English subtitles; naming the language helps |
| "My skills are Python and Java", "find jobs for me" | Openings that fit, with links |
| "Check my resume", or paste a job description | What to fix; what they want and how well you match |
| "Tailor my resume for job one" | Word and PDF, made only from facts in the resume you sent her, plus what is missing |
| "Interview me for job one" | A practice interview with scores |
| "Mail HR for job one" | Finds the published address, writes the mail, attaches the resume, shows you everything and asks once |
| "Apply for job one" | Fills in the form and leaves your questions and the submit button to you |
| "I applied to Example Labs for the cloud role", "show my applications" | The tracker, with a follow-up reminder after a week |
| "Practise SQL", "what are my weak areas?" | Five questions, checked twice before you get them |
| "Show my cloud security roadmap", "make a placement plan" | Steps, projects and certificates; tasks in your planner |
| "Make a proper report on ... by morning" | A professional report as Word and PDF, with sources |
| "Mute yourself, I'm writing an exam" | On the laptop she neither listens nor speaks until you say unmute |
| "Send me a chill playlist" | A YouTube playlist link on your phone |
| "Do some research on solar panels", "what's the update?" | Searches the web in the background; progress comes from the real task list |
| "I want jobs in the cloud field" | Openings in that field, now and every morning |
| "Play the trailer of Andhadhun", "play the first one" | The video on YouTube |
| "Close everything and open yourself" | Closes your windows; terminals and Claude stay |
| "Keep clicking save registration until it goes through" | Presses it again and again, with a limit, and never a button that pays, sends or deletes |
| "Watch me do this, call it attendance", then "do attendance" | Learns your clicks once and repeats them; passwords are skipped |
| "Turn my idea into a client pitch" | A one-page Word file with prices to start from and honest risks |
| "Open Chrome and read my recent mails" | Reads the list from the Gmail page |
| "Start showcase" / "stop showcase" | She presents herself, private things hidden |
| "Test the New Year countdown" | A preview; the real one starts at 11:50 PM on 31 December |
| "Play my workout playlist", "wake me at 7", "open my calendar" | Everyday orders |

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
- Free models have limits and make mistakes, so replies can be slow or wrong at times. Lessons about automata and parsing traces are checked by the program, other lessons only by a second AI.
- Subtitles are a rough help, not a transcript. Hindi worked well in tests; Telugu usually gives the meaning but gets some lines wrong.
- While subtitles are on, short pieces of the laptop's sound go to the speech provider. They stop by themselves after three hours, or after six quiet minutes.
- Job listings come from the public feeds of [Himalayas](https://himalayas.app) and [Remotive](https://remotive.com), and from the public career feeds of about forty companies.
- HR mails need your own Gmail connection. She uses only addresses that are published, never guesses one, and sends at most ten a day.
- A second AI checks resumes, letters and mails against your own facts. It catches a lot, not everything, so read them before you say yes.
- She does not operate LinkedIn, Naukri and similar sites, does not solve CAPTCHAs and never logs in for you.
- Reports are only as good as the pages they cite. Check prices and dates that matter to you.
- This is a personal project, built for one Windows laptop. It has not been tested on others.

## Credits

Parts of `shadow/security.py` are adapted from OpenJarvis, Apache License 2.0. See [NOTICE](NOTICE).
