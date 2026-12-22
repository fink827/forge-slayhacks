"""The chat gate: whether the user's own words ask for a solver run a model proposed.

Kept out of forge/ai.py on purpose: the offline parser treats every string literal in ai.py
as a word it understands (ai._vocabulary), and these patterns are about the chat reply, not
about building a part ("sturdy" here must not make "a sturdy bracket" read as understood)."""
import re

# What a message must say before a model's `simulate` or `optimize` may start a solver run, decided
# for the action the model proposes. The rules interpreter starts those runs only from its own
# patterns (RuleInterpreter._simulate); a model's classification is a proposal, so "Explain what this
# bracket is for" answered with {"action": "optimize"} starts nothing (Codex injection review,
# 2026-12-11), and a check ("will it take 200 N?") permits a check, not a resize (Codex branch
# review, 2026-12-11). "Do not ..." before the action's own verbs permits nothing of it.
_LOAD_NUMBER = r"\d\s*(?:kg|kilo\w*|kn|n|newtons?|lbs?|lbf|pounds?|oz|ounces?|tonnes?|tons?|g|grams?)\b"
_ASKS = {
    # a strength check: a load, or a word about strength, load or analysis
    "simulate": re.compile(
        _LOAD_NUMBER + r"|\b(?:loads?|loaded|loading|force|strong\w*|strength|stress\w*|fea|finite|simulat\w*|"
        r"analy[sz]\w*|safety|sf|fos|deflect\w*|bend\w*|sag\w*|hold\w*|support\w*|carry\w*|withstand\w*|"
        r"survive\w*|handle|bear|break\w*|fail\w*|crack\w*|beefy|sturdy|robust|stiff\w*|rigid\w*)\b", re.I),
    # sizing: a change of size toward a target (lighter, thinner, less material, strong enough)
    "optimize": re.compile(
        r"\b(?:optimi[sz]\w*|re-?siz\w*|siz(?:e|ed|ing)\s+(?:it|this|the)\b.{0,20}\bfor|siz(?:e|ed|ing)\s+for|"
        r"lightest|lighter|lighten\w*|light\s+as|thinnest|thinner|thin\s+as|slimmer|slim\s+(?:it|down)|"
        r"minimi[sz]\w*|less\s+(?:bulky|material|plastic|mass|heavy|weight)|(?:too|so)\s+(?:bulky|heavy|thick)|"
        r"save\s+(?:material|weight|plastic)|trim\s+(?:it|down|weight)|beef\w*\s+(?:it\s+)?up|stronger|strengthen\w*|"
        r"reinforc\w*|stiffer|sturdier|strong\s+enough|as\s+(?:light|thin|small)\s+as)\b", re.I),
}
_NOT = r"\b(?:do\s+not|don'?t|doesn'?t|no|not|never|without|skip|avoid)\b(?:\W+\w+){0,3}?\W+"
_REFUSES = {
    "simulate": re.compile(_NOT + r"(?:simulat\w*|analy[sz]\w*|fea\b|(?:stress|strength|load)\s+(?:check|test|analysis))",
                           re.I),
    "optimize": re.compile(_NOT + r"(?:optimi[sz]\w*|re-?siz\w*|shrink\w*|lighten\w*|thin\s+it|"
                                  r"change\s+(?:its\s+|the\s+)?(?:size|dimensions?|thickness|shape))", re.I),
}


def permits_action(message: str, action: str) -> bool:
    """Whether the user's own message asks for the solver run `action` ("simulate": a strength
    check; "optimize": sizing) and does not rule it out. Plain patterns, no model (see _ASKS)."""
    if action not in _ASKS:
        return True
    return bool(_ASKS[action].search(message)) and not _REFUSES[action].search(message)


# Questions about printing the open part. "how long will it take to print" holds no load and asks for no
# strength check, yet "how long … will it take" used to start one (found 2026-12-17).
_PRINTING = [
    ("time", re.compile(r"\bhow\s+(?:long|many\s+(?:hours|minutes))\b.{0,40}\bprint(?:s|ing|ed)?\b|\bprint(?:ing)?\s+time\b|^\W*how\s+long\s+(?:will|does|would)\s+(?:it|this|that)\s+take\W*$", re.I)),
    ("how", re.compile(r"^\W*(?:(?:can|could|will|would|should|do)\s+(?:you|i|we|it|this|that)\s+(?:please\s+)?(?:be\s+)?(?:3d[\s-]*)?print(?:ed)?(?:\s+(?:it|this|that|one))?(?:\s+(?:for\s+me|at\s+home|please|now))*"
                       r"|(?:is|are)\s+(?:it|this|that)\s+(?:3d[\s-]*)?print(?:able|\s+ready)|(?:how|where)\s+(?:do|can|should|would|could)\s+(?:i|you|we)\s+(?:3d[\s-]*)?(?:get\s+)?print(?:ed)?(?:\s+(?:it|this|that|one))?(?:\s+printed)?"
                       r"|(?:please\s+)?(?:3d[\s-]*)?print\s+(?:it|this|that)(?:\s+(?:for\s+me|please|now))*|(?:what|which)\s+way\s+(?:up\s+)?(?:do|should|can)\s+i\s+print\s+(?:it|this|that))\W*$", re.I)),
]


def print_question(message: str) -> str | None:
    """"time" or "how" when the whole message asks about printing the open part, else None."""
    if len(message) > 120 or re.search(r"\b(?:make|change|holds?|supports?|carry|carries|withstand|strong|break|kg|lbs?|pounds?|newtons?|loads?|and)\b", message, re.I):
        return None
    return next((name for name, rx in _PRINTING if rx.search(message)), None)
