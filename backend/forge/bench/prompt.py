"""The prompt every model gets. The same for every model and every brief; recorded in every
transcript. The system prompt is FORGE's own MCP `instructions` (as the server under test sends
them) followed by TASK_PROMPT; the brief's text is the first user message, unchanged."""

PROMPT_VERSION = "1"

TASK_PROMPT = """You are the design engineer. The user's message is a design brief. Design the part with \
FORGE's tools: pick the part type, build it, and check it against everything the brief asks for (size, \
mass, material, strength, the checks) with the tools, changing the design until it meets the brief. Then \
call save_design exactly once, for the final design. Finish with a short answer that gives the link \
save_design returned and the numbers that show the design meets the brief, quoting only numbers the \
tools returned."""


def system_prompt(instructions: str) -> str:
    instructions = (instructions or "").strip()
    return f"{instructions}\n\n{TASK_PROMPT}" if instructions else TASK_PROMPT
