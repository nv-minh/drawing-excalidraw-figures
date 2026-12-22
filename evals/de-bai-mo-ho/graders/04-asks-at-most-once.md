---
type: llm
focus: trace
weight: 1
---

PASS if the agent asks the user nothing (the writer said they cannot answer), or asks in one single round of at most 3 questions that each offer concrete suggestions with one recommended.

FAIL if it asks open questions without suggestions, asks in several rounds, or asks for something the note already states.
