# Open questions

These are the decisions the proof of concept in [build-sequence.md](build-sequence.md) still has to make. Each one names the doc that will close it.

A decision that has been made is not kept here. It is stated in the doc that owns its area, with the reason where the reason matters, and the question is removed from this list. [architecture.md](architecture.md) maps each part of the system to its doc.

A decision that can wait until after the proof of concept is not kept here either. It is in [future-work.md](future-work.md), with the work it belongs to.

The other docs name a question by its number in this list. When a question is removed and the numbers after it change, the references change with them.

## The arc-planning agent

1. **How long may a conversation thread grow?** Nothing trims or summarizes a thread. Each turn sends the whole conversation to the model, with its tool calls and their results, so a turn's input grows with every turn before it. For now the reset is a new conversation, which [architecture/agents.md](architecture/agents.md) gives the writer. The bible carries the story's state, so a new conversation loses the dialogue and not the work. Open: whether that is enough, or whether a long thread is trimmed, summarized, or stripped of old tool results, and whether the writer is told when a thread is long. An evaluation run starts on a new conversation, so the runs do not show this. The input tokens of each turn in the call log do. Close this in the agents doc, and in [architecture/prompt-assembly.md](architecture/prompt-assembly.md) if a turn's messages are rewritten, once the chat has been used on a long conversation.
