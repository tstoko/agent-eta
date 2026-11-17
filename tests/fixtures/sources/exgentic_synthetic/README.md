# Synthetic Exgentic chat-only v2 fixture

Hand-written; **contains no upstream data**. It mirrors the row/span shape described by the
Exgentic Agent LLM Traces v2 dataset card and `scripts/build_agent_llm_traces.py` at revision
`ccd4c607cb708b4bb9e043bdc63a9013df35a9bc` so the `exgentic_chat_v2` parser can be exercised
while the source remains `review_required`.

Content-bearing attributes deliberately hold `SYNTHETIC_*_MARKER` strings and a fake
`sk-synthetic…` key; tests assert none of them reach canonical records.
