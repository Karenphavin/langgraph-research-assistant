# How the research assistant works

This page is for someone new to LangGraph.

## The idea in one paragraph

You give a topic. The program invents a small team of "analysts", each interested in a different angle, and pauses so you can approve or change the team. Each analyst then interviews an "expert" (the same language model, answering only from web and Wikipedia search results). All interviews run at the same time. Each one produces a short section, and the sections are combined into one report with an introduction, a conclusion and a list of sources.

## Four words you need

| Word | Meaning |
|---|---|
| **State** | A shared dictionary that holds everything the program knows so far. |
| **Node** | A Python function that reads the state and returns the keys it wants to change. |
| **Edge** | An arrow saying which node runs next. A *conditional* edge decides at run time. |
| **Subgraph** | A whole graph used as a single node inside a bigger graph. |

## Main graph

Solid arrows always happen. Dotted arrows are conditional.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	create_analysts(create_analysts)
	human_feedback(human_feedback<hr/><small><em>__interrupt = before</em></small>)
	conduct_interview(conduct_interview)
	write_report(write_report)
	write_introduction(write_introduction)
	write_conclusion(write_conclusion)
	finalize_report(finalize_report)
	__end__([<p>__end__</p>]):::last
	__start__ --> create_analysts;
	conduct_interview --> write_conclusion;
	conduct_interview --> write_introduction;
	conduct_interview --> write_report;
	create_analysts --> human_feedback;
	human_feedback -.-> conduct_interview;
	human_feedback -.-> create_analysts;
	write_conclusion --> finalize_report;
	write_introduction --> finalize_report;
	write_report --> finalize_report;
	finalize_report --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

1. `create_analysts` asks the model for analyst personas.
2. The graph **pauses** before `human_feedback`.
3. If you type anything other than `approve`, it goes back to `create_analysts`.
4. If you type `approve`, one `conduct_interview` starts per analyst.
5. When all interviews are done, `write_report`, `write_introduction` and `write_conclusion` run in parallel.
6. `finalize_report` waits for all three and glues the pieces together.

## Interview subgraph

This is what happens inside each `conduct_interview`.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	ask_question(ask_question)
	search_web(search_web)
	search_wikipedia(search_wikipedia)
	answer_question(answer_question)
	save_interview(save_interview)
	write_section(write_section)
	__end__([<p>__end__</p>]):::last
	__start__ --> ask_question;
	answer_question -.-> ask_question;
	answer_question -.-> save_interview;
	ask_question --> search_web;
	ask_question --> search_wikipedia;
	save_interview --> write_section;
	search_web --> answer_question;
	search_wikipedia --> answer_question;
	write_section --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

1. `ask_question`: the analyst asks a question.
2. `search_web` (Tavily, up to 3 results) and `search_wikipedia` (up to 2 pages) run **in parallel**. Each one first asks the model to write its own search query.
3. `answer_question`: the expert answers using only what the searches returned.
4. A conditional edge (`route_messages`) loops back for another question, or finishes. It finishes after 2 expert answers (the default of `max_num_turns`), or earlier if the latest question contained the exact text "Thank you so much for your help".
5. `save_interview` turns the conversation into text, and `write_section` writes the section.

`write_section` writes from the retrieved documents (`context`). It reads the transcript but does not send it to the model. This matches the original.

## State keys and who writes them

### Main graph (`ResearchGraphState`)

| Key | What it holds | Written by |
|---|---|---|
| `topic` | The research topic | The runner, as initial input |
| `max_analysts` | How many analysts you asked for | The runner, as initial input |
| `human_analyst_feedback` | `approve` or your change request | The runner, through `update_state(..., as_node="human_feedback")` |
| `analysts` | The analyst personas | `create_analysts` (replaces the old list) |
| `sections` | One section per analyst | `write_section`, arriving through `conduct_interview` (appended) |
| `content` | Report body | `write_report` |
| `introduction` | Title and introduction | `write_introduction` |
| `conclusion` | Conclusion | `write_conclusion` |
| `final_report` | The finished Markdown | `finalize_report` |

### Interview subgraph (`InterviewState`)

Each interview has its own private copy of these.

| Key | What it holds | Written by |
|---|---|---|
| `analyst` | The persona doing this interview | `Send()` (initial input) |
| `messages` | The conversation | `Send()` (opening line), `ask_question`, `answer_question` (appended) |
| `context` | Retrieved documents | `search_web`, `search_wikipedia` (appended) |
| `max_num_turns` | Maximum expert answers | Nothing sets it, so the default of 2 applies |
| `interview` | Transcript as text | `save_interview` |
| `sections` | This analyst's section | `write_section` |

`GenerateAnalystsState` is a third, smaller schema. It only describes what `create_analysts` and `human_feedback` expect to see.

### Why "appended" matters

Normally, returning a key **replaces** its value. Keys declared as `Annotated[list, operator.add]` **add to the list** instead. This is called a *reducer*. Without it, two nodes running in parallel could not both write `context`, and three interviews could not all write `sections`.

## How `Send()` runs interviews in parallel

The function `initiate_all_interviews` is the conditional edge after `human_feedback`. When you approve, it returns a list like this:

```python
[Send("conduct_interview", {"analyst": analyst, "messages": [...]}) for analyst in state["analysts"]]
```

Each `Send` means "run the node `conduct_interview` once, with this input". Three analysts give three independent runs of the subgraph, side by side. The number is decided at run time, which a normal fixed edge cannot do.

This pattern is called **map-reduce**:

- **Map:** one interview per analyst.
- **Reduce:** their `sections` are appended into one list, which the report-writing nodes read.

The only key an interview hands back to the main graph is `sections`, because it is the only key the two state schemas share.

## How the interrupt works

```python
graph = builder.compile(checkpointer=MemorySaver(), interrupt_before=["human_feedback"])
```

- The **checkpointer** saves the state after each step, filed under a `thread_id`.
- `interrupt_before` makes the graph **stop and return** just before `human_feedback`. Nothing sits waiting; the saved state is enough to continue later.
- The runner shows you the analysts and reads your answer.
- `graph.update_state(config, {"human_analyst_feedback": ...}, as_node="human_feedback")` records your answer *as if the `human_feedback` node had returned it*. The node itself is empty.
- `graph.stream(None, config)` continues. `None` means "no new input, carry on from the checkpoint".
- The conditional edge then reads your answer and either regenerates the analysts (and pauses again) or starts the interviews.

`MemorySaver` keeps checkpoints in memory only. If the program exits, the progress is gone. The runner also uses the checkpoints to offer **resume** after an error such as a rate limit.

## How many calls one run makes

Counted from the code, for 3 analysts who each use both turns, with no retries:

| Step | Model calls |
|---|---|
| Create analysts | 1 per attempt |
| Each interview: 2 turns × (question + 2 search queries + answer) + 1 section | 9 (27 for three) |
| Report body, introduction, conclusion | 3 |
| **Total** | **31** |

It also makes 6 Tavily searches and 6 Wikipedia searches. This is why free-tier rate limits matter.

## Differences from the original

The source is `module-4/studio/research_assistant.py` from LangChain Academy. State schemas, prompts and edges are unchanged. The only changes to what a node does are shorter Wikipedia pages in `search_wikipedia` and a fallback query in both search nodes.

### Changes in `research_assistant.py` (each marked `CHANGED FROM ORIGINAL:`)

| Change | Reason |
|---|---|
| `ChatGroq(model="openai/gpt-oss-120b", temperature=0, max_retries=6)` replaces `ChatOpenAI(model="gpt-4o")` | Run on Groq; retry on rate limits |
| All three `with_structured_output` calls use `method="json_schema"` | The default tool-calling method fails on this model |
| `load_dotenv()` at the top | Read keys from `.env` |
| `wikipedia.set_user_agent(...)` | Avoid being blocked by Wikipedia |
| `WikipediaLoader(..., doc_content_chars_max=2000)` instead of the default 4,000 | A test run failed with HTTP 413: one `answer_question` request exceeded the 8,000 tokens-per-minute limit. The trade-off is less Wikipedia text to answer from |
| `query_or_fallback(...)` used by `search_web` and `search_wikipedia` | The model sometimes returns no search query (`SearchQuery.search_query` stays `None`), which crashed `search_wikipedia` with `TypeError`. It now searches with the analyst's last question instead |
| `Send` imported from `langgraph.types` | The old path is deprecated; the course notebook already uses the new one |

Plain-English comments and a file header were also added.

### Added around the graph

`run_research.py` is new. It recompiles the same `builder` with a `MemorySaver` (told that `Analyst` is safe to deserialize), handles the approval loop, names LangSmith runs, explains errors, offers resume, has an optional `--max-concurrency` limit, and saves the report without overwriting earlier ones.

### Where the course's two sources disagree

This project follows the studio script.

| Topic | Studio script (followed) | Notebook |
|---|---|---|
| How you approve | Feedback is the text `approve` | Feedback is `None` |
| Interview graph on its own | Not exposed | Also compiled separately for a demonstration |

## Behaviour inherited from the original

These come from reading the code and were deliberately left unchanged.

- **Empty or failed Tavily search stops the run.** `TavilySearch` then returns a message or an error dictionary instead of results, and `search_web` expects results.
- **Heading removal is fragile.** `content.strip("## Insights")` removes any of those *characters* from both ends of the body, not just the heading, so the last letters of the body can be lost.
- **Sources splitting is fragile.** It expects exactly one `## Sources` heading on its own line.
- **Only your latest feedback is used.** `create_analysts` does not see earlier feedback or the previous team.
- **The analyst count is only a request** to the model; the code does not enforce it.
- **Citations are not checked.** Each section numbers its own sources, and the model is trusted to renumber them when merging.
