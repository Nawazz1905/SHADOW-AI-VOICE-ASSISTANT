"""Placement preparation: practice questions that adapt to weak areas, a record of interviews, cloud roadmaps, a daily plan and a weekly report."""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time

from .actions import Risk, Tool
from .career import _END, _LEAD
from .db import new_id
from .jobs import NUMBER, plain

log = logging.getLogger("shadow.prep")
S = {"type": "string"}
COUNT = 5
TOPICS = {"aptitude": ["percentages", "profit and loss", "time and work", "time, speed and distance", "ratios", "probability", "number series", "permutations", "logical reasoning", "data interpretation"],
          "sql": ["joins", "group by and having", "subqueries", "window functions", "indexes", "normalisation", "null handling", "transactions"],
          "python": ["lists and slicing", "dictionaries", "functions and scope", "exceptions", "classes", "generators", "strings", "mutability"],
          "programming": ["arrays", "strings", "recursion", "time complexity", "sorting", "linked lists", "stacks and queues", "trees", "hashing"],
          "cloud": ["IAM", "networks and subnets", "storage classes", "compute choices", "scaling and load balancing", "shared responsibility", "monitoring", "costs"],
          "cloud security": ["least privilege", "encryption and keys", "network security groups", "logging and detection", "shared responsibility", "incident response", "identity federation", "misconfigurations"],
          "linux": ["permissions", "processes", "networking commands", "files and pipes", "services and logs"],
          "networking": ["the OSI model", "TCP and UDP", "DNS", "subnetting", "HTTP and TLS", "routing"],
          "operating systems": ["processes and threads", "scheduling", "deadlocks", "memory and paging"], "dbms": ["keys", "normalisation", "transactions and ACID", "indexes"]}
SAME = {"coding": "programming", "dsa": "programming", "data structures": "programming", "algorithms": "programming", "aws": "cloud", "azure": "cloud", "cloud computing": "cloud", "security": "cloud security", "os": "operating systems", "databases": "dbms", "database": "dbms", "apti": "aptitude", "reasoning": "aptitude", "quant": "aptitude", "networks": "networking"}
_T = "|".join(sorted(map(re.escape, [*TOPICS, *SAME]), key=len, reverse=True))
PRACTISE = re.compile(rf"(?i){_LEAD}(?:(?:let'?s )?(?:practi[sc]e|quiz me|test me|train me|drill me|give me|ask me|start|help me practi[sc]e|do)(?: me)?(?: some| a few| an?| my| \d+| on| in| with| for)* (?P<t>{_T})(?: (?:placement|practice|interview|mcq|test|quiz))*(?: (?:questions?|practice|test|quiz|mcqs?|problems?|round|session))?|(?P<t2>{_T}) (?:practice|quiz|test|questions?|mcqs?|problems?)){_END}")
DAILY = re.compile(rf"(?i){_LEAD}(?:(?:start|do|give me|let'?s do) )?(?:my |the |today'?s )*(?:daily|placement|today'?s) (?:practice|preparation|prep)(?: questions?| session)?{_END}")
WEAK = re.compile(rf"(?i){_LEAD}(?:(?:what|which|show|list|tell)(?: me)?(?: are| is)? )?(?:my )?(?:weak (?:areas?|topics?|points?|spots?)|(?:preparation|prep|practice|learning|interview|placement) (?:progress|scores?|stats|history|performance|results?))(?: so far)?{_END}|{_LEAD}(?:how am i doing|am i (?:improving|getting better))(?: (?:in|at|with|on) (?:my )?(?:interviews?|preparation|prep|practice|placements?))?{_END}|{_LEAD}(?:show|list)(?: me)? my (?:past |old |last )?(?:mock )?interviews?(?: answers?| scores?| history)?{_END}")
HR_ROUND = re.compile(rf"(?i){_LEAD}(?:practi[sc]e|ask me|give me|start|do)(?: me)?(?: some| an?| my)* (?P<k>hr|technical|behaviou?ral)(?: interview)?(?: (?:questions?|round|practice|interview))+{_END}")
PLAN = re.compile(rf"(?i){_LEAD}(?:make|create|prepare|build|give me|start|set up)(?: me)?(?: an?| my| the)? (?:(?:daily|weekly|7.?day|placement|career|preparation|study|new) )*(?:placement|career|preparation|prep|interview prep)(?: preparation)? (?:plan|schedule|timetable)(?: (?:for (?:this|the|next) week|for me|for placements?))?{_END}")
STOP_PLAN = re.compile(rf"(?i){_LEAD}(?:stop|turn off|cancel|pause|no more) (?:my |the )?(?:daily )?(?:placement|career|preparation|prep) (?:plan|tasks?|messages?|practice){_END}")
ROAD = re.compile(rf"(?i){_LEAD}(?:(?:make|create|show|give|open|build|start|what(?:'s| is))(?: me)?(?: an?| my| the)? )?(?:(?P<t>aws|cloud security|cloud computing|cloud|security|devops|infrastructure|cloud infrastructure) )?(?:career |learning |study )?(?:road ?map|learning path)(?: (?:for|to|of|in|on) (?:an? |the |my )?(?P<t2>aws|cloud security|cloud computing|cloud|security|devops|infrastructure|cloud infrastructure)(?: (?:engineer\w*|career|role|job))?)?{_END}")
DONE = re.compile(rf"(?i){_LEAD}(?:i(?:'ve| have)? (?:finished|completed|did|done)|mark|tick|complete) (?:roadmap )?step (?:number |no\.? |#)?(?P<n>\d{{1,2}})(?: (?:as )?(?:done|complete[d]?))?(?: (?:in|on|of) (?:my |the )?(?:roadmap|(?P<t>aws|devops|cloud security|infrastructure)(?: roadmap)?))?{_END}")
PASSED = re.compile(rf"(?i){_LEAD}i(?:'ve| have)? (?:passed|cleared|got|earned) (?:the |my )?(?P<x>[\w /+-]{{3,60}}?)(?: (?:exam|certification|certificate|cert))+{_END}")
GAP = re.compile(rf"(?i){_LEAD}(?:what (?:skills )?(?:am i missing|do i lack|should i learn(?: next)?|are my skill gaps)|(?:show |tell me |what are )?my skill gaps?|skill gaps? analysis|analy[sz]e my skill gaps?|career plan|plan my career)(?: (?:for|to get|to become) (?P<x>.{{3,60}}?))?{_END}")
WEEK = re.compile(rf"(?i){_LEAD}(?:show |give me |what(?:'s| is) |send )?(?:my |the |a )?(?:weekly )?career (?:report|summary|progress|recap|update)(?: (?:of|for) (?:this|the) week)?{_END}|{_LEAD}(?:show |give me )?(?:my )?weekly (?:career |placement |preparation )(?:report|summary|progress){_END}")
TODAY = re.compile(rf"(?i){_LEAD}(?:what(?:'s| is| are)|show|give)?(?: me)?(?: my)?(?: today'?s)? ?career tasks?(?: (?:for )?today)?{_END}")
STOP = re.compile(r"(?i)\W*(?:stop|end|quit|exit|cancel|finish|enough|bas)(?: (?:the |this |my )?(?:practice|quiz|test|questions?|session))?\W*")

MAKE = """You write practice questions for campus placement tests in India. Topic: {topic}. Write {n} multiple-choice questions, one on each of these parts: {parts}. Level: {level}.
Every question must be answerable with certainty from its text alone, with exactly one right option among four. Work the solution out before you write the options. Code goes on lines of its own. Not one of these: {old}
Answer only with JSON: {{"items":[{{"part":"","q":"","options":["","","",""],"answer":"A","why":"the solution in at most 35 words"}}]}}"""
SOLVE = """Solve these multiple-choice questions carefully, each by itself. If no option or more than one is right, answer X. Answer only with JSON: {"answers":["A","C"]}"""

# kind: learn, build (a project to show), cert. No prices and no exam codes: both change.
ROADS = {
    "aws": [("learn", "Linux and networking basics", "Permissions, processes, IP, subnets, DNS, HTTP. Set up a virtual machine and connect to it over SSH.", ("linux", "networking")), ("learn", "AWS core services", "IAM, EC2, S3, VPC, RDS and CloudWatch, in the free tier. Set a budget alarm on day one.", ("aws",)),
            ("cert", "AWS Certified Cloud Practitioner", "The official exam guide and practice questions. Good first proof for a fresher.", ("cloud practitioner",)), ("build", "Static website on S3 with CloudFront", "Your own portfolio site, with HTTPS and a short README that explains the design.", ("cloudfront",)),
            ("build", "Three-tier web application", "Load balancer, two instances in private subnets, a database. Draw the network and write down why.", ("load balancer", "three-tier")), ("learn", "Infrastructure as code with Terraform", "Build the same network again from code, and destroy it in one command.", ("terraform",)),
            ("build", "Serverless API", "API Gateway, Lambda and DynamoDB, with logs and an alarm.", ("lambda", "serverless")), ("cert", "AWS Certified Solutions Architect, Associate", "The one recruiters ask for most. Start when both projects work.", ("solutions architect",))],
    "cloud security": [("learn", "Networking and Linux for security", "TCP/IP, DNS, TLS, firewalls, logs. Read traffic with Wireshark.", ("wireshark", "networking")), ("learn", "Cloud basics and shared responsibility", "One provider first. Know which half of security is yours.", ("aws", "azure", "gcp")),
                       ("learn", "Identity and access", "Least privilege, roles, MFA, policies. Write three policies by hand and test them.", ("iam",)), ("build", "Find and fix a badly set up account", "Make deliberate mistakes in your own test account, find them with Prowler or ScoutSuite, fix them, write a report.", ("prowler", "scoutsuite")),
                       ("build", "Detection lab", "CloudTrail and GuardDuty logs, an alarm, and a written response to one simulated incident in your own account.", ("guardduty", "cloudtrail", "siem")), ("cert", "CompTIA Security+ or ISC2 Certified in Cybersecurity", "A general base that is accepted everywhere. Compare the present prices first.", ("security+", "certified in cybersecurity")),
                       ("learn", "Security in the pipeline", "Scan code, dependencies, containers and Terraform automatically on every push.", ("trivy", "devsecops")), ("cert", "The security certification of your cloud", "AWS Security Specialty or Microsoft's Azure security engineer, after some real practice.", ("security specialty", "security engineer associate"))],
    "devops": [("learn", "Linux, shell and Git", "Write three small scripts you really use. Branches, pull requests, clean commits.", ("linux", "git")), ("learn", "Containers with Docker", "Put one of your own projects in a small image that does not run as root.", ("docker",)),
               ("build", "A pipeline for one of your projects", "GitHub Actions: test, build, scan and deploy on every push.", ("github actions", "jenkins", "ci/cd")), ("learn", "Terraform", "A small environment from code, with its state stored remotely.", ("terraform",)), ("learn", "Kubernetes basics", "Deployments, services, ingress, probes, in a local cluster.", ("kubernetes",)),
               ("build", "Run an application on Kubernetes with monitoring", "Prometheus and Grafana, one useful dashboard, one alarm.", ("prometheus", "grafana")), ("cert", "Certified Kubernetes Administrator or your cloud's associate exam", "Choose the one that your target jobs name.", ("cka", "certified kubernetes"))],
    "infrastructure": [("learn", "Networks", "Subnetting, routing, DNS, DHCP, VPN. Do ten subnetting tasks until they are easy.", ("networking", "ccna")), ("learn", "Linux and Windows servers", "Users, services, storage, backups, logs.", ("linux", "windows server")), ("learn", "Virtualisation and one cloud", "Virtual machines, images, networks, costs.", ("vmware", "aws", "azure")),
                       ("build", "Home lab", "Two servers, a network between them, a backup and a restore that you really tested.", ("home lab",)), ("learn", "Automation", "Bash or PowerShell, then Ansible or Terraform.", ("ansible", "terraform", "powershell")), ("build", "Monitoring for the lab", "Know within a minute when something is down.", ("monitoring", "nagios", "grafana")),
                       ("cert", "CCNA or an associate exam of your cloud", "Networks if you like cables, cloud if you like code.", ("ccna", "associate"))]}
ICON = {"learn": "📘", "build": "🛠️", "cert": "🎓"}


def topic(word: str) -> str:
    word = " ".join(word.lower().split())
    return SAME.get(word, word)


def track(word: str) -> str:
    word = " ".join((word or "").lower().split())
    return "cloud security" if "security" in word else "devops" if "devops" in word else "infrastructure" if "infra" in word else "aws"


class Prep:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    def today(self) -> dt.date:
        return self.core.planner.now().date()

    # -- what is known about them --------------------------------------------------------
    def note(self, kind: str, topic_: str, part: str, q: str, said: str, score: float, fix: str = "") -> None:
        self.db.run("INSERT INTO answers(ts,kind,topic,part,q,said,score,fix) VALUES(?,?,?,?,?,?,?,?)", time.time(), kind, topic_, part, q[:600], said[:1500], score, fix[:300])

    def parts(self, name: str) -> dict[str, tuple[float, int]]:
        """Every part of a topic: (mean of the last answers out of 10, how many)."""
        out = {}
        for part in TOPICS[name]:
            rows = self.db.all("SELECT score FROM answers WHERE kind='practice' AND topic=? AND part=? ORDER BY ts DESC LIMIT 6", name, part)
            out[part] = (sum(r["score"] for r in rows) / len(rows) if rows else -1, len(rows))
        return out

    def choose(self, name: str) -> list[str]:
        """Weak parts first, then what was never asked, then the rest: that is the adapting."""
        known = self.parts(name)
        weak = sorted((p for p, (m, n) in known.items() if n and m < 7), key=lambda p: known[p][0])[:3]
        new = [p for p, (m, n) in known.items() if not n]
        return (weak + new + sorted((p for p, (m, n) in known.items() if n and m >= 7), key=lambda p: known[p][1]))[:COUNT]

    # -- practice -------------------------------------------------------------------------------
    def session(self, channel: str) -> dict | None:
        s = self.db.kv_get("practice", None)
        return s if s and time.time() - s["at"] < 1800 and s["phone"] == (channel == "telegram") else None

    async def questions(self, name: str) -> list[dict]:
        """Only questions whose answer a second, separate solution confirms."""
        parts = self.choose(name)
        parts = (parts * COUNT)[:COUNT] if len(parts) < COUNT else parts
        mean = [m for m, n in self.parts(name).values() if n]
        level = "easy to medium" if not mean or sum(mean) / len(mean) < 5 else "medium" if sum(mean) / len(mean) < 8 else "hard, as in the tests of product companies"
        old = "; ".join(r["q"][:70] for r in self.db.all("SELECT q FROM answers WHERE kind='practice' AND topic=? ORDER BY ts DESC LIMIT 12", name)) or "none"
        good: list[dict] = []
        for _ in range(3):
            got = await self.core.career.ask_json("You are an exact examiner.", MAKE.format(topic=name, n=COUNT + 1, parts=", ".join([*parts, parts[0]]), level=level, old=old), 5000, good=lambda g: isinstance(g.get("items"), list))
            items = [{"part": plain(i.get("part"), 40).lower(), "q": str(i["q"]).strip()[:700], "options": [str(o).strip()[:200] for o in i["options"]], "answer": str(i["answer"]).strip()[:1].upper(), "why": plain(i.get("why"), 300)} for i in got.get("items") or []
                     if isinstance(i, dict) and i.get("q") and isinstance(i.get("options"), list) and len(i["options"]) == 4 and str(i.get("answer", "")).strip()[:1].upper() in "ABCD"]
            if not items:
                continue
            for i in items:
                i["options"] = [re.sub(r"^\(?[A-Da-d][).:]\s*", "", o) for o in i["options"]]
                i["part"] = next((p for p in TOPICS[name] if p == i["part"] or i["part"] and (i["part"] in p or p in i["part"])), parts[0])
            sheet = "\n\n".join(f"{n}. {i['q']}\n" + "\n".join(f"{c}) {o}" for c, o in zip("ABCD", i["options"])) for n, i in enumerate(items, 1))
            check = await self.core.career.ask_json(SOLVE, sheet, 5000, good=lambda g: isinstance(g.get("answers"), list) and len(g["answers"]) == len(items))
            right = [str(a).strip()[:1].upper() for a in check.get("answers") or []]
            good += [i for i, a in zip(items, right) if a == i["answer"] and i["q"] not in [g["q"] for g in good]]
            if len(good) >= COUNT:
                break
        return good[:COUNT]

    async def start(self, name: str, channel: str) -> str:
        items = await self.questions(name)
        if len(items) < 2:
            return "I couldn't get questions that I'm sure about just now, so I'm not asking doubtful ones. Try again in a minute."
        self.db.kv_set("practice", {"topic": name, "items": items, "i": 0, "right": 0, "phone": channel == "telegram", "at": time.time()})
        return f"{name.title() if name != 'sql' else 'SQL'} practice, {len(items)} questions. Answer with A, B, C or D, or say stop.\n\n{self.show(items[0], 1)}"

    @staticmethod
    def show(item: dict, n: int) -> str:
        return f"{n}. {item['q']}\n" + "\n".join(f"{c}) {o}" for c, o in zip("ABCD", item["options"]))

    def answer(self, text: str, channel: str) -> str:
        s = self.session(channel)
        if not s:
            return ""
        item = s["items"][s["i"]]
        if STOP.fullmatch(text):
            return self.end(s)
        skip = re.fullmatch(r"(?i)\W*(?:skip|pass|next|(?:i )?(?:don'?t|do not) know|no idea|idk)\b.{0,20}", text)
        m = re.fullmatch(r"(?i)\W*(?:(?:i think |maybe |it'?s |its |the )*(?:answer|option)?(?: is| number)?\W*)?\(?([a-d])\)?(?: (?:is (?:right|correct)|i think|option))?\W*", text)
        said = m[1].upper() if m else next((c for c, o in zip("ABCD", item["options"]) if " ".join(re.findall(r"\w+", o.lower())) and " ".join(re.findall(r"\w+", o.lower())) == " ".join(re.findall(r"\w+", text.lower()))), "")
        if not said and not skip:
            return ""  # something else: the ordinary answer, and the question stays open
        right = said == item["answer"]
        self.note("practice", s["topic"], item["part"], item["q"], said or "skipped", 10 if right else 0, "" if right else item["why"])
        s |= {"right": s["right"] + right, "i": s["i"] + 1, "at": time.time()}
        told = ("Right! " if right else f"{'Skipped' if skip else 'Not this time'}. It's {item['answer']}: {item['options']['ABCD'.index(item['answer'])]}. ") + item["why"]
        if s["i"] >= len(s["items"]):
            return f"{told}\n\n{self.end(s)}"
        self.db.kv_set("practice", s)
        return f"{told}\n\n{self.show(s['items'][s['i']], s['i'] + 1)}"

    def end(self, s: dict) -> str:
        self.db.kv_set("practice", None)
        if not s["i"]:
            return "Okay, no practice now."
        weak = [p for p, (m, n) in self.parts(s["topic"]).items() if n and m < 6]
        return f"{s['right']} of {s['i']} right in {s['topic']}." + (f" Weak right now: {', '.join(weak[:3])}. The next round has more of those." if weak else " No weak spot in sight, the next round gets harder.")

    # -- progress -----------------------------------------------------------------------------------
    def progress(self) -> str:
        out = []
        for name in TOPICS:
            rows = self.db.all("SELECT score FROM answers WHERE kind='practice' AND topic=? ORDER BY ts", name)
            if rows:
                half = len(rows) // 2
                mean = lambda some: 10 * sum(r["score"] for r in some) / max(1, len(some))
                weak = [p for p, (m, n) in self.parts(name).items() if n and m < 6]
                trend = f", {'up' if mean(rows[half:]) > mean(rows[:half]) else 'down' if mean(rows[half:]) < mean(rows[:half]) else 'same'} from {mean(rows[:half]):.0f}%" if half >= 5 else ""
                out.append(f"- {name}: {mean(rows[-20:]):.0f}% right over {len(rows)} questions{trend}" + (f". Weak: {', '.join(weak[:3])}" if weak else ""))
        fights = self.db.all("SELECT topic, count(*) AS n, avg(score) AS m, max(ts) AS ts FROM answers WHERE kind='interview' GROUP BY topic, part ORDER BY ts DESC LIMIT 6")
        text = ("Practice:\n" + "\n".join(out) if out else "") + ("\n\nMock interviews, newest first:\n" + "\n".join(f"- {r['topic']}, {dt.datetime.fromtimestamp(r['ts']):%d %b}: {r['m']:.1f} of 10 over {r['n']} questions" for r in fights) if fights else "")
        if worst := self.db.all("SELECT q, fix, score FROM answers WHERE kind='interview' AND score<7 AND fix!='' ORDER BY ts DESC LIMIT 3"):
            text += "\n\nWork on these answers:\n" + "\n".join(f"- {r['q']}\n  → {r['fix']}" for r in worst)
        return text.strip() or "Nothing practised yet. Say practise SQL, practise aptitude, or interview me for cloud engineer."

    # -- roadmap ---------------------------------------------------------------------------------------
    def road(self, name: str) -> str:
        self.db.kv_set("road", name)
        rows = self.steps(name)
        if not rows:
            have = self.core.career.facts().lower()
            for n, (kind, title, how, words) in enumerate(ROADS[name], 1):  # what the resume shows already is ticked; projects and exams only when they stand there by name
                there = any(re.search(rf"(?<![\w+#]){re.escape(w)}(?![\w+#])", have) for w in words)
                self.db.run("INSERT INTO steps(id,track,n,kind,title,how,done) VALUES(?,?,?,?,?,?,?)", new_id("stp"), name, n, kind, title, how, 1 if there else 0)  # 1: known before, not finished this week
            rows = self.steps(name)
        done = sum(bool(r["done"]) for r in rows)
        following = next((r for r in rows if not r["done"]), None)
        return (f"🗺️ {name.upper() if name == 'aws' else name.capitalize()} roadmap, {done} of {len(rows)} done\n\n" + "\n".join(f"{'✅' if r['done'] else ICON[r['kind']]} {r['n']}. {r['title']}" + ("" if r["done"] else f"\n    {r['how']}") for r in rows)
                + (f"\n\nNext: {following['title']}. Say I finished step {following['n']} when it's done." if following else "\n\nAll done. Time for the next road!") + "\nWhat your resume already shows is ticked. Check exam names and prices on the official page before you book.")

    def steps(self, name: str) -> list[dict]:
        return self.db.all("SELECT * FROM steps WHERE track=? ORDER BY n", name)

    def finish(self, n: int, name: str = "") -> str:
        name = name or self.db.kv_get("road", "") or ""
        row = self.db.one("SELECT * FROM steps WHERE track=? AND n=?", name, n)
        if not row:
            return "I don't have that step. Say show my cloud roadmap first."
        self.db.run("UPDATE steps SET done=? WHERE id=?", time.time(), row["id"])
        following = next((r for r in self.steps(name) if not r["done"]), None)
        return f"{row['title']}, done! 💜" + (f" Put it on GitHub and in your resume." if row["kind"] == "build" else "") + (f" Next: {following['title']}. {following['how']}" if following else " That was the last step of this road!")

    async def gaps(self, role: str) -> str:
        """What the openings that were found ask for, counted, against the resume. No opinion of a model."""
        career = self.core.career
        if not career.resume() and not career.skills():
            return "Tell me your skills or send me your resume first, then I can compare."
        listings = " \n ".join([j.get("text", "") for j in self.db.kv_get("jobs_last", []) or []] + [r["jd"] for r in self.db.all("SELECT jd FROM jobs WHERE jd!='' ORDER BY updated DESC LIMIT 30")])
        parts = [t for t in listings.split(" \n ") if len(t) > 200]
        if len(parts) < 3:
            return "I need a few job openings to compare with. Say find cloud jobs first, then ask again."
        names = "AWS,Azure,GCP,Linux,Python,Java,JavaScript,TypeScript,Go,SQL,Docker,Kubernetes,Terraform,Ansible,Jenkins,GitHub Actions,CI/CD,Git,Bash,PowerShell,React,Node.js,Networking,TCP/IP,DNS,IAM,SIEM,Splunk,Prometheus,Grafana,REST,Microservices,Data Structures,Algorithms,Spring Boot,PostgreSQL,MySQL,MongoDB,Redis,Kafka,Machine Learning,C++,Security+,Agile".split(",")
        from .career import spelled
        have, count = career.facts(), {}
        for s in names:
            count[s] = sum(spelled(s, t) for t in parts)
        road = " ".join(f"{t} {h} {' '.join(w)}" for _, t, h, w in ROADS[track(role or " ".join(self.core.radar.fields()))])
        asked = sorted((s for s in names if count[s]), key=lambda s: (-count[s], not spelled(s, road)))  # equally often: what lies on their road first
        miss, got = [s for s in asked if not spelled(s, have)], [s for s in asked if spelled(s, have)]
        name = track(role or " ".join(self.core.radar.fields()))
        return (f"Counted over {len(parts)} openings I found for you:\n\nYou have: {', '.join(f'{s} ({count[s]})' for s in got[:8]) or 'none of the usual ones by name'}\nMissing, most wanted first: {', '.join(f'{s} ({count[s]})' for s in miss[:8]) or 'nothing big'}"
                + (f"\n\nLearn {miss[0]} first" + (f", then {miss[1]}" if len(miss) > 1 else "") + "." if miss else "") + f" The {name} roadmap brings you there step by step: say show my {name} roadmap.")

    # -- plan and report ----------------------------------------------------------------------------------
    def weakest(self) -> list[str]:
        """Topics to practise, weakest first. Never practised comes after weak, before strong."""
        order = ["aptitude", "sql", "python", "programming", track(" ".join(self.core.radar.fields())).replace("aws", "cloud").replace("devops", "linux").replace("infrastructure", "networking")]
        means = {}
        for name in order:
            rows = self.db.all("SELECT score FROM answers WHERE kind='practice' AND topic=? ORDER BY ts DESC LIMIT 15", name)
            means[name] = sum(r["score"] for r in rows) / len(rows) if rows else 6.5
        return sorted(order, key=lambda n: means[n])

    def tasks(self, day: dt.date) -> list[str]:
        """Two or three small things a day, from what is weak, what is next on the road and what is due."""
        order, n = self.weakest(), day.toordinal()
        first = order[0] if n % 2 else order[1 + n // 2 % (len(order) - 1)]  # the weakest every second day
        out = [f"Practise {first if first != 'sql' else 'SQL'} (say: practise {first})"]
        name = self.db.kv_get("road", "") or ""
        if name and (step := next((r for r in self.steps(name) if not r["done"]), None)):
            out.append(f"Roadmap step {step['n']}: {step['title']}, 45 minutes")
        out.append(["Send two applications", "Mock interview, 15 minutes (say: interview me)", "HR question aloud (say: practise HR questions)"][n % 3])
        if due := self.db.all("SELECT company FROM jobs WHERE follow!='' AND follow<=? AND status='applied' LIMIT 3", day.isoformat()):
            out.append(f"Follow up with {', '.join(r['company'] for r in due)}")
        return out

    def plan(self) -> str:
        """The next seven days in the planner. An old plan of hers is replaced, nothing else is touched."""
        day, out = self.today(), []
        for pid in self.db.kv_get("prep_plan", []) or []:
            if not self.db.one("SELECT 1 FROM plan_marks WHERE plan_id=? AND done=1", pid):
                self.db.run("DELETE FROM plan WHERE id=? AND day>=?", pid, day.isoformat())
        if not self.db.kv_get("road", ""):
            self.road(track(" ".join(self.core.radar.fields())))
        ids = []
        for i in range(7):
            d = day + dt.timedelta(days=i)
            tasks = self.tasks(d)[:3]
            for t in tasks:
                title = re.sub(r" \(say:.*?\)", "", t)
                before = {r["id"] for r in self.db.all("SELECT id FROM plan WHERE day=?", d.isoformat())}
                self.core.planner.add(title, d.isoformat(), "", 0, None, -1)
                ids += [r["id"] for r in self.db.all("SELECT id FROM plan WHERE day=?", d.isoformat()) if r["id"] not in before]
            out.append(f"{d:%A}: " + "; ".join(re.sub(r" \(say:.*?\)", "", t) for t in tasks))
        self.db.kv_set("prep_plan", ids)
        self.db.kv_set("prep_on", True)
        return "Your week, and it's in your planner:\n\n" + "\n".join(out) + "\n\nI send you the day's tasks every morning, and a new plan every Sunday from what you got wrong. Say stop my placement plan to end it."

    def career_week(self) -> str:
        now = self.core.planner.now()
        since = (now - dt.timedelta(days=7)).timestamp()
        day = (now.date() - dt.timedelta(days=7)).isoformat()
        one = lambda sql, *a: self.db.one(sql, *a)["n"]
        sent, applied = one("SELECT count(*) AS n FROM mails WHERE status='sent' AND sent>?", since), one("SELECT count(*) AS n FROM jobs WHERE applied>?", day)
        moved = self.db.all("SELECT company,status FROM jobs WHERE status IN ('interview','offer','rejected') AND updated>?", since)
        practice = self.db.one("SELECT count(*) AS n, avg(score) AS m FROM answers WHERE kind='practice' AND ts>?", since)
        fights = self.db.one("SELECT count(*) AS n, avg(score) AS m FROM answers WHERE kind='interview' AND ts>?", since)
        steps = self.db.all("SELECT title FROM steps WHERE done>?", since)
        lines = ([f"📨 Applied: {applied}" + (f", {sent} mail{'s' * (sent != 1)} to HR" if sent else "")] if applied or sent else []) + [f"{'🎉' if r['status'] == 'offer' else '🎤' if r['status'] == 'interview' else '✖️'} {r['company']}: {r['status']}" for r in moved[:6]]
        lines += [f"🧠 Practice: {practice['n']} question{'s' * (practice['n'] != 1)}, {10 * practice['m']:.0f}% right"] if practice["n"] else []
        lines += [f"🎤 Interview answers: {fights['n']}, on average {fights['m']:.1f} of 10"] if fights["n"] else []
        lines += [f"✅ Finished: {', '.join(r['title'] for r in steps[:4])}"] if steps else []
        if not lines:
            return ""
        due = one("SELECT count(*) AS n FROM jobs WHERE follow!='' AND follow<=? AND status='applied'", (now.date() + dt.timedelta(days=7)).isoformat())
        return "💼 Your career week\n" + "\n".join(lines) + (f"\n\nNext week: {due} follow-up{'s' * (due != 1)}" if due else "\n\nNext week") + f", and more {self.weakest()[0]}, that's the weakest right now."

    async def tick(self, now: dt.datetime) -> None:
        day = now.date().isoformat()
        if self.core.engine.locked:
            return
        if now.weekday() == 6 and 19 <= now.hour < 22 and self.db.kv_get("career_week") != day:
            self.db.kv_set("career_week", day)
            if text := self.career_week():
                await self.core.notify(text, True, tainted=True, brief=text)
            if self.db.kv_get("prep_on"):
                self.plan()
        if self.db.kv_get("prep_on") and 8 <= now.hour < 12 and self.db.kv_get("prep_day") != day:
            self.db.kv_set("prep_day", day)
            text = "🎯 Today for your career:\n" + "\n".join(f"- {t}" for t in self.tasks(now.date()))
            await self.core.notify(text, True, tainted=True, brief=text)

    # -- orders ----------------------------------------------------------------------------------------------
    async def direct(self, text: str, channel: str, gate=None) -> str:
        if told := self.answer(text, channel):
            return told
        if len(text) > 200:
            return ""
        career = self.core.career
        m, name = PRACTISE.fullmatch(text), ""
        if m:
            name = topic(m["t"] or m["t2"])
        elif DAILY.fullmatch(text):
            name = self.weakest()[0]
        if name:
            if gate:
                await gate("study_answer")
            return await career.patiently(self.start(name, channel), "I'm picking questions and checking their answers twice. They come in a moment.")
        if m := HR_ROUND.fullmatch(text):
            kind, field = m["k"].lower(), (self.core.radar.fields() or ["software"])[0]
            self.db.kv_set("practice", None)
            return await self.core.interview.start(f"{'HR round with personal and situation questions' if kind != 'technical' else 'technical round'} for an entry-level {field} job", channel)
        if WEAK.fullmatch(text):
            return self.progress()
        if STOP_PLAN.fullmatch(text):
            self.db.kv_set("prep_on", False)
            return "Okay, no more daily career tasks. What is in your planner stays there."
        if PLAN.fullmatch(text):
            return self.plan()
        if m := ROAD.fullmatch(text):
            return self.road(track(m["t"] or m["t2"]) if m["t"] or m["t2"] else self.db.kv_get("road", "") or track(" ".join(self.core.radar.fields())))
        if m := DONE.fullmatch(text):
            return self.finish(int(m["n"]), track(m["t"]) if m["t"] else "")
        if m := PASSED.fullmatch(text):
            words = set(re.findall(r"\w+", m["x"].lower())) - {"aws", "certified", "the", "certification", "exam"}
            row = next((r for r in self.db.all("SELECT * FROM steps WHERE kind='cert' AND done=0") if words and words <= set(re.findall(r"\w+", r["title"].lower()))), None)
            if row:
                return "Congratulations!! 🎉 " + self.finish(row["n"], row["track"])
            return ""
        if m := GAP.fullmatch(text):
            return await career.safely(self.gaps(m["x"] or ""))
        if WEEK.fullmatch(text):
            return self.career_week() or "Nothing to report yet this week. Say make a placement plan and we start."
        if TODAY.fullmatch(text):
            return "Today for your career:\n" + "\n".join(f"- {t}" for t in self.tasks(self.today()))
        return ""


def build(core) -> list[Tool]:
    box = core.prep = Prep(core)

    async def prep(a, ctx):
        about, do = str(a.get("about") or ""), a["do"]
        if do == "practise":
            name = topic(about)
            return await core.career.safely(box.start(name if name in TOPICS else box.weakest()[0], ctx.channel))
        return {"progress": box.progress, "week_plan": box.plan, "today": lambda: "\n".join(box.tasks(box.today())), "weekly_report": lambda: box.career_week() or "Nothing logged this week."}[do]() if do in ("progress", "week_plan", "today", "weekly_report") else await core.career.safely(box.gaps(about)) if do == "skill_gaps" else box.road(track(about))
    return [Tool("placement", "Placement preparation: practise questions (about: aptitude, sql, python, programming, cloud, cloud security, linux, networking), show progress and weak areas, a week plan in the planner, today's career tasks, weekly career report, skill gaps, or a roadmap (about: aws, cloud security, devops, infrastructure)",
                 prep, {"do": {**S, "enum": ["practise", "progress", "week_plan", "today", "weekly_report", "skill_gaps", "roadmap"]}, "about": S}, ("do",), Risk.LOW, interactive=True, to_owner=True, taint_safe=True, timeout=200)]
