"""The design-agent benchmark harness.

A language model, reached through an OpenAI-compatible chat-completions API, is given a written
design brief and FORGE's MCP tools. It designs the part; FORGE's deterministic code then grades
the saved design against the brief's requirements, independently of anything the model said.

The model is the only AI here. Everything else in this package is plain code: the HTTP clients,
the loop that relays tool calls, the transcript writer, the grader (which asks FORGE's
`check_requirements` tool, deterministic engineering code) and the evidence writer.

Modules:
- `briefs`     load and strictly validate a brief set (`backend/scripts/agent_briefs/<set>.json`)
- `model`      OpenAI-compatible model client: retries, quota stop, usage
- `mcp_client` FORGE's MCP endpoint over HTTP, and tool schemas in the model API's format
- `prompt`     the fixed prompt every model gets (committed, recorded in every transcript)
- `agent`      the agent loop with caps, context shortening and atomic, resumable transcripts
- `grade`      outcome per run from FORGE's own checker, and the "numbers stated correctly" measure
- `evidence`   README.md and results.json from the transcripts and grades
- `runner`     runs a set: models × briefs × attempts, skipping complete transcripts
"""
