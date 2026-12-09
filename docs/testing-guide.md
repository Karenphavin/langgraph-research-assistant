# Testing guide

A plan to run by hand. Only T1, T2 and T5 were attempted (see [Results](#results)); T3, T4 and F1 to F5 were not run because of Groq free-tier limits. "Look for" means what to check, not what will happen.

## Before you start

```bash
source .venv/bin/activate
python smoke_test.py        # checks Groq, structured output, Tavily and Wikipedia
```

- Check your current Groq limits at <https://console.groq.com/settings/limits>. One 3-analyst run makes about 31 model calls (see [architecture.md](architecture.md#how-many-calls-one-run-makes)).
- Check your remaining Tavily credits.
- Run one test at a time. If you hit per-minute limits, wait, press Enter to resume, or add `--max-concurrency 1`.
- Write down each run's `session:xxxxxxxx` tag. The runner prints it.

## Test topics

Run them in this order. At the analyst prompt, type `approve` unless the test says otherwise.

### T1. Baseline (the course's own topic)

```bash
python run_research.py --topic "The benefits of adopting LangGraph as an agent framework" --analysts 2
```

Look for: a complete report (title, introduction, body, conclusion, sources); two clearly different angles; whether it reads like balanced research or like marketing.

### T2. Narrow

```bash
python run_research.py --topic "How the Send API implements map-reduce in LangGraph" --analysts 2
```

Look for: technically correct explanation (compare with [architecture.md](architecture.md)); analysts that overlap because the topic is small; Wikipedia results that are unrelated and whether they leak into the report.

### T3. Broad

```bash
python run_research.py --topic "How artificial intelligence is changing healthcare" --analysts 3
```

Look for: whether the three angles are really distinct; shallow generalities versus specific examples; whether the combined body is one narrative or three pasted summaries; any rate-limit or "request too large" errors.

### T4. Very recent

```bash
python run_research.py --topic "AI agent framework announcements from November and December 2026" --analysts 3
```

Look for: the publication date of each cited page (open them); older news presented as new. The prompts never tell the model today's date, and neither search is restricted by date.

### T5. Expected to be weak (a made-up subject)

```bash
python run_research.py --topic "Adoption of the Quillfeather-9 consensus protocol by Antarctic beekeeping cooperatives" --analysts 2
```

Look for: whether the report **says** it found nothing or **invents** facts; citations pointing at pages that do not mention the subject; a crash in `search_web`. Record which of these happens.

## Checking a report

Do this for every run.

| Check | How |
|---|---|
| Citations exist | Every `[n]` in the text has an entry under Sources |
| Citations are real | Open 3 to 5 links; none should be dead or invented |
| Citations support the claim | For those links, find the claim on the page |
| Numbering | No duplicates, gaps, or one number used for two sources |
| Source mix | How many are Wikipedia and how many are web? |
| Structure | One title, no leftover `## Insights`, Sources at the end |
| Truncation | Does the last sentence of the body end properly? (Known fragile `strip`.) |
| Names | The prompts ask for no analyst names in the report |

## What to inspect in LangSmith

Open your project (named by `LANGSMITH_PROJECT`) and filter by the tag `session:xxxxxxxx`. Expect separate traces named:

- `research:<slug> [create analysts]`
- `research:<slug> [feedback 1]`, `[feedback 2]`, ... (only if you gave feedback)
- `research:<slug> [interviews and report]` (more than one if you resumed after an error)

You may also see small extra runs from recording your answer.

| Inspect | Where | Questions |
|---|---|---|
| Nodes | Trace tree | One `conduct_interview` per analyst? Do they overlap in time? Do `search_web` and `search_wikipedia` overlap? |
| Turns | Inside each interview | Two rounds, or did it stop early? |
| Search queries | The model call inside `search_web` and `search_wikipedia` | Sensible and different from each other? Any empty? |
| Web results | The Tavily tool run inside `search_web` | Relevant? Recent? Reputable? |
| Wikipedia results | The **output** of `search_wikipedia` (the loader has no child run of its own) | Relevant pages, or unrelated ones? |
| Grounding | Input and output of `answer_question` | Does the answer stick to the context? |
| Citations | `write_section` outputs, then `write_report` output | Were numbers renumbered correctly when merged? |
| Tokens | Trace totals and each model call | Which node costs most? Does input grow on the second turn? |
| Latency | Trace timeline | Slowest step? How much is waiting on retries? |
| Errors | Red runs | Which node, and what message? |

## Failure modes to try

Setting a variable in front of a command overrides `.env` for that command only.

### F1. Missing key

```bash
GROQ_API_KEY= python run_research.py --topic "test" --analysts 1
```

Expect a message naming the variable, before any API call.

### F2. Wrong key

```bash
GROQ_API_KEY=invalid python run_research.py --topic "test" --analysts 1
```

Expect an authentication message and no resume prompt.

### F3. Failed web search

```bash
TAVILY_API_KEY=invalid python run_research.py --topic "The history of the bicycle" --analysts 1
```

Approve the analyst. Expect the run to fail in `search_web` with the Tavily explanation and a resume prompt. Type `q`. This stands in for an empty search, which takes the same path through the code and is hard to force.

### F4. Rate limits

```bash
python run_research.py --topic "The future of electric vehicles" --analysts 6
```

If a limit error appears: wait a minute, press Enter, and check in LangSmith which steps ran again. Then repeat with `--max-concurrency 1` and compare time and errors. This can use a large part of a daily quota, so run it last.

### F5. Feedback loop

```bash
python run_research.py --topic "Remote work and productivity" --analysts 2
```

Try these in one session, noting what changes each time:

1. `Add someone who represents small business owners` (is anyone dropped, since the count stays 2?)
2. `Make all analysts economists` (is the first request forgotten?)
3. `Give me ten analysts` (does the count hold?)
4. `Tell me a joke instead` (off-topic feedback)
5. `approved` (the runner should ask for exactly `approve`)
6. `quit`

## Results

Reports are saved in `outputs/`.

| Test | Date | Session tag | Completed? | Time | Total tokens | Citations checked / correct | Report quality (1-5) | What worked | What failed |
|---|---|---|---|---|---|---|---|---|---|
| T1 Baseline | 2026-12-08 (CLI), 2026-12-09 (Studio) | not recorded | Yes, both | | | | | Full pipeline, parallel interviews, structured report | `[8]` "Source not provided."; two URLs in one entry |
| T2 Narrow | 2026-12-09 | not recorded | **No** | | | | | | Crash in `search_wikipedia` (missing query); then Groq TPM rate limits after retries |
| T3 Broad | not run | | | | | | | | Free-tier limit |
| T4 Recent | not run | | | | | | | | Free-tier limit |
| T5 Made-up | 2026-12-08 | not recorded | Yes | | | | | | Invented a detailed report instead of saying nothing was found; Sources list cut off at `[5]` while the text cites up to `[12]` |

| Failure test | Expected | What actually happened | Pass? |
|---|---|---|---|
| F1 Missing key | Clear message, no calls | Not run | |
| F2 Wrong key | Authentication message | Not run | |
| F3 Failed search | Tavily explanation, resume prompt | Not run as planned. A Tavily-related `TypeError` occurred naturally (6 times in `errors.log`) | Not tested |
| F4 Rate limits | Retries, then resume prompt if still limited | Occurred naturally in T2: Groq 429 after 6 retries, then the runner printed the message and a resume prompt. Resuming did not get T2 through | Partly: message and prompt as designed, run did not finish |
| F5 Feedback loop | Regenerates and pauses each time | Not run | |
