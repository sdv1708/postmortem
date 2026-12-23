# We write the model loop and manage context in our own code

Decided 2026-12-23.

The loop that runs an **Investigation** is written in this repository, on the official `anthropic` and `openai` Python packages, behind one model client interface. Our code, not a provider feature, decides what stays in the context of the model. We chose this because the loop and its context management are the parts that this project sets out to show and measure, and because one **Trajectory** must replay the same way on two providers.

## The decision

- One model client interface with 2 adapters: Anthropic and OpenAI. A third route is any endpoint that accepts the OpenAI request format, which covers hosted open-weight models.
- Each **Reasoning Role** can run on either provider. The **Falsifier** and the **Finding Gate** use the family that the **Investigator** does not use.
- Context is managed in 5 ways:
  1. A static prefix holds the system text, the tool definitions, and the evidence overview. It stays byte-identical for a whole Investigation, so the provider cache can serve it.
  2. Each tool output has a size limit and a cursor for the next page.
  3. Recorded **Findings** are the durable memory of an Investigation. They stay in context when older tool output goes.
  4. Old tool output is cleared at planned points, not at random, and is replaced by a short stub that names the call.
  5. The Falsifier starts with a fresh context.
- The tool set is fixed for a whole Investigation.

## Facts from the provider documentation, read 2026-12-23

- A change to the tool definitions breaks the prompt cache on both providers.
- Clearing tool output or compacting the conversation invalidates the cached prefix on both providers.
- The current Claude models reject a forced tool choice, so the loop uses automatic tool choice with strict tool schemas.
- Anthropic's context editing and compaction features are in beta. The status of OpenAI's compaction feature was not confirmed.

## Considered options

- **OpenAI Agents SDK** (MIT license, supports other providers through adapters). Rejected. It owns the loop and the session, which are the parts that we must control, measure, and show.
- **Claude Agent SDK.** Rejected. It runs the bundled Claude Code program, it serves one provider, and its license is Anthropic's commercial terms.
- **Provider-side context management** (context editing, compaction). Rejected for the first version. The features differ between the two providers, some are in beta, and a server-side edit cannot be replayed from our own record. It can be an experiment later, measured against our own method.

## Consequences

- We own retry and backoff, rate-limit handling, the check of the stop reason, and token and cost accounting. The provider packages retry 2 times by default; the loop must record each attempt.
- Each provider call gets one record with its latency, tokens, cached tokens, stop reason, and cost. The operations dashboard reads these records.
- A recorded Trajectory can be replayed in CI with no API key.
- Provider prices and features change. The adapters are the only code that knows a provider.
