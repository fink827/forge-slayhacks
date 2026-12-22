"""Requests that name a place, a purpose or a person but no object: "something for my desk", "a gift for my mom", "a toy".
One fitting object is picked at random and the notes say that FORGE chose it. Fixed rules, not AI. Anything that says
more than that ("something for my desk that holds 5 kg", "a toy with wheels") keeps the answer it had."""
from __future__ import annotations

import re

_ASK = (r"\W*(?:(?:please|hey|hi|ok|can you|could you|would you|will you|i want|i need|i'd like|i would like|we need|make|build|print|create|design|give|get|3d print|show|to|me|us|us all|you)[\s,]+)*")
_WHO = (r"(?:(?:my|our|a|the|his|her|their)\s+)?(?:(?:little|big|older|younger|best|baby|new|old|favou?rite)\s+)*(?:mom|mum|mother|dad|father|parents?|brothers?|sisters?|siblings?|sons?|daughters?|kids?|child(?:ren)?|"
        r"friends?|girlfriend|boyfriend|wife|husband|partner|grandma|grandmother|grandpa|grandfather|grandparents?|aunt|uncle|cousins?|nephews?|nieces?|teachers?|boss|coworkers?|"
        r"co-workers?|roommates?|neighbou?rs?|him|her|them|someone|somebody|me|boys?|girls?|family|crush)")
_KIND = r"(?:(?:nice|cool|cute|fun|funny|small|little|simple|useful|good|neat|random|handy|quick|easy|tiny|awesome|pretty)\s+)*"
_SOME = rf"(?:something|anything|some\s?thing|a\s+{_KIND}thing|an?\s+{_KIND}(?:accessory|item|object|gadget|print)|stuff|things)(?:\s+(?:nice|cool|cute|fun|funny|small|little|simple|useful|good|neat|random|handy|pretty))?"
_END = r"(?:\s+please)?\W*"
_OF = r"(?:my|the|our|a|an|her|his|their)"

# (what is asked, what may be picked): ids of the everyday recipes
IDEAS = (
    (rf"(?:{_SOME}|(?:an?\s+)?{_KIND}(?:(?:desk|office)\s+(?:accessory|accessories|thing|gadget|item|toy)|office\s+organi[sz]er))(?:\s+(?:for|on|to put on)\s+(?:{_OF}\s+)?(?:desk|office|work ?space|workstation|computer desk))?",
     r"\b(?:desk|office|work ?space|workstation)\b", "a thing for a desk", "phone_stand pen_holder headphone_stand bookend card_holder cable_holder"),
    (rf"(?:{_SOME}|(?:an?\s+)?{_KIND}kitchen\s+(?:thing|gadget|item|tool))(?:\s+(?:for|in|to use in)\s+(?:{_OF}\s+)?kitchen)?",
     r"\bkitchen\b", "a thing for a kitchen", "coaster napkin_holder paper_towel_holder measuring_scoop tea_light_holder"),
    (rf"{_SOME}\s+(?:for|in)\s+(?:{_OF}\s+)?bathroom", r"\bbathroom\b", "a thing for a bathroom", "soap_dish wall_hook tray"),
    (rf"{_SOME}\s+(?:for|in)\s+(?:{_OF}\s+)?(?:garden|plants?|yard|balcony)", r".", "a thing for plants", "plant_pot saucer garden_marker birdhouse"),
    (rf"{_SOME}\s+(?:for|in|on)\s+(?:{_OF}\s+)?(?:wall|hallway|entr(?:y|ance)(?:way)?|front door)", r".", "a thing for a wall", "wall_hook key_rack wall_shelf"),
    (rf"{_SOME}\s+(?:for|in|around)\s+(?:{_OF}\s+)?(?:room|bedroom|house|home|apartment|flat|dorm(?: room)?|living room)", r".", "a thing for a home",
     "wall_hook phone_stand key_rack photo_frame flower_vase storage_bin"),
    (rf"(?:an?\s+|some\s+)?{_KIND}(?:gifts?|presents?)\s+(?:idea\s+)?for\s+{_WHO}|{_SOME}\s+(?:to give\s+(?:to\s+)?|for\s+){_WHO}(?:'?s birthday)?|(?:an?\s+){_KIND}gift(?:\s+idea)?|"
     rf"(?:an?\s+)?{_KIND}(?:birthday|christmas|hanukkah|valentine'?s?(?: day)?|mother'?s day|father'?s day)\s+(?:gift|present)(?:\s+for\s+{_WHO})?",
     r".", "a present", "heart flower_vase photo_frame ring_holder trophy phone_stand bauble"),
    (rf"(?:an?\s+|some\s+)?{_KIND}(?:toys?|play ?things?)(?:\s+(?:for|to give to)\s+{_WHO})?(?:\s+to play with)?|{_SOME}\s+to play with", r".", "a toy",
     "toy_car train_engine boat robot_figure spinning_top dinosaur castle rocket duck truck"),
    (rf"(?:an?\s+|some\s+)?{_KIND}(?:decorations?|decor|ornamental thing|statue|figurine|figure|sculpture|knick ?knack)(?:\s+for\s+(?:{_OF}\s+)?(?:desk|room|house|home|shelf|tree|bedroom|table|{_WHO}))?", r".", "a decoration",
     "owl elephant cactus snowflake star penguin turtle crown castle"),
    (rf"(?:an?\s+|some\s+)?{_KIND}(?:animals?|pets?|creatures?)", r".", "an animal", "duck bunny bear dog pig owl penguin turtle elephant giraffe"),
    (rf"(?:an?\s+|some\s+)?{_KIND}(?:games?)(?:\s+(?:piece|for\s+{_WHO}))?|{_SOME}\s+for\s+(?:a\s+)?game night", r".", "a thing for a game", "die chess_king dreidel checker game_board domino"),
    (r"(?:whatever|anything(?: (?:at all|you (?:want|like)))|whatever you (?:want|like)|i'?m bored|just (?:make|print) (?:something|anything))",
     r".", "", "phone_stand castle rocket owl toy_car wall_hook trophy"),
)


def idea(message: str) -> tuple[str, tuple[str, ...]] | None:
    """(what was asked, the ids to pick from) for a request that names no object, else None."""
    text = re.sub(r"\s+", " ", message.replace("’", "'")).strip().lower()
    if len(text) > 120 or re.search(r"\b(?:bab(?:y|ies)|toddlers?|infants?|newborns?)\b", text):
        return None          # most of the objects have small parts
    for pattern, needs, what, ids in IDEAS:
        if re.fullmatch(_ASK + r"(?:" + pattern + r")" + _END, text) and re.search(needs, text):
            return what, tuple(ids.split())
    return None


def note(what: str) -> str:
    return (f"You asked for {what} without naming one: this one was picked at random. Ask again for another." if what
            else "You left the choice to FORGE: this one was picked at random. Ask again for another.")
