"""The words a generated request is made of, and a record of every number in it.

Each number is written through a `Voice`, which notes what it claims ("this plate is 100 long") and, once the sentence is
finished, where in the text it stands. verify.py measures each claim on the built machine, and refuses a request that has a
number no claim covers. Ordinary code, seeded: the same random state gives the same words.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any

OPEN, MID, SHUT = "\ue000", "\ue001", "\ue002"          # around a claim: OPEN index MID the words SHUT
MARKED = re.compile(f"{OPEN}(\\d+){MID}([^{SHUT}]*){SHUT}")
NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]

# ------------------------------------------------------------------------------------------ nouns, by the part they stand for
NOUNS: dict[str, list[str]] = {
    "plate": ["plate", "plate", "plate", "mounting plate", "flat plate", "base plate", "panel"],
    "base": ["base plate", "base plate", "base", "bottom plate", "lower plate"],
    "lower": ["base plate", "bottom plate", "lower plate", "lower plate"],
    "upper": ["top plate", "upper plate", "upper plate", "second plate"],
    "middle": ["middle plate"],
    "arm": ["arm", "arm", "arm", "flat arm", "lever", "bar", "flat bar"],
    "disc": ["disc", "disc", "disk", "round disc", "turntable", "round plate", "platter"],
    "wheel": ["wheel"],
    "drum": ["drum", "drum", "drum", "roller", "spool", "cylinder"],
    "pulley": ["flat pulley", "pulley", "collar", "hub", "knob", "round knob"],
    "post": ["spacer", "spacer", "standoff", "standoff", "post", "pillar", "round spacer", "column"],
    "leg": ["leg", "leg", "leg", "foot", "round leg"],
    "shelf": ["shelf", "shelf", "plate", "plate", "tray", "deck", "tier"],
    "block": ["block", "block", "solid block", "rectangular block", "box"],
    "bracket": ["bracket", "L-bracket", "L bracket", "angle bracket", "L-shaped bracket"],
    "support": ["bracket", "upright bracket", "L-bracket", "upright support", "support"],
    "shaft": ["shaft", "shaft", "axle", "rod"],
    "bearing": ["ball bearing", "ball bearing", "bearing"],
    "gear": ["gear", "spur gear"],
    "side": ["side wall", "end block", "support block", "side plate", "wall"],
    "upright": ["upright plate", "vertical plate", "standing plate", "wall plate"],
    "angle": ["angle bracket", "L-bracket", "corner bracket", "bracket"],
}
PLURAL = {"foot": "feet", "box": "boxes", "shelf": "shelves"}
PLAIN = ("l", "shaped", "flat", "round", "solid", "rectangular", "ball", "spur")         # words of a noun that its id does without


def slug(noun: str) -> str:
    """The id a part gets from the word the request calls it by: "flat pulley" is `pulley`, "top plate" `top_plate`."""
    words = re.split(r"[\s-]+", noun.lower())
    return "_".join([w for w in words if w not in PLAIN] if words != ["round", "plate"] else words)



MOTOR = ["NEMA 17 motor", "NEMA 17 motor", "NEMA 17 stepper", "NEMA 17 stepper motor", "NEMA17 motor", "NEMA17", "NEMA 17"]
PLAIN_MOTOR = ["stepper motor", "motor", "stepper"]
STEPPERONLINE = ["StepperOnline NEMA 17 motor", "StepperOnline NEMA 17", "StepperOnline 17HS19-2004S1 motor", "17HS19-2004S1 stepper",
                 "StepperOnline NEMA 17 stepper", "StepperOnline motor", "StepperOnline stepper", "17HS19-2004S1", "17HS19-2004S1 motor from StepperOnline"]
MATERIAL_WORDS = {
    "petg": ["PETG"], "pla": ["PLA"], "abs": ["ABS"], "asa": ["ASA"], "nylon": ["nylon"], "pom": ["POM", "Delrin"], "pc": ["polycarbonate"],
    "al6061": ["aluminium", "aluminum", "alu", "6061 aluminium"], "steel1018": ["steel", "mild steel"], "ss304": ["stainless steel", "stainless"],
    "brass": ["brass"]}
# how a size is said: (dimension, words after the number, the noun for "with a ... of")
ADJECTIVES = {
    "length": (["long"], ["length"]), "width": (["wide"], ["width"]), "thickness": (["thick"], ["thickness"]),
    "height": (["high", "tall"], ["height"]), "face": (["wide"], ["width"]), "face_width": (["wide"], ["face width", "width"]), "wall": (["thick"], ["thickness"]), "upright_height": (["high", "tall"], ["height"]), "diameter": (["in diameter", "across", "diameter"], ["diameter"])}

OPENERS = ["", "", "", "", "I need ", "I want ", "Design ", "Make ", "Build ", "Make me ", "Please design ", "Give me ", "I'm looking for ", "We need ",
           "I'd like ", "Design me ", "Model ", "Create ", "Looking for ", "Need ", "Please make ", "ok so I need ", "Hi, I need ", "Hello! I would like ",
           "basically I want ", "I'm trying to make ", "What I need is ", "We want to build ", "Let's make ", "Please build me ",
           "Can you make ", "Could you design ", "hey, can you make ", "Can you design ", "Could you make me ", "Can I get ", "Would you design "]
PLAIN_OPENERS = [x for x in OPENERS if not re.search(r"\b(can|could|would) (you|i)\b", x, re.I)]


def asks(opener: str) -> bool:
    """Whether a sentence that begins so ends in a question mark."""
    return opener not in PLAIN_OPENERS


# Free-standing sentences, each with what must be true of the machine for it to be said ("" = it says nothing of the machine).
# factory.py says one only when it is true; verify.py reads the request again, by rules of its own, and refuses the pair if it isn't.
CLOSERS: list[tuple[str, str]] = [
    (" Thanks.", ""), (" Thanks!", ""), (" Please.", ""), (" Thank you", ""), (" It's for a school project.", ""), (" It's a prototype.", ""),
    (" This is for a test rig in my workshop.", ""), (" I'd like to see it today.", ""), (" It's my first machine, so be kind.", ""),
    (" The rest is up to you.", "open"), (" Pick sensible sizes for the rest.", "open"), (" Choose whatever you need for the rest.", "open"),
    (" Anything I didn't mention is your call.", "open"), (" I don't care about the other dimensions.", "open"),
    (" It should all be 3D printable.", "printable"), (" I want to 3D print every part I can't buy.", "printable"), (" Everything except the bought parts gets 3D printed.", "printable"),
    (" Keep it simple.", "simple"), (" Nothing fancy.", "simple"), (" As few parts as possible.", "simple"),
    (" No duty or load to check.", "no duty"), (" There's no particular load on it.", "no duty"),
    (" No motor needed.", "no motor"), (" It's turned by hand, no motor.", "turned by hand"), (" No electronics, just the mechanics.", "no motor"), (" I only need the mechanical parts.", "no motor"),
    (" No gears.", "no gears"), (" Direct drive, no gears.", "direct"), (" No gearbox please, the motor drives it directly.", "direct"),
    # words of parts FORGE doesn't have, in requests it can answer: said to be left out
    (" No springs or belts please.", ""), (" The belt and pulleys come later, leave them out.", ""), (" I'll add the electronics myself.", ""),
    (" I already have a driver and a power supply.", ""), (" Leave out the hinge and the magnets for now.", ""), (" You don't need to model the camera that goes on it.", ""),
    (" It doesn't need a lead screw or a belt.", ""), (" The wiring isn't your problem.", ""), (" A servo would be overkill here.", ""),
    (" Earlier I thought about a chain drive, but not any more.", ""), (" Don't bother with a spring.", "")]
# said before the request; they say nothing of the machine
CONTEXTS = ["I'm building a test bench. ", "This is for my workshop. ", "My students need this for a demo. ", "It's for a display in a shop window. ", "I'm making a camera rig. ",
            "Quick one: ", "Second try. ", "For a science fair: ", "I teach physics and want to show how this works. ", "This goes on my desk. ",
            "I'm new to CAD. ", "Part of a bigger machine: ", "For an art installation: ", "I run a small repair shop. "]


def strip(text: str) -> tuple[str, dict[int, tuple[int, int]]]:
    """The text without its marks, and where each claim stands in it."""
    out, spans, at = [], {}, 0
    for m in MARKED.finditer(text):
        out.append(text[at:m.start()])
        here = sum(map(len, out))
        out.append(m[2])
        spans[int(m[1])] = (here, here + len(m[2]))
        at = m.end()
    out.append(text[at:])
    return "".join(out), spans


def bare(text: str) -> str:
    return strip(text)[0]


def article(text: str) -> str:
    """ "a" or "an" in front of it, by how it is said: an 80 mm wheel, an 11 mm rod, a 100 mm plate, an M3 screw."""
    t = bare(text).lstrip(" (")
    if m := re.match(r"\d+", t):
        an = m[0][0] == "8" or m[0] in ("11", "18")
    else:
        an = t[:1].lower() in "aeio" or t[:2].lower() == "up" or re.match(r"(M\d|L[- ]|NEMA(?!))", t) is not None
    return ("an " if an else "a ") + text


def join(items: list[str], last: str = " and ") -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + last + items[-1]


@dataclass
class Named:
    """A part, or a group of alike parts, as the request speaks of it."""
    ids: list[str]
    kind: str                                   # plate, arm, motor, bearing …: which words and claims it takes
    noun: str
    sizes: dict[str, float] = field(default_factory=dict)        # the sizes the request states (mm), by dimension
    material: str | None = None                                   # stated material
    many: str | None = None                                       # its plural, where it is not noun + s
    counted: bool = True                                          # whether the number of them is said
    met: bool = False
    hardware: str | None = None                                   # the library item its noun names
    extra: str = ""                                               # words that always follow its first mention (marked)

    @property
    def n(self) -> int:
        return len(self.ids)

    @property
    def stem(self) -> str:
        """post for post_1 … post_4, and the id itself for a single part."""
        return self.ids[0] if self.n == 1 else self.ids[0].rpartition("_")[0]

    def plural(self) -> str:
        head, _, tail = self.noun.rpartition(" ")
        word = PLURAL.get(tail, tail + "s")
        return self.many or (head + " " if head else "") + word


class Voice:
    """One person's way of writing: units, crosses, spelled-out counts, how terse. Holds the claims made so far."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.claims: list[dict[str, Any]] = []
        self.parts: list[Named] = []
        self.unit = rng.choices(["mm", "cm", "inch"], [74, 18, 8])[0]
        self.gap = rng.choices([" ", ""], [70, 30])[0]
        self.cross = rng.choices([" x ", " × ", "x", " by ", "×", "*"], [40, 18, 22, 14, 5, 1])[0]
        self.spelled = rng.random() < 0.65                       # counts as words
        self.inch_word = rng.choice(["inch", "inches", "in", '"'])
        self.mm_word = rng.choices(["mm", "millimetres", "millimeters"], [94, 3, 3])[0]
        self.terse = rng.random() < 0.22
        self.unitless = self.terse and self.unit == "mm" and rng.random() < 0.3     # "plate 100x80x6"
        self.british = rng.random() < 0.5

    # ---------------------------------------------------------------- claims
    def mark(self, text: str, **claim: Any) -> str:
        self.claims.append(claim)
        return f"{OPEN}{len(self.claims) - 1}{MID}{text}{SHUT}"

    # ---------------------------------------------------------------- numbers
    def _as(self, mm: float) -> tuple[str, str]:
        """(digits, unit) of a length in this person's units, exact; small or odd ones stay in mm."""
        if self.unit == "inch":
            q = mm / 25.4
            if abs(q * 4 - round(q * 4)) < 1e-9 and q >= 0.5:
                return f"{round(q * 4) / 4:g}", "inch"
        if self.unit == "cm" and mm >= 10 and abs(mm * 10 - round(mm * 10)) < 1e-9:
            return f"{mm / 10:g}", "cm"
        return f"{round(mm, 4):g}", "mm"

    def _unit(self, digits: str, unit: str, adjective: bool = False) -> str:
        if unit == "mm":
            return "" if self.unitless else self.gap + self.mm_word if self.mm_word == "mm" else " " + self.mm_word
        if unit == "cm":
            return self.gap + "cm"
        if self.inch_word == '"':
            return '"'
        one = digits == "1" or adjective
        return " " + ("inch" if one and self.inch_word == "inches" else "inches" if self.inch_word == "inch" and not one else self.inch_word)

    def length(self, mm: float, adjective: bool = False, **claim: Any) -> str:
        d, u = self._as(mm)
        return self.mark(d + self._unit(d, u, adjective), value=mm, **claim)

    def dims(self, sizes: list[tuple[str, float]], part: Named, adjective: bool = True) -> str:
        """100 x 80 x 6 mm: one claim for each number, with one unit at the end when they share it."""
        said = [self._as(v) for _, v in sizes]
        out = []
        if len({u for _, u in said}) > 1:                      # not all exact in inches: all of them in mm then
            said = [(f"{round(v, 4):g}", "mm") for _, v in sizes]
        each = self.rng.random() < 0.15                           # 100mm x 80mm
        for k, ((dim, v), (d, u)) in enumerate(zip(sizes, said)):
            tail = self._unit(d, u, adjective) if each or k == len(said) - 1 else ""
            out.append(self.mark(d + tail, kind="size", parts=part.ids, dim=dim, value=v))
        return (" x " if each and self.cross.strip() == self.cross else self.cross).join(out)

    def count(self, n: int, spelled: bool | None = None, **claim: Any) -> str:
        words = NUMBERS[n] if (self.spelled if spelled is None else spelled) and n <= 12 else str(n)
        if n == 2 and self.rng.random() < 0.08:
            words = "a pair of"
        return self.mark(words, value=n, **claim)

    def number(self, v: float, unit: str, **claim: Any) -> str:
        return self.mark(f"{v:g}{unit}", value=v, **claim)

    # ---------------------------------------------------------------- names
    def pick(self, options: list[str]) -> str:
        return self.rng.choice(options)

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def named(self, ids: list[str] | str, kind: str, noun: str | None = None, **kw: Any) -> Named:
        ids = [ids] if isinstance(ids, str) else ids
        self.parts.append(Named(ids, kind, noun or self.pick(NOUNS[kind]), **kw))
        return self.parts[-1]

    def met(self) -> list[Named]:
        """The parts the text has spoken of."""
        return [p for p in self.parts if p.met]

    def noun(self, p: Named, many: bool) -> str:
        text = p.plural() if many else p.noun
        if p.hardware:                                             # "NEMA 17 motor", "608 bearings": the number names the item
            found = re.search(r"NEMA ?17|17HS19-2004S1|\b6[0-9]{2,3}\b|StepperOnline", text)
            if found:
                whole = re.search(r"StepperOnline [\w\- ]*?(NEMA ?17|17HS19-2004S1)", text) or found
                text = text[:whole.start()] + self.mark(whole[0], kind="hardware", parts=p.ids, value=p.hardware) + text[whole.end():]
        return text

    def _adjective(self, dim: str, v: float, p: Named) -> str:
        words = ADJECTIVES[dim][0]
        if self.unitless and dim == "diameter":                    # "8 in diameter" would read as inches
            words = words[1:]
        return f"{self.length(v, kind='size', parts=p.ids, dim=dim)} {self.pick(words)}"

    def first(self, p: Named, bare_dim: str | None = None, flat: tuple[str, ...] = (), lead: str | None = None, article_: bool = True) -> str:
        """A part's first mention, with the sizes and the material the request states. `bare_dim` is the size a number alone
        stands for ("an 80 mm wheel"); `flat` are the dimensions of "100 x 80 x 6 mm" in order."""
        p.met = True
        many = p.n > 1
        sizes = dict(p.sizes)
        pre, post = [], []
        if p.material:
            word = self.mark(self.pick(MATERIAL_WORDS[p.material]), kind="material", parts=p.ids, value=p.material)
            pre.append(word)
        run = [d for d in flat if d in sizes]
        whole = len(run) >= 2 and run == list(flat[:len(run)])
        if whole and self.chance(0.8):
            here = [(d, sizes.pop(d)) for d in run]
            if len(here) == 2 and here[0][1] == here[1][1] and self.chance(0.4):
                v = here[0][1]
                d, u = self._as(v)
                text = self.mark(d + self._unit(d, u, True), kind="size", parts=p.ids, dim=here[0][0], value=v, also=here[1][0]) + " square"
            else:
                text = self.dims(here, p)
            how = self.rng.random()
            if how < 0.62 and not self.terse:
                pre.insert(0, text)
            elif how < 0.8 or self.terse:
                post.append(text if self.terse else self.pick(["of ", "measuring ", "that measures "] if not many else ["of ", "measuring "]) + text)
            else:
                post.append(f"({text})")
        elif bare_dim in sizes and not (many and self.unitless) and (self.chance(0.6) or self.terse and self.chance(0.5)):
            v = sizes.pop(bare_dim)
            text = self.length(v, True, kind="size", parts=p.ids, dim=bare_dim)
            if bare_dim == "diameter" and self.chance(0.2):
                text = text + self.pick([" diameter", " dia"])
            pre.insert(0, text)
        rest = list(sizes.items())
        if rest and not pre[:1] and self.chance(0.45) and not self.terse and rest[0][0] != "diameter":
            dim, v = rest.pop(0)
            pre.insert(0, f"{self.length(v, True, kind='size', parts=p.ids, dim=dim)} {self.pick(ADJECTIVES[dim][0])}")
        if rest:
            how = self.rng.random()
            if how < 0.2 and not self.terse:
                post.append("with " + join([article(self.pick(ADJECTIVES[d][1]) + " of " + self.length(v, kind="size", parts=p.ids, dim=d))
                                            for d, v in rest]))
            else:
                said = [self._adjective(d, v, p) for d, v in rest]
                if how < 0.35:
                    post.append("(" + ", ".join(said) + ")")
                elif how < 0.45 and not self.terse:
                    post.append(("that are " if many else "that is ") + join(said))
                else:
                    post.append(join(said, ", " if self.terse else " and "))
        text = " ".join([*pre, self.noun(p, many), *post])
        if p.extra:
            text += " " + p.extra
        if lead is not None:
            return f"{lead} {text}"
        if many:
            digit = bare(text)[:1].isdigit()                       # "4 80 mm legs" is hard to read: "four 80 mm legs"
            return (self.count(p.n, True if digit else None, kind="count", parts=p.ids) + " " if p.counted else "") + text
        return text if self.terse or not article_ else article(text)

    def the(self, p: Named) -> str:
        return ("" if self.terse else "the ") + (p.plural() if p.n > 1 else self.short(p))

    @staticmethod
    def short(p: Named) -> str:
        if p.kind == "motor":
            return "motor"
        return p.noun

    def slip(self, text: str) -> str:
        """One or two typing mistakes, in long words that are not part of a claim."""
        for _ in range(self.rng.choice([1, 1, 2])):
            spots = [m for m in re.finditer(r"(?<![\w-])[a-z]{6,}(?![\w-])", text) if SHUT not in text[m.end():].split(OPEN)[0]]
            if not spots:
                break
            m = self.rng.choice(spots)
            word, k = m[0], self.rng.randrange(1, len(m[0]) - 2)
            new = self.rng.choice([word[:k] + word[k + 1:], word[:k] + word[k + 1] + word[k] + word[k + 2:], word[:k] + word[k] + word[k:]])
            text = text[:m.start()] + new + text[m.end():]
        return text

    # ---------------------------------------------------------------- the finished text
    def finish(self, text: str) -> tuple[str, list[dict[str, Any]]]:
        """Plain text and its claims, each with the place and the words it stands at."""
        text = re.sub(r"[ \t]+", " ", text).replace(" ,", ",").replace(" .", ".").replace(" ;", ";").replace("..", ".").strip()
        if self.unitless:                                          # "75 x 30 in the middle" would read as inches
            text = re.sub(r"(\d" + SHUT + ") in (?!diam)", r"\1, in ", text)
        if not self.terse and not text.startswith("hey"):         # a capital at the start of each sentence
            text = re.sub(r"(^|[.!?] )(" + OPEN + r"\d+" + MID + r")?([a-z])", lambda m: m[1] + (m[2] or "") + m[3].upper(), text)
        roll = self.rng.random()
        if roll < 0.12 or self.terse and roll < 0.5:
            text = text.lower()
        if roll > 0.9:
            text = text.rstrip(".")
        if self.rng.random() < 0.09:
            text = self.slip(text)
        if self.rng.random() < 0.05:                               # no commas at all
            text = re.sub(r", (?![^" + OPEN + "]*" + SHUT + ")", " ", text)
        plain, spans = strip(text)
        out = []
        for i, c in enumerate(self.claims):
            if i in spans:
                a, b = spans[i]
                out.append({"text": plain[a:b], "at": [a, b]} | c)
        return plain, out
