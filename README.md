# ContextIQ

See exactly how full your Claude Code context window is, live, with numbers read from Claude Code itself.

```
🟢 32% context | 64,089 of 200,000 | score 100
```

**Free. Open source. No API (Application Programming Interface) key. No extra model calls.**

## Why this exists

A language model cannot see its own token usage, so asking it to report counts gives you guesses. Adding up the session log does not work either: Claude Code writes one row per content block, and each row repeats the usage of the whole response.

| Method, graded against known usage | Error in total tokens |
|---|---|
| Add up every row of the session log | +184% |
| **ContextIQ** | **0%** |

That is one scripted session of 12 responses with parallel tool calls and one compaction, run through the real Claude Code binary (2.1.353) against a local stub model. The size of the row summing error depends on how many tool calls run in parallel. Reproduce it with `python benchmark.py`.

## Option A: Claude Code (no API key)

```bash
git clone https://github.com/sakethjaxx/context-iq.git
cd context-iq
python setup.py
```

`setup.py` installs dependencies, registers the MCP (Model Context Protocol) server, and prints a block to paste into `~/.claude/settings.json`. Restart Claude Code and the status line appears.

Then ask "check my context health" at any time, or run `python watch.py` in a second terminal for a live dashboard.

**Upgrading?** Delete the old "Auto Token Tracking" block from `~/.claude/CLAUDE.md`. The `track_turn` tool no longer exists.

### How it works

| Piece | Source of truth |
|---|---|
| Tokens in context | Last main response in the session transcript, or the status line input |
| Window size | Status line input from Claude Code. Labeled `assumed` if the status line is off |
| Which session | The transcript that contains this exact tool call, so parallel sessions never mix |
| Compaction | The `compact_boundary` row Claude Code writes |

### MCP tools

| Tool | Returns |
|---|---|
| `get_context_pressure_score` | Percent used, tokens remaining, status, recommendation |
| `get_session_stats` | The same plus token totals by type, each response counted once |

## Option B — Standalone Chat (Groq, free tier)

### 1. Clone & install

```bash
git clone https://github.com/sakethjaxx/context-iq.git
cd context-iq
pip install -r requirements.txt
```

### 2. Get a free Groq API key

1. Sign up at [console.groq.com](https://console.groq.com) — no credit card
2. **API Keys** → **Create API Key** → copy it

### 3. Configure

```bash
cp .env.example .env
```

Open `.env`:
```env
PROVIDER=groq
GROQ_API_KEY=gsk_your_key_here
GROQ_MODEL=llama-3.3-70b-versatile
```

### 4. Run

```bash
python main.py
```

---

### Commands

| Command | What it does |
|---------|-------------|
| `/stats` | Token counts + context meter |
| `/reset` | Clear history, reset count |
| `/model` | Show active model |
| `/help` | Show all commands |
| `/quit` | Exit |

---

## What the score means

The score is a heuristic for how much room is left. It is **not** a validated measure of answer quality.

| Score | Status | What to do |
|-------|--------|------------|
| 70 to 100 | 🟢 FRESH | Keep going |
| 40 to 69 | 🟡 WARM | Finish the current task first |
| 15 to 39 | 🟠 STRAINED | Consider `/compact` or `/clear` |
| 0 to 14 | 🔴 CRITICAL | Compact or clear now |

## Limits

* Works with Claude Code sessions. Claude Desktop chats write no transcript, so there is nothing to read.
* The transcript format is not a documented interface and may change. The end to end tests run against the installed binary to catch that.
* Right after a compaction the count is a lower bound until the next response, and is flagged `live_is_estimate`.
* Subagents have their own context windows and are not included.

---

## Supported models

### Groq (free)

| Model | Context | Best for |
|-------|---------|----------|
| `llama-3.3-70b-versatile` | 128k | Best quality (default) |
| `llama-3.1-8b-instant` | 131k | Fastest |
| `mixtral-8x7b-32768` | 32k | Balanced |

### Claude (BYOK — standalone chat only)

```env
PROVIDER=claude
ANTHROPIC_API_KEY=sk-ant-your_key_here
ANTHROPIC_MODEL=claude-sonnet-4-6
```

New? [console.anthropic.com](https://console.anthropic.com) — free $5 credits on signup.

---

## Add a new provider

Subclass `BaseProvider` in [providers.py](providers.py):

```python
class OpenAIProvider(BaseProvider):
    def __init__(self, api_key=None, model=None):
        from openai import OpenAI
        self._model = model or os.getenv("OPENAI_MODEL", "gpt-4o")
        self._client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))

    @property
    def model_id(self) -> str:
        return self._model

    def send(self, messages, system) -> ProviderResponse:
        full_messages = [{"role": "system", "content": system}] + messages
        res = self._client.chat.completions.create(
            model=self._model, messages=full_messages, max_tokens=8096
        )
        return ProviderResponse(
            text=res.choices[0].message.content,
            input_tokens=res.usage.prompt_tokens,
            output_tokens=res.usage.completion_tokens,
        )
```

Add it to `get_provider()` and send a PR.

---

## Tests

```bash
pip install pytest
python -m pytest
```

The end to end tests run the real `claude` binary against a local stub, cost nothing, and are skipped if it is not installed.

## License

MIT
