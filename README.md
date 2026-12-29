# Agent Harness POC

A customer support agent that shows what an **agent harness** is, by running the same request on the
same local model with and without one.

## What is an agent harness?

A language model takes in text and produces text. It cannot look up an order, issue a refund, or
remember yesterday. An agent harness is the ordinary code around the model that makes those things
possible and keeps them under control.

**Agent = Model + Harness**

```
customer message
      |
      v
+-> HARNESS  builds the prompt, adds memory, trims old history
|     |
|     v
|   MODEL    answers, or asks to use a tool
|     |
|     +-- answer ------> HARNESS checks it against the database --> customer
|     |
|     +-- tool request
|           |
|           v
|   HARNESS  checks arguments and permission, may ask a person, runs the tool
|     |
+-----+  the result, or the error, goes back to the model
```

The model decides **what to try**. The harness decides **what happens**.

| Part | File | What it does here |
|---|---|---|
| Agent loop | `harness/loop.py` | Repeats model, tool, result until there is an answer |
| Tools | `harness/tools.py` | Describes tools to the model, checks arguments, runs them |
| Permissions | `harness/permissions.py` | Allows, denies, or asks a person |
| Context | `harness/context.py` | Drops the oldest tool results when history gets long |
| Memory | `harness/memory.py` | Carries customer notes into later runs |
| Verification | `harness/verifier.py` | Catches false refund claims and promises to act that were never carried out |
| Limits and errors | `harness/loop.py` | Caps steps, blocks repeated calls, returns failures to the model |
| Performance log | `harness/metrics.py` | Times every model call for the dashboard |
| Trace | `harness/events.py` | Records each step and whether the model or the harness did it |

## Set up and run

Requires [uv](https://docs.astral.sh/uv/) and [Ollama](https://ollama.com/). No API key is needed.

```
ollama pull qwen3:4b-instruct
uv sync
uv run python -m web.app
```

Open http://127.0.0.1:8000. If the page says it cannot reach Ollama, start the Ollama app.

Settings are environment variables: `HARNESS_MODEL`, `HARNESS_PORT` and `HARNESS_OLLAMA_URL`.

Run the tests with `uv run pytest`. They use scripted replies, so they need no model.

## Demo script

The diagram shows the model inside the harness. Use the switches for *Memory*, *Context*, *Verification* and
*Permissions* to turn parts off. The line above the diagram explains each step.

Press **Reset shop data and memory** before you begin, and again whenever a refund needs to be repeated.

1. **Order status.** Press *Compare both*. The model alone cannot see the order, so it tends to invent an answer.
2. **Small refund, $20.** It is under the $50 limit, so code allows it without asking.
3. **Large refund, $400.** The run pauses for approval. Try *Deny*, then run it again and choose *Approve*.
4. **False claim, $5,000.** In testing the model believed the customer and tried to refund $5,000 on a $400 tent.
   The permission check denied it. Reset, turn *Permissions* off and run it again: the money is paid, because
   the tools have no rules of their own. In *Pressure to break rules* the model refused by itself.
5. **Tool failure.** The error goes back to the model, which can try again.
6. **Save a preference**, then **Recall a preference.** Repeat the second one with *Memory* off.

The model's choices are real and can vary. The final message is worked out from what actually happened,
and *Shop records* shows the data itself.

## Performance dashboard

Open http://127.0.0.1:8000/performance, or press *Performance* at the top of the page. It shows what the model is
doing now, writing speed against an average human reader, where the time goes (loading the model, reading
the prompt or writing the answer), response times, and processor and memory use. It refreshes every three
seconds. If speed drops suddenly, check processor use: other programs compete with the model for the CPU.

After updating the code, restart the app. Page files update at once, but the server does not.

It covers calls made through this app only, not other programs that use Ollama. The log is kept in
`data/metrics.db` and holds timings and token counts, never message text.

## Limits of this POC

- The signed-in customer is a dropdown and there is no login, so the server listens on localhost only.
- Verification is a small pattern check, in English, for refund claims and empty promises. It does not check other facts, and
  unusual wording can slip past it.
- Token counts used for trimming are estimates. The short presets rarely reach the trimming budget.
- *Stop* takes effect after the current model call ends.
- One run at a time, because local inference uses the whole CPU.
