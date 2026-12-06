"""Word lists and patterns behind the script checks (English).

Everything here is a heuristic. Patterns match lowercase text with punctuation removed.
"""

from __future__ import annotations

import re

CONTRAST_WORDS = {
    "but", "except", "until", "instead", "actually", "however", "yet", "although", "though",
    "unless", "despite", "whereas",
}

# Contrast without a contrast word: a denied belief, or two opposites side by side.
IMPLIED_CONTRAST = re.compile(
    r"\b(?:not|never|nobody|no one|wrong|myth|stop|quit|isn't|aren't|wasn't|doesn't|don't|"
    r"didn't|won't|can't|without|rather than|turns out|opposite|looks like|supposed to|"
    r"used to)\b"
)
OPPOSITES = [
    ("more", "less"), ("fast", "slow"), ("faster", "slower"), ("old", "new"),
    ("before", "after"), ("cheap", "expensive"), ("free", "paid"), ("easy", "hard"),
    ("everyone", "nobody"), ("first", "last"), ("big", "small"), ("best", "worst"),
    ("win", "lose"), ("always", "never"), ("hours", "minutes"), ("hours", "seconds"),
    ("days", "minutes"), ("weeks", "hours"), ("most", "few"),
]

PREAMBLES = re.compile(
    r"^(?:(?:so|okay|ok|alright|well|um|uh|yo|hey|hi|hello)\b\s*)*"
    r"(?:(?:what's up|what is up|guys|everyone|everybody|there|friends|welcome back|welcome|"
    r"to (?:my|the|another|this) (?:channel|video|episode)|"
    r"my name is \w+|"
    r"in (?:this|today's) video|"
    r"today|"
    r"(?:i'm|i am|we're|we are) (?:going to|gonna)|i (?:want|wanted) to|"
    r"(?:talk|tell you|show you|share|discuss)(?: about| with you)?)\b\s*)*"
)
GREETING = re.compile(
    r"^(?:(?:so|okay|ok|alright|yo|um|uh)\s+)*(?:hey|hi|hello|what's up|what is up|welcome|"
    r"my name is|in (?:this|today's) video|today (?:i|we))\b"
)

VALUE_CUES = [
    # Any figure except a bare year, or a spelled-out number with a unit.
    ("number", re.compile(
        r"\$\d|\b(?!(?:19|20)\d\d\b)\d|"
        r"\b(?:two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|fifty|hundred|"
        r"thousand|million|half)\s(?:the\s)?(?:percent|times|seconds?|minutes?|hours?|days?|"
        r"weeks?|months?|dollars|views|people|steps?|ways?)\b")),
    ("outcome", re.compile(r"\b(?:so you|so that you|you can|you'll|you get|lets you|"
                           r"saves?|doubles?|triples?|cuts?|fix(?:es|ed)?|grew|gets? you|"
                           r"made|built|earned|gained|beats?)\b")),
    ("instruction", re.compile(r"\b(?:how to|here's (?:how|why|what|the)|do this|try this|use|"
                               r"start with|swap|replace|delete|put|move|turn)\b")),
    ("reason", re.compile(r"\b(?:because|the reason|that's why|which means)\b")),
    ("demo", re.compile(r"\b(?:watch|look at|look here|see (?:this|how|that))\b")),
]

PROMISE = re.compile(
    r"\b(?:you'll|you will|you can|you get|by the end|here's|let me show|i'll show|"
    r"i'm going to show|in the next|step by step|three|two|four|five|\d+)\b"
)
CREDIBILITY = re.compile(
    r"\b(?:i|we)(?:'ve| have)? (?:built|made|tested|tried|ran|edited|shipped|measured|spent|"
    r"analy[sz]ed|worked|used|wrote|sold|rebuilt|compared|checked|counted)\b"
)

REHOOK = re.compile(
    r"\b(?:but (?:here's|there's|that's|this|the|what|wait|it)|here's (?:the|where|why|what)|"
    r"the (?:catch|problem|twist|trick|weird|strange|best|worst|real|crazy|interesting|"
    r"important|hard|part|next|last|second|third|secret|mistake)|"
    r"it gets|wait|turns out|except|until|and that's when|now (?:watch|look|here's|the)|"
    r"watch (?:this|what)|look (?:at|what)|what happened|guess what|even (?:better|worse)|"
    r"that's not|this is where|number (?:one|two|three|four|five|\d+)|"
    r"which (?:is|means)|the difference|one more|so why|so what)\b"
)

PROOF = re.compile(
    r"\b(?:(?:i|we)(?:'ve| have)? (?:built|made|tested|tried|ran|edited|shipped|measured|"
    r"recorded|rebuilt|compared|changed|swapped|opened|exported|posted|counted|checked)|"
    r"watch (?:this|what|how|the)|look (?:at|here)|on (?:my|the) screen|right here|"
    r"this is (?:my|the|what)|here's (?:my|the (?:before|after|result|clip|file|number|graph))|"
    r"before and after|side by side|for example|let me show|i'll show|see (?:this|how|that)|"
    r"same (?:clip|video|footage|file|script)|real (?:numbers?|data|example))\b"
)

HEDGES = re.compile(
    r"\b(?:maybe|kind of|kinda|sort of|sorta|basically|i guess|i think|probably|"
    r"you know what i mean|or something|or whatever|and stuff|to be honest|honestly|"
    r"at the end of the day|in a way|somewhat|essentially|pretty much|um|uh)\b"
)

STOPWORDS = set(
    """a about after all also am an and any are as at be been before being by can could did do
    does doing done for from get gets getting go goes going gonna got had has have having he her
    here here's him his how i i'd i'll i'm i've if in into is it it's its just let let's like
    little lot make many me more most much my no not now of off on one only or other our out over
    own really right same say she should so some something than that that's the their them then
    there there's these they thing things this those to today too up us very video want was we
    we're we've well were what what's when where which while who why will with would you you'll
    you're you've your okay ok guys hey hi hello everyone everybody welcome back talk""".split()
) | CONTRAST_WORDS

# Long words that everyone knows; not worth a jargon flag.
PLAIN_LONG_WORDS = set(
    """actually absolutely anybody anything completely comfortable conversation definitely
    different difficult especially everybody everything everywhere exactly experience
    expensive favorite immediately impossible information interesting necessary
    opportunity ordinary original popular probably subscriber subscribers television
    temperature understand understanding university unfortunately usually vegetables
    yesterday application editing ability""".split()
)

TEXT_HOOK_FILLER = {
    "the", "a", "an", "so", "and", "then", "just", "very", "really", "basically", "maybe",
    "some", "stuff", "things",
}
