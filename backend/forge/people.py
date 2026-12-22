"""Is a strength question about a load FORGE may check? Kept apart from the parser: the parser's own vocabulary is read from its source.
The words below catch the usual wordings; `ALWAYS` goes with every answer, whatever the wording."""
import re

ALWAYS = "The load is spread over the whole loaded face; at one end it bends the part more. Not for parts that hold a person."
# a person at the end of a phrase: "my son", "a kid on it"; "her laptop", "a baby camera" and "my son's bag" name things
_PERSON = re.compile(
    r"\b(?:persons?|people|humans?|adults?|m[ae]n|wom[ae]n|guys?|lady|ladies|dudes?|kids?|child(?:ren)?|bab(?:y|ies)|infants?|newborns?|toddlers?|teen(?:ager)?s?|boys?|girls?|"
    r"someone|somebody|anyone|anybody|everyone|sons?|daughters?|grand(?:son|daughter|kid|child|ma|pa|mother|father|parent)\w*|husband|wife|spouse|partner|boyfriend|girlfriend|"
    r"mom|mum|mother|dad|father|parents?|brothers?|sisters?|cousins?|uncle|aunt|nephew|niece|family|friends?|guests?|users?|patients?|students?|workers?|hikers?|climbers?|"
    r"riders?|gymnasts?|athletes?|dancers?|myself|yourself|himself|herself|me|him|her|us|you|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[ -]?(?:year|yr|month)s?[ -]?olds?|"
    r"(?:my|your|his|her|our|body)[ -]?(?:own )?(?:weight|body|bodyweight))"
    r"(?=\s*(?:$|[^\w\s'’]|\d|(?:who|that|of|on|in|if|and|or|at|while|when|safely|sitting|standing|sits?|stands?|hanging|hangs?|climbing|climbs?|jumping|swinging|"
    r"leaning|weighing|weighs|with|to|from|too|also|please|without|as|under|up|for)\b))")
ON_IT = re.compile(r"\b(?:can|could|may|will|would|is it (?:ok|okay|safe)|safe) (?:(?:i|we|you|to|he|she|they|it|someone|somebody|people|(?:a|my) [a-z]+)\s+)+(?:be used to\s+)?(?:sit|stand|climb|step|swing|lie|jump)\s+(?:on|up|from|in)\b|"
                   r"\b(?:sit|stand|climb|step|swing|jump) on (?:it|this|that)\b")
AT_THE_END = re.compile(r"\b(?:at|on|from|near|off|by|over|to)\s+(?:of\s+)?(?:the |its |one |an? )?(?:[a-z]+ )?(?:end|tip|edge|front|corner|side)\b")


def holds_people(t: str) -> bool:
    """"will it hold my son?", "size it for a person", "can i stand on it?". Not "show me", "a baby monitor" or "a kid's coat"."""
    said = re.sub(r"\b(?:(?:tell|show|give|for|let|help|ask(?:ing)?)\s+(?:me|us)|(?:can|could|do|will|would) you|you (?:think|say|know))\b", " ", t)
    return bool(_PERSON.search(said) or ON_IT.search(said))
