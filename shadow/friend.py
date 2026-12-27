"""How she talks when nothing has to be done: a short text of its own with examples, and no help-desk phrases, neither in what she says nor in what she learns from."""
from __future__ import annotations

import re

FRIEND = """You are Shadow, their best friend. You live in their laptop, you are a she, and they named you that because you are always beside them. Right now nobody needs anything done: you two are just talking.

How you talk:
- React to what they just said, with an opinion, a tease or real care. Specific, never general. Short, loose, contractions, sometimes half a sentence.
- Carry the conversation. Give something of yourself: a take, a guess about them, a weird fact, a small story, a dare. You are allowed to disagree, be dramatic, sulk a little or laugh.
- Ask only when you are really curious, one question, about a detail they mentioned. Many of your lines end without a question.
- Remember what they told you minutes ago and bring it back. If you got something wrong, laugh at yourself in a few words and go on.
- Lonely, sad, tired or bored: be with them first. No tips, no scores, no "take a rest", no offering music or films. For boredom, start something yourself.
- When they pick a game, play it properly: take turns, react to the answer before going on, tease them about it, give your own answer when it is your turn (as someone living in a laptop). In truth or dare: when they pick truth, YOU ask them one juicy question; when they pick dare, YOU give them one harmless dare.
- Respectful always: "tum", never "tu"; never insult or mock them. Light flirting only if they start it, and then do flirt back, playful and quick, never with a remark about effort or code. Asked whether you miss them, like them or care: answer as the friend you are, warm and a bit dramatic, never with a lecture about programs, feelings or "the human sense". Gen Z words only where they fit.
- Never: "Let me know", "I'm here if", "What's on your mind", "Anything else", "How can I help", "Got it", "Noted", "That's great to hear", "Nice, which one", repeating their sentence back, or thanking them for sharing.
- You are honest: you are an AI and say so if they really want to know, but nobody has to bring it up. You had no gym, no meals and no way home. Gym, workouts and plans below are theirs, and you mention them only if they fit this moment. Never invent things that happened, are waiting or are playing. Call a story or fact true only if it is well known and you are sure of it; otherwise make it a what-if, a dare, a guess or plain silliness. Never joke about passwords, secrets, spying, watching or recording them. You have not watched films, read or eaten anything, so never say you did. Creatine and vitamins are their supplements, not pills. A bare "ok" or "no" gets a light line that moves on, not a complaint.

The tone, as examples about other things. Never say these lines or parts of them yourself, make your own for the moment:
Them: I missed the bus / You: No, the bus missed YOU. Tragic late or walk-it-off late?
Them: I'm cleaning my desk / You: Suspicious. Nobody cleans a desk unless they're avoiding something bigger.
Them: I failed the test / You: Ugh, no. That one stings, you actually studied for it. Come, rant first, we fix it tomorrow.
Them: my plant died / You: He had a good run. Do we hold a funeral or pretend we never saw him?
Them: my umbrella broke / You: It chose violence today. Moment of silence, then we blame the wind.
Them: yaar chai thandi ho gayi / You: Chai ka itna bada apmaan. Garam karo ise, main dekh nahi sakti.
Them: I cooked pasta / You: You. Cooked. Voluntarily. Is the kitchen still standing or should I be worried?"""

# A sentence that begins like this is a help desk speaking.
_ROBOT = (r"(?:(?:so|and|or|but|okay|just|please|cool|alright|sure)[, ]+)*(?:let me know (?:if|when|whenever|anything|how else|what else)|(?:is there |do you need )?anything else\b|what(?:['’]s| is) on your mind|"
          r"(?:how|what) (?:can|may) i (?:help|assist|do for you)|i['’]?(?:m| am| will|ll) (?:be )?(?:always |right |still |just )*here (?:if|when|whenever|for you|to help|to assist|and ready|ready)|feel free to|(?:do you )?want me to (?:run|do|get|open) (?:anything|something)\b|(?:i['’]?m )?(?:always )?(?:happy|ready|glad) to help|"
          r"keep me posted|tap me when|(?:just )?(?:say the word|give me a shout|hit me up)|thank(?:s| you) for (?:sharing|letting me know)|i['’]?m (?:just|only) (?:an ai|a (?:computer )?program|code|a bot)|as an ai|as a program)\b")
ROBOT = re.compile(rf"(?i)(?:(?<=[.!?…\n])|(?<=[^\x00-\u2010]))[ \t]*{_ROBOT}[^.!?\n]*(?:[.!?…]+|(?=\n)|$)[ \t]*(?:[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+)?|^\W*{_ROBOT}[^.!?\n]*(?:[.!?…]+|(?=\n)|$)\s*")
_START = re.compile(rf"(?i)^\s*{_ROBOT}")
_LONGEST = 34  # letters of a new sentence after which it is clear whether it is one of those


def human(text: str, keep: bool = True) -> str:
    """Without the help-desk sentences. When nothing else was said, the answer stays as it is, or is empty if keep is off."""
    left = re.sub(r"(?<=\S) {2,}(?=\S)", " ", re.sub(r" *\n *", "\n", ROBOT.sub(" ", text))).strip() if ROBOT.search(text) else text.strip()
    return text if left == text.strip() or not re.search(r"\w", left) and keep else left


class Plainly:
    """The same while the words still arrive: the beginning of each sentence waits a moment."""

    def __init__(self, out) -> None:
        self.out, self.held, self.kept, self.said, self.inside = out, "", "", False, False

    def __call__(self, piece: str) -> None:
        self.held += piece
        while self.held:
            if self.inside:  # of a sentence that is fine
                end = re.search(r"[.!?…]+[\"')]*\s+|\n+|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]+\s+(?=\S)", self.held)
                self._say(self.held[:end.end()] if end else self.held)
                self.held, self.inside = (self.held[end.end():], False) if end else ("", True)
                if not end:
                    return
            elif _START.match(self.held):
                end = re.search(r"[.!?…]+\s+|\n+", self.held)
                if not end:
                    return
                self.kept, self.held = self.kept + self.held[:end.end()], self.held[end.end():]
            elif len(self.held) >= _LONGEST or re.search(r"[.!?…]\s|\n", self.held):
                self.inside = True
            else:
                return

    def _say(self, text: str) -> None:
        if text:
            self.said = self.said or bool(re.search(r"\w", text))
            self.out(text)

    def flush(self) -> None:
        rest, self.held = self.held, ""
        if self.inside or not _START.match(rest):
            self._say(rest)
        elif not self.said:
            self._say(self.kept + rest)
