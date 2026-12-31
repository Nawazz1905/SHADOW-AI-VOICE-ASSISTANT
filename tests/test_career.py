"""The career assistant: resume, job descriptions, mails to HR, forms, tracker, practice, roadmaps, reports, and the mistakes from the evening of 30 December."""
import asyncio
import datetime as dt
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shadow import boards, documents, outreach, report
from shadow import career as cv
from shadow import core as core_module
from shadow.voice import Voice, mend
from test_clock_and_handy import core  # noqa: F401
from test_core import make  # noqa: F401
from test_december_28_chat import say

RESUME = ("KABIR RAO\nkabir@example.com | +91 98765 43210 | github.com/kabir-demo\nEducation: BTech Computer Science, CGPA 8.1\nProjects: Library manager in Python and SQLite with 12 screens, a weather page on AWS S3\n"
          "Skills: Python, SQLite, AWS, Linux, Git. Volunteer at the tech club.")
JD = ("Cloud Support Intern at Example Cloud, Hyderabad. About the role: we are looking for a student.\nResponsibilities: answer tickets, watch systems, write notes for the team and learn from the engineers every day.\n"
      "Requirements: AWS, Linux, Terraform. Preferred: Python. Eligibility: BTech 2027 batch. Stipend 20000. How to apply: send your resume to hr@examplecloud.com before the last date.") + " We care for people." * 5
READ = {"title": "Cloud Support Intern", "company": "Example Cloud", "location": "Hyderabad", "eligibility": ["BTech 2027 batch"], "skills": [{"name": "AWS", "also": ["Amazon Web Services"], "must": True}, {"name": "Linux", "must": True}, {"name": "Terraform", "must": True}, {"name": "Python", "must": False}],
        "duties": ["answer tickets"], "pay": "20000", "deadline": "2027-02-01"}
BODY = "Hello,\n\nI'm Kabir Rao, a computer science student. I built a library manager in Python and SQLite and put a weather page on AWS S3. My resume is attached, and I'd be glad to talk.\n\nRegards,\nKabir Rao"
JOB = {"title": "Cloud Support Intern", "company": "Example Cloud", "url": "https://examplecloud.com/jobs/1", "text": JD}


def brain(core, *answers):  # noqa: F811
    asked, left = [], list(answers)

    async def chat(messages, tools=None, **k):
        if "untrue" in messages[0]["content"]:
            return {"content": json.dumps({"untrue": [u for u in core.untrue if u in messages[1]["content"].split("text to check")[-1]]})}
        asked.append(messages)
        one = left.pop(0) if left else "{}"
        return {"content": one if isinstance(one, str) else json.dumps(one)}
    core.gateway.chat = chat
    return asked


@pytest.fixture
def me(core, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(documents, "output_folder", lambda *a: tmp_path)
    core.db.kv_set("resume", {"text": RESUME, "ts": time.time(), "name": "resume.pdf"})
    core.mails, core.untrue = [], []

    async def mail_file(to, subject, body, path=None):
        core.mails.append((to, subject, body, path))
        return "id"
    monkeypatch.setattr(core.google, "mail_file", mail_file)
    monkeypatch.setattr(core.google, "status", lambda a: "connected")

    async def create(settings, name, kind, content, cover=None):
        path = tmp_path / f"{re.sub(r'[^\w -]', '', name)}.{kind}"
        path.write_text(content, "utf8")
        return path
    monkeypatch.setattr(documents, "create", create)
    real = asyncio.sleep
    monkeypatch.setattr(outreach.asyncio, "sleep", lambda s: real(0))
    return core


# -- resume and job description -----------------------------------------------------
def test_a_job_description_is_read_and_matched_by_rule(me):
    brain(me, READ)
    told = say(me, JD, "telegram")
    assert "Cloud Support Intern at Example Cloud" in told and "Your match: 71%" in told and "doesn't show: Terraform" in told and "BTech 2027 batch" in told
    assert me.db.kv_get("career_jd")["contact"] == "hr@examplecloud.com"
    assert "Your match: 71%" in say(me, "do i fit this job", "telegram")  # read once, not twice


def test_words_are_matched_whole():
    assert not cv.spelled("Java", "JavaScript") and not cv.spelled("C", "C++ and C#") and cv.spelled("C++", "knows C++.") and not cv.spelled("", "x")
    assert cv.match([{"name": "AWS", "also": ["Amazon Web Services"], "must": True}], "amazon web services")[0] == 100 and cv.match([], "x")[0] == 0


def test_who_they_are_comes_from_the_resume(me):
    who = me.career.person()
    assert who["name"] == "Kabir Rao" and who["email"] == "kabir@example.com" and who["phone"].replace(" ", "") == "+919876543210" and who["github"] == "github.com/kabir-demo" and who["linkedin"] == ""


def test_a_version_for_a_role_is_kept_and_listed(me):
    brain(me, {"resume": RESUME, "changes": ["AWS first"], "missing": ["Kubernetes"]})
    assert "cloud version is ready" in say(me, "make a cloud version of my resume", "telegram")
    assert "- cloud (" in say(me, "show my resumes", "telegram") and "no version with that name" in say(me, "send me the java resume", "telegram")


def test_a_review_adds_what_a_rule_can_see(me):
    brain(me, {"score": 6, "good": ["clear"], "weak": [{"problem": "No results", "fix": "Say what came out"}], "rewrite": [{"old": "never in there at all, really", "new": "x"}]})
    told = say(me, "check my resume", "telegram")
    assert "6 of 10" in told and "no LinkedIn link" in told and "Say what came out" in told and "Stronger wording" not in told


def test_nothing_works_without_a_resume(core):  # noqa: F811
    for text in ("check my resume", "make a cloud version of my resume"):
        assert "need your resume" in say(core, text, "telegram")


def test_what_they_tell_for_applications(me):
    assert "2027" in say(me, "my graduation year is 2027", "telegram") and "Hyderabad" in say(me, "i want to work in hyderabad or remote", "telegram")
    assert me.career.me()["cities"] == ["Hyderabad", "Remote"]


# -- mails to HR -----------------------------------------------------------------------
def ready(core, *more):  # noqa: F811
    core.db.kv_set("jobs_last", [JOB])
    return brain(core, {"resume": RESUME, "changes": [], "missing": []}, *(more or [{"subject": "Cloud Support Intern, Kabir Rao", "body": BODY}]))


def pending(core):  # noqa: F811
    return core.db.all("SELECT * FROM actions WHERE tool='send_applications' ORDER BY created DESC")


def test_a_mail_is_shown_in_full_and_waits_for_one_yes(me):
    ready(me)

    async def run():
        told = await me.handle("mail hr for job one", "telegram", "chat")
        for _ in range(20):
            await asyncio.sleep(0)
        return told
    told = asyncio.run(run())
    assert "To: hr@examplecloud.com" in told and BODY in told and not me.mails
    rows = me.outreach.waiting()
    a = {"mails": rows[0]["id"], "check": me.outreach.stamp(rows)}
    preview = me.engine.tools["send_applications"].preview(a)
    assert BODY in preview and "hr@examplecloud.com" in preview and "Kabir Rao - Resume" in preview  # the question itself holds every word
    out = asyncio.run(me.engine.request("send_applications", a, core_module.Context("core", "owner", "desktop")))
    assert out.status == "waiting" and not me.mails
    asyncio.run(me.outreach.send(a))
    assert [m[0] for m in me.mails] == ["hr@examplecloud.com"] and me.mails[0][3].is_file()
    row = me.outreach.find("Example Cloud")
    assert row["status"] == "applied" and row["follow"] == (me.outreach.today() + dt.timedelta(days=7)).isoformat()
    ready(me)
    assert "already mailed them" in say(me, "mail hr for job one", "telegram") and len(me.mails) == 1


def test_a_changed_mail_is_not_sent(me):
    ready(me)
    say(me, "mail hr for job one", "telegram")
    rows = me.outreach.waiting()
    a = {"mails": rows[0]["id"], "check": me.outreach.stamp(rows)}
    me.db.run("UPDATE mails SET body='something else' WHERE id=?", rows[0]["id"])
    with pytest.raises(RuntimeError, match="changed"):
        asyncio.run(me.outreach.send(a))
    a["check"] = me.outreach.stamp(me.outreach.waiting())
    Path(rows[0]["path"]).write_text("another resume", "utf8")
    with pytest.raises(RuntimeError, match="changed"):
        asyncio.run(me.outreach.send(a))
    assert not me.mails


def test_a_mail_claims_nothing_that_is_not_true(me):
    lie = {"subject": "x", "body": BODY.replace("SQLite", "Terraform", 1)}
    asked = ready(me, lie, lie, lie, lie)
    told = say(me, "mail hr for job one", "telegram")  # the sentence is cut, the honest rest stays
    assert "Terraform" not in told and "My resume is attached" in told and "Terraform" in asked[2][-1]["content"]
    all_lies = {"subject": "x", "body": "I built Terraform modules for a bank with 900 servers. I ran Terraform for 77 firms as well."}
    ready(me, *[all_lies] * 4)
    assert "couldn't write it honestly" in say(me, "mail hr for job one", "telegram") and not me.outreach.waiting()
    hope = {"subject": "x", "body": BODY.replace("My resume", "I haven't used Terraform yet and I'd like to learn it. My resume")}
    ready(me, hope)
    assert "haven't used Terraform" in say(me, "mail hr for job one", "telegram")
    gap = {"subject": "x", "body": BODY + " Call me at [phone number]."}
    ready(me, gap, {"subject": "x", "body": BODY})
    assert BODY in say(me, "mail hr for job one", "telegram")


def test_only_ten_mails_a_day(me):
    row = me.outreach.track("Old Firm", "Intern")
    for n in range(10):
        me.db.run("INSERT INTO mails(id,job,kind,addr,source,subject,body,path,status,created,sent) VALUES(?,?,?,?,?,?,?,?,'sent',?,?)", f"m{n}", row["id"], "mail", "a@b.co", "", "s", "b", "", time.time(), time.time())
    ready(me)
    say(me, "mail hr for job one", "telegram")
    assert me.outreach.left() == 0 and "limit" in say(me, "send the mails", "telegram") and not pending(me)


def test_an_address_is_published_or_there_is_none(me, monkeypatch):
    find = me.outreach.hr_address
    assert find("Write to careers@examplecloud.com or privacy@examplecloud.com", "Example Cloud", False) == "careers@examplecloud.com"
    assert find("privacy@examplecloud.com, someone@other.com", "Example Cloud", False) == "" and find("hr@elsewhere.com", "Example Cloud", False) == ""

    async def nothing(*a, **k):
        return []

    async def page(url):
        return url, "<p>Apply with the form.</p>"
    monkeypatch.setattr(outreach.tools_web, "search", nothing)
    monkeypatch.setattr(outreach.tools_web, "fetch", page)
    me.db.kv_set("jobs_last", [{**JOB, "text": "Python"}])
    brain(me)
    assert "publish no HR address" in say(me, "mail hr for job one", "telegram") and not me.outreach.waiting()


def test_a_closed_job_gets_no_mail(me, monkeypatch):
    async def closed(url):
        return False
    monkeypatch.setattr(boards, "still_open", closed)
    ready(me)
    assert "closed now" in say(me, "mail hr for job one", "telegram") and me.outreach.find("Example Cloud")["status"] == "closed"


def test_no_model_can_send(me):
    names = {t["function"]["name"] for t in me._tools("core", {"messages": [{"role": "user", "content": "apply for the job and send the mail to hr"}]}, core_module.Context("core"))}
    assert "applications" in names and not names & {"send_applications", "submit_application"}


def test_linkedin_is_only_written(me):
    brain(me, {"subject": "", "body": "Hi Asha, I'm Kabir, a student who works with AWS and Linux. I'd like to connect.", "body2": "Thanks for connecting. I built a weather page on AWS S3."})
    told = say(me, "write a linkedin message to Asha Rao at Example Cloud", "telegram")
    assert "Hi Asha" in told and "You send this one yourself" in told
    me.db.kv_set("jobs_last", [{**JOB, "url": "https://www.linkedin.com/jobs/view/1"}])
    brain(me, {"resume": RESUME, "changes": [], "missing": []})
    assert "you press apply there" in say(me, "apply for job one", "telegram")


def test_a_second_look_takes_out_what_nobody_said(me):
    ready(me, {"subject": "x", "body": BODY.replace("student.", "student at Example University.")}, {"subject": "x", "body": BODY.replace("Regards,\nKabir Rao", "Regards")})
    told = say(me, "mail hr for job one", "telegram")
    assert "University" not in told and "Regards,\nKabir Rao\n+91" in told
    me.untrue = ["based in Hyderabad"]
    wrong = {"subject": "x", "body": BODY.replace("My resume", "I am based in Hyderabad. My resume")}
    ready(me, wrong, {"subject": "x", "body": BODY})
    told = say(me, "mail hr for job one", "telegram")
    assert "based in" not in told and BODY in told
    ready(me, *[wrong] * 4)
    told = say(me, "mail hr for job one", "telegram")
    assert "based in" not in told and "My resume is attached" in told
    assert cv.neat("I am a_BTech student, hands\u2011on, see my_file.py") == "I am a BTech student, hands-on, see my_file.py"


# -- tracker ---------------------------------------------------------------------------------
def test_the_tracker(me):
    assert "applied" in say(me, "i applied to Example Labs for the cloud intern role", "telegram")
    assert "Example Labs, cloud intern" in say(me, "show my applications", "telegram") and "Example Labs" in say(me, "show my follow ups", "telegram")
    assert "Asha" in say(me, "the recruiter at Example Labs is Asha asha@examplelabs.com", "telegram") and me.outreach.find("example labs")["mail"] == "asha@examplelabs.com"
    assert "Yesss" in say(me, "i got an interview at Example Labs", "telegram") and "Interviews (1)" in say(me, "show my applications", "telegram")
    say(me, "mark Example Labs as rejected", "telegram")
    assert "No follow-ups" in say(me, "show my follow ups", "telegram")


def test_follow_ups_are_told_once_a_day(me):
    told = []

    async def notify(text, *a, **k):
        told.append(text)
    me.notify = notify
    now = me.planner.now().replace(hour=11)
    me.outreach.applied("Example Labs", "Intern", now.date() - dt.timedelta(days=8))
    for _ in range(3):
        asyncio.run(me.outreach.tick(now))
    asyncio.run(me.outreach.tick(now + dt.timedelta(days=1)))
    assert len(told) == 1 and "Example Labs" in told[0]


# -- forms, in a real browser --------------------------------------------------------------------
def test_a_real_form_is_filled_and_not_submitted(tmp_path):
    from playwright.async_api import async_playwright
    page_file, resume = tmp_path / "form.html", tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    page_file.write_text("""<form onsubmit="document.title='SENT';return false"><label>First Name * <input id=a required></label><label>Last Name * <input id=b required></label><label>Email * <input type=email id=c required></label>
<label>Phone <input type=tel id=d></label><label>Resume/CV * <input type=file id=e required></label><label>Do you need a visa? * <select id=f required><option value=''>-</option><option>Yes</option></select></label>
<label>Expected salary * <input id=g required></label><label><input type=checkbox id=h required> I agree to the terms *</label><input type=password id=p><button>Submit application</button></form>""", "utf8")
    who = {"name": "Kabir Rao", "email": "kabir@example.com", "phone": "+91 98765 43210", "linkedin": "", "github": ""}

    async def run():
        async with async_playwright() as p:
            for channel in ("chrome", "msedge"):
                try:
                    browser = await p.chromium.launch(channel=channel, headless=True)
                    break
                except Exception:
                    browser = None
            if not browser:
                pytest.skip("no browser")
            page = await browser.new_page()
            await page.goto(page_file.as_uri())
            told = await outreach.fill_form(page, who, {}, resume)
            now = await page.evaluate("() => [a.value,b.value,c.value,d.value,e.files.length,f.value,g.value,h.checked,p.value,document.title]")
            await browser.close()
            return told, now
    told, now = asyncio.run(run())
    assert now[:5] == ["Kabir", "Rao", "kabir@example.com", "+91 98765 43210", 1] and now[5:] == ["", "", False, "", ""]
    assert set(told["filled"]) == {"first name", "last name", "email", "phone", "resume"} and len(told["left"]) == 3


# -- openings from the companies themselves ----------------------------------------------------------
@pytest.mark.parametrize("title,text,want", [("SDE I Intern, Amazon University Talent Acquisition", "", True), ("Senior Cloud Engineer", "", False), ("Software Engineer II", "0-1 years", False), ("Cloud Engineer", "5+ years of experience", False), ("Cloud Engineer", "0-1 years of experience", True),
                                             ("Cloud Engineer", "A great team.", False), ("Sales Intern", "", False), ("Graduate Engineer Trainee", "", True), ("Security Analyst", "freshers welcome", True), ("Software Intern", "3 years needed", False)])
def test_who_counts_as_a_fresher(title, text, want):
    assert boards.fresher(title, text) is want


def test_closed_openings_are_noticed(monkeypatch):
    _, still_open = getattr(monkeypatch, "real_boards", (None, None))
    if still_open is None:
        import importlib
        still_open = importlib.reload(boards).still_open
    pages = {"https://a.example/job/123456789": "This position has been filled. " * 20, "https://b.example/job/1": "We hire. " * 60, "https://c.example/job/1": "x"}

    async def fetch(url):
        if "gone" in url:
            raise RuntimeError("the page answered with status 404")
        return url, f"<p>{pages[url]}</p>"
    monkeypatch.setattr(boards.tools_web, "fetch", fetch)
    assert [asyncio.run(still_open(u)) for u in [*pages, "https://gone.example/1"]] == [False, True, None, False]


# -- practice ---------------------------------------------------------------------------------------------
def question(n, answer="A", part="joins"):
    return {"part": part, "q": f"Question {n}?", "options": ["one", "two", "three", "four"], "answer": answer, "why": "because"}


def test_practice_asks_only_what_two_solutions_agree_on(me):
    brain(me, {"items": [question(n) for n in range(6)]}, {"answers": ["A", "B", "A", "A", "X", "A"]}, {"items": [question(n) for n in range(6, 8)]}, {"answers": ["A", "A"]})
    told = say(me, "practise sql", "telegram")
    assert "SQL practice, 5 questions" in told and "Question 1?" not in told
    asked = [i["q"] for i in me.db.kv_get("practice")["items"]]
    assert "Question 1?" not in asked and "Question 4?" not in asked and len(asked) == 5
    assert say(me, "a", "telegram").startswith("Right!") and "It's A: one" in say(me, "it's B", "telegram") and "Skipped" in say(me, "skip", "telegram")
    say(me, "option a", "telegram")
    assert "3 of 5 right in sql" in say(me, "one", "telegram")
    assert "sql: 60% right over 5" in say(me, "what are my weak areas", "telegram")


def test_weak_parts_come_first(me):
    for part, score in (("indexes", 0), ("joins", 10), ("transactions", 0)):
        me.prep.note("practice", "sql", part, "q", "A", score)
    chosen = me.prep.choose("sql")
    assert set(chosen[:2]) == {"indexes", "transactions"} and "joins" not in chosen
    assert me.prep.weakest()[0] == "sql"


def test_an_open_question_does_not_swallow_the_talk(me):
    me.db.kv_set("practice", {"topic": "sql", "items": [question(1)], "i": 0, "right": 0, "phone": True, "at": time.time()})
    assert me.prep.answer("what's the weather", "telegram") == "" and me.prep.answer("a", "voice") == "" and "Okay, no practice" in me.prep.answer("stop", "telegram")


# -- roadmap, plan, report -----------------------------------------------------------------------------------
def test_a_roadmap_ticks_what_the_resume_shows(me):
    told = say(me, "show my aws roadmap", "telegram")
    assert "✅ 2. AWS core services" in told and "🎓 3. AWS Certified Cloud Practitioner" in told and "🎓 8." in told
    assert "done" in say(me, "i finished step 4", "telegram") and "Congratulations" in say(me, "i passed the aws cloud practitioner exam", "telegram")
    assert "4 of 8 done" in say(me, "show my aws roadmap", "telegram")


def test_a_week_plan_lands_in_the_planner_once(me):
    assert "in your planner" in say(me, "make a placement plan", "telegram")
    count = lambda: me.db.one("SELECT count(*) AS n FROM plan")["n"]
    before = count()
    me.db.run("INSERT INTO plan(id,day,title,created) SELECT 'own1',day,'My own thing',created FROM plan LIMIT 1")
    say(me, "make a placement plan", "telegram")
    assert before >= 14 and count() == before + 1 and me.db.one("SELECT 1 FROM plan WHERE id='own1'")


def test_the_career_week(me):
    assert "Nothing to report" in say(me, "career report", "telegram")
    me.outreach.applied("Example Labs", "Intern")
    me.prep.note("interview", "cloud intern", "1", "Why cloud?", "I like it", 5, "Give an example")
    told = say(me, "career report", "telegram")
    assert "Applied: 1" in told and "5.0 of 10" in told and "Give an example" in say(me, "show my past interviews", "telegram")


# -- professional reports --------------------------------------------------------------------------------------
def test_a_report_keeps_only_what_a_source_says():
    text = "It costs 500 rupees [1]. It grew by 73% last year [2]. All good [9].\n\n| a | 73 |\n| b | 500 |"
    bad = report.unproven(text, "The price is 500 rupees")
    assert bad == {"73"} and report.cited(report.without(text, bad), {1, 2}) == "It costs 500 rupees [1]. All good.\n\n| b | 500 |"
    assert report.clean("so【4†L1】 it\u202fis [1][2]") == "so [4] it is [1, 2]"


def test_a_section_that_stops_in_the_middle_is_written_again():
    good, asked = "The pay is fair and rising in most cities [1]. " * 14 + "\n\n| a | b |\n|---|---|\n| 1 | 2 |", []
    good = good.strip()

    def own(*answers):
        left = list(answers)

        async def one(prompt, tokens):
            asked.append(tokens)
            return left.pop(0)
        return one
    cut, headless = good[:600] + " Broader listings record over", "| x | y |\n| z | w |\n\n" + good
    assert report.whole(good) and not report.whole(cut) and not report.whole(headless) and not report.whole(good + "\n\n### Next")
    assert asyncio.run(report.written(own(cut, good), "q")) == good and asked == [4000, 5500]
    kept = asyncio.run(report.written(own(cut, cut, cut), "q"))
    assert kept.endswith("[1].") and "record over" not in kept
    assert report.trimmed(headless).startswith("- x, y\n- z, w") and "| a | b |" in report.trimmed(headless)


def test_references_are_numbered_by_use():
    end = {"title": "T", "subtitle": "", "summary": "First [7].", "findings": [], "recommendations": [], "plan": [("Now", "Go")], "limits": ""}
    text = report.assemble(end, [{"heading": "One", "text": "Then [3, 7]."}], [{"n": 3, "title": "B", "url": "https://b.example/x", "text": ""}, {"n": 7, "title": "A", "url": "https://www.a.example/x", "text": ""}], [])
    assert "First [1]." in text and "Then [1, 2]." in text and "[1] A. a.example." in text and "[2] B. b.example." in text and "|---|---|\n| Now | Go |" in text


def test_word_and_pdf_with_a_cover(core, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(documents, "output_folder", lambda *a: tmp_path)
    paths = asyncio.run(report.files(core.settings, "Cloud jobs in 2027", "A test", "## Executive summary\n\nShort [1].\n\n| When | What |\n|---|---|\n| Now | Go |\n\n## References\n\n[1] A. https://a.example"))
    assert [p.suffix for p in paths] == [".docx", ".pdf"] and paths[1].read_bytes()[:5] == b"%PDF-"
    import docx
    file = docx.Document(str(paths[0]))
    assert "Cloud jobs in 2027" in "\n".join(p.text for p in file.paragraphs) and file.tables


# -- the evening of 30 December -----------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["mute yourself I'm writing exam", "Okay don't talk anything", "stop talking", "I am in my exam hall", "dont say anything", "be quiet for 2 hours"])
def test_mute_from_the_phone(core, text):  # noqa: F811
    told = say(core, text, "telegram")
    assert "Muted till" in told and core.silent() and core.hushed()
    assert "back" in say(core, "unmute", "telegram") and not core.silent() and not core.hushed()


@pytest.mark.parametrize("text", ["how do i stay quiet?", "don't talk to him about it", "mute the laptop", "remind me to stay quiet", "i was not writing the exam"])
def test_other_sentences_do_not_mute(text):
    assert not core_module.MUTE_HER.fullmatch(text)


def test_muted_means_no_microphone_and_no_word(core):  # noqa: F811
    v = Voice(core)
    core.settings.set("voice.wake_enabled", True)
    core.settings.set("voice.muted", False)
    assert v.wanted
    say(core, "be quiet for 1 hour", "telegram")
    assert not v.wanted and 3500 < core.db.kv_get("silent_until") - time.time() < 3700
    asyncio.run(v.speak("hello"))
    assert v.talk is None


def test_talk_with_others_is_left_alone():
    v = Voice.__new__(Voice)
    v.core = NS(is_order=lambda t: "chrome" in t.lower())
    assert v._elsewhere("ਮੇ ਬਾਬੇ ਨਾਲ", "") and v._elsewhere("nenu vastanu ra", "telugu")
    assert not v._elsewhere("tell me more", "english") and not v._elsewhere("Shadow, em chestunnav", "telugu") and not v._elsewhere("Chrome open cheyyi", "telugu")
    assert mend("TGPT.com") == "Open ChatGPT."


# -- typing into Gemini, the live run of 31 December ------------------------------------------------------------------
def box(core, monkeypatch, value, slow=0):  # noqa: F811
    """A message box that shows what was typed only after a while."""
    from shadow.courier import Courier
    c, state = Courier(core), {"value": value, "typed": "", "looks": 0}

    async def composer(handle, app):
        if state["typed"]:
            state["looks"] += 1
            if state["looks"] > slow:
                state["value"] = state["typed"]
        return NS(value=state["value"], middle=(1, 1))

    async def still(handle):
        pass

    def press(*keys):
        if keys == (0x2E,):
            state["value"] = ""
    monkeypatch.setattr(c, "_composer", composer)
    monkeypatch.setattr(c, "_still", still)
    core.hands = NS(click=lambda *a: None, press=press, write=lambda t: state.update(typed=t))
    real = asyncio.sleep
    monkeypatch.setattr("shadow.courier.asyncio.sleep", lambda s: real(0))
    return c, state


def test_a_slow_box_is_waited_for(core, monkeypatch):  # noqa: F811
    c, state = box(core, monkeypatch, "", slow=4)
    asyncio.run(c._type(1, "gemini", "Which roles are there for a beginner in the cloud?"))
    assert state["value"].startswith("Which roles") and core.db.kv_get("typed_unsent") == ""
    c, state = box(core, monkeypatch, "", slow=99)
    with pytest.raises(RuntimeError, match="did not arrive"):
        asyncio.run(c._type(1, "gemini", "Which roles are there for a beginner in the cloud?"))


def test_only_her_own_leftover_is_cleared(core, monkeypatch):  # noqa: F811
    old = "Which roles are there for a beginner in the cloud?"
    core.db.kv_set("typed_unsent", re.sub(r"\W+", "", old))
    c, state = box(core, monkeypatch, old)
    asyncio.run(c._type(1, "gemini", "What do they pay in the first year of work?"))
    assert state["value"].startswith("What do they pay")
    core.db.kv_set("typed_unsent", re.sub(r"\W+", "", old))
    for theirs in ("Dear diary, today was", "Which", old + " And also my own words"):
        c, state = box(core, monkeypatch, theirs)
        with pytest.raises(RuntimeError, match="unsent draft"):
            asyncio.run(c._type(1, "gemini", "What do they pay in the first year of work?"))
        assert state["value"] == theirs


def test_the_buttons_above_an_answer_are_left_out():
    from shadow.courier import reply_only
    assert reply_only("Copy prompt\nEdit prompt\nStart with IAM.\nCopy\nShare") == "Start with IAM."
