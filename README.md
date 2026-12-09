# langgraph-research-assistant

A reproduction of the "Research Assistant" from Module 4 of LangChain Academy's *Introduction to LangGraph*, running on Groq with LangSmith tracing.

Give it a topic. It proposes a team of AI analysts, waits for your approval, has each analyst interview an AI "expert" that answers from web and Wikipedia results, and writes a Markdown report with sources.

## Architecture

```text
create_analysts → [pause: you approve or give feedback] ─ feedback ─→ create_analysts
                          │ approve
                          ▼
        Send(): one interview subgraph per analyst, in parallel
        ask_question → (search_web ∥ search_wikipedia) → answer_question → repeat or finish
        → save_interview → write_section
                          ▼
        write_report ∥ write_introduction ∥ write_conclusion → finalize_report
```

- **Human in the loop:** the graph pauses before `human_feedback`.
- **Map-reduce:** `Send()` starts one interview per analyst and their sections are appended into one list.
- **Parallel retrieval:** Tavily and Wikipedia are searched at the same time.

Full explanation with diagrams: [docs/architecture.md](docs/architecture.md).

## Setup in GitHub Codespaces

1. Open the repository in a Codespace. The dev container provides Python 3.12.
2. Install the dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Create a `.env` file in the repository root with the variables below (or add them as Codespaces secrets). `.env` is ignored by git; never commit it.
4. Check the connections (this makes real API calls):

   ```bash
   python smoke_test.py
   ```

## Environment variables

| Name | Needed |
|---|---|
| `GROQ_API_KEY` | Required |
| `TAVILY_API_KEY` | Required |
| `LANGSMITH_TRACING` | For tracing (set to `true`) |
| `LANGSMITH_API_KEY` | For tracing |
| `LANGSMITH_PROJECT` | Optional project name |
| `LANGSMITH_ENDPOINT` | Optional, for a non-default region |

## Running

```bash
source .venv/bin/activate
python run_research.py
```

Or pass the inputs directly:

```bash
python run_research.py --topic "The benefits of adopting LangGraph as an agent framework" --analysts 2
```

| Option | Meaning |
|---|---|
| `--topic` | Research topic |
| `--analysts` | Number of analysts |
| `--max-concurrency` | Run fewer steps at once; try `1` against rate limits |

If a run fails, the full traceback and the failing node are printed and appended to `outputs/errors.log` (ignored by git).

At the pause, type `approve`, describe the changes you want, or type `quit`.

The report is saved to `outputs/<topic-slug>.md`. A later run on the same topic gets `-2`, `-3` and so on. Each run prints a `session:` tag to filter by in LangSmith; trace names look like `research:<topic-slug> [interviews and report]`.

## Using LangGraph Studio (browser interface)

Studio shows the graph, each node as it runs, and the state at every step.

1. Start the local server:

   ```bash
   source .venv/bin/activate
   langgraph dev --no-browser --host 0.0.0.0
   ```

2. In the Codespaces **Ports** tab, find port 2024 and copy its forwarded address. If Studio cannot connect, set the port's visibility to **Public** while you use it, and set it back to Private afterwards. While public, anyone with the link can reach your running agent, which uses your API keys.
3. Open `https://smith.langchain.com/studio/?baseUrl=<forwarded address>` and choose `research_assistant`.
4. Enter an input such as `{"topic": "...", "max_analysts": 2}`. The graph pauses before `human_feedback`.
5. To approve, set `human_analyst_feedback` to `approve` in the state and continue. Any other text regenerates the analysts.

Studio uses its own checkpointer, so it does not use `run_research.py`: failures are not written to `outputs/errors.log` and reports are not saved to `outputs/`. Copy `final_report` from the state instead.

## Differences from the original

- Groq `openai/gpt-oss-120b` with `max_retries=6` instead of OpenAI `gpt-4o`.
- Structured output uses `method="json_schema"`.
- `load_dotenv()` and a Wikipedia User-Agent are set.
- `Send` is imported from `langgraph.types`.
- If the model returns no search query, both search nodes fall back to the analyst's last question (`query_or_fallback`). The original crashed on this.
- Wikipedia pages are cut to 2,000 characters instead of 4,000, to make requests smaller.
- A command-line runner replaces the notebook and LangGraph Studio.

State schemas, prompts and edges are otherwise unchanged. Details: [docs/architecture.md](docs/architecture.md#differences-from-the-original).

## Known limitations

From reading the code. Observed behaviour from test runs is in the [results tables of the testing guide](docs/testing-guide.md#results).

- An empty or failed Tavily search stops the run.
- Rate limits can interrupt a run; the free tier may be too small for many analysts.
- Citations are produced by the model and are not verified.
- Removing the `## Insights` heading can also trim characters from the end of the report body.
- Only the latest feedback is used when regenerating analysts.
- The model is not told today's date and searches are not date-filtered.
- Progress is kept in memory only and is lost when the program exits.
- Retrieved web text goes straight into prompts, with no defence against prompt injection.
- `langchain-community` (used for `WikipediaLoader`) is announced as being sunset.
- Dependency versions in `requirements.txt` are not pinned.

## Documents

- [Architecture](docs/architecture.md)
- [Testing guide](docs/testing-guide.md)

## Credits and license

This project is based on Module 4 of LangChain Academy's *Introduction to LangGraph* course. The code is adapted from [langchain-ai/langchain-academy](https://github.com/langchain-ai/langchain-academy); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). This repository is under the [MIT License](LICENSE).
