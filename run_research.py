"""Command-line runner for the research assistant.

Usage:
    python run_research.py
    python run_research.py --topic "..." --analysts 3
"""
import argparse
import os
import re
import sys
import traceback
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler

load_dotenv()

OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"
ERROR_LOG = OUTPUT_DIR / "errors.log"
REQUIRED_KEYS = ("GROQ_API_KEY", "TAVILY_API_KEY")
# Answers that probably mean "approve" but would otherwise be sent back as feedback.
NEAR_APPROVALS = {"approved", "aprove", "appove", "approve.", "approve!", "yes", "y", "ok", "okay"}


class RunAborted(Exception):
    """The run cannot continue. The message has already been printed."""


def parse_args():
    parser = argparse.ArgumentParser(description="Run the LangGraph research assistant.")
    parser.add_argument("--topic", help="Research topic (asked interactively if omitted).")
    parser.add_argument("--analysts", type=int, help="Number of analysts (asked if omitted).")
    parser.add_argument(
        "--max-concurrency",
        type=int,
        help="Limit how many graph steps run at once. Try 1 if you keep hitting rate limits.",
    )
    args = parser.parse_args()
    if args.analysts is not None and args.analysts < 1:
        parser.error("--analysts must be at least 1")
    if args.max_concurrency is not None and args.max_concurrency < 1:
        parser.error("--max-concurrency must be at least 1")
    return args


def check_environment():
    """Fail early on missing keys. Only variable names are printed, never values."""
    missing = [name for name in REQUIRED_KEYS if not os.getenv(name)]
    if missing:
        print(f"ERROR: missing environment variable(s): {', '.join(missing)}")
        print("Add them to a .env file in the repo root, or set them as Codespaces secrets.")
        sys.exit(1)

    tracing = os.getenv("LANGSMITH_TRACING", "").lower() == "true"
    if not tracing:
        print("Note: LANGSMITH_TRACING is not 'true', so this run will not appear in LangSmith.")
    elif not os.getenv("LANGSMITH_API_KEY"):
        print("Note: LANGSMITH_API_KEY is missing, so traces will fail to upload.")


def ask(prompt):
    return input(prompt).strip()


def ask_topic():
    while True:
        topic = ask("Research topic: ")
        if topic:
            return topic


def ask_analyst_count():
    while True:
        answer = ask("Number of analysts [3]: ") or "3"
        if answer.isdigit() and int(answer) >= 1:
            return int(answer)
        print("Please enter a whole number of 1 or more.")


def slugify(text):
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:60].rstrip("-") or "report"


def save_report(slug, report):
    """Write outputs/<slug>.md, adding -2, -3, ... rather than overwriting an earlier run."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = OUTPUT_DIR / f"{slug}.md"
    number = 2
    while path.exists():
        path = OUTPUT_DIR / f"{slug}-{number}.md"
        number += 1
    path.write_text(report + "\n", encoding="utf-8")
    return path


class NodeTracker(BaseCallbackHandler):
    """Remembers which graph node each error came from, including nodes inside a subgraph."""

    def __init__(self):
        self.paths = {}  # run id -> node path
        self.failures = []  # (error, node path)

    def on_chain_start(self, serialized, inputs, *, run_id, metadata=None, **kwargs):
        # Looks like "conduct_interview:<id>|search_web:<id>"; keep only the node names.
        namespace = (metadata or {}).get("langgraph_checkpoint_ns", "")
        names = [part.split(":")[0] for part in namespace.split("|")]
        self.paths[run_id] = [name for name in names if name and not name.isdigit()]

    def on_chain_error(self, error, *, run_id, **kwargs):
        if self.paths.get(run_id):
            self.failures.append((error, self.paths[run_id]))

    def failing_node(self, error):
        """The most deeply nested node that raised this exact error."""
        paths = [path for failed, path in self.failures if failed is error]
        return " > ".join(max(paths, key=len)) if paths else "unknown (not inside a graph node)"


def record_failure(error, node, run_name):
    """Print the full traceback and failing node, and append both to outputs/errors.log."""
    entry = (
        f"Time: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
        f"Run: {run_name}\n"
        f"Failing node: {node}\n"
        f"{''.join(traceback.format_exception(error))}"
    )
    # Never write an API key to the screen or the log, even if an error message echoes one.
    for name, value in os.environ.items():
        if name.endswith("API_KEY") and len(value) >= 8:
            entry = entry.replace(value, f"<{name}>")

    print(f"\n{entry}", end="")
    try:
        OUTPUT_DIR.mkdir(exist_ok=True)
        with ERROR_LOG.open("a", encoding="utf-8") as log:
            log.write(f"{'=' * 70}\n{entry}\n")
        print(f"Appended to {os.path.relpath(ERROR_LOG)}")
    except OSError as log_error:
        print(f"Could not write {ERROR_LOG}: {log_error}")


def explain_error(error):
    """Print a readable explanation. Return True if resuming might work."""
    import groq

    detail = f"{type(error).__name__}: {error}"
    frames = {frame.name for frame in traceback.extract_tb(error.__traceback__)}

    if isinstance(error, groq.RateLimitError):
        print("\nERROR: Groq rate limit reached, even after automatic retries.")
        print(detail)
        print("Per-minute limits clear if you wait a minute. A daily limit will not clear until it resets.")
        return True
    if isinstance(error, groq.AuthenticationError):
        print("\nERROR: Groq rejected the API key. Check GROQ_API_KEY.")
        return False
    if isinstance(error, groq.APIStatusError) and error.status_code == 413:
        print("\nERROR: one request was too large for your Groq tier. Retrying will not help.")
        print(detail)
        return False
    if isinstance(error, groq.APIConnectionError):
        print("\nERROR: could not reach Groq (network problem or timeout).")
        print(detail)
        return True
    if isinstance(error, groq.BadRequestError):
        print("\nERROR: Groq refused the request. This can happen when structured JSON output fails.")
        print(detail)
        return True
    if isinstance(error, groq.APIStatusError):
        print(f"\nERROR: Groq returned HTTP {error.status_code}.")
        print(detail)
        return error.status_code >= 500
    if "search_web" in frames and isinstance(error, (AttributeError, TypeError)):
        # TavilySearch returns a message or {"error": ...} instead of results; the
        # original search_web node does not handle that.
        print("\nERROR: Tavily returned no usable results (empty search, bad key or quota).")
        print("Open the Tavily step in the LangSmith trace to see the real reason.")
        print(detail)
        return True

    print("\nERROR: unexpected failure.")
    print(detail)
    return True


def run_until_pause(graph, graph_input, config):
    """Run until the graph pauses or finishes. After an error, offer to resume."""
    while True:
        tracker = NodeTracker()
        try:
            for namespace, update in graph.stream(
                graph_input,
                {**config, "callbacks": [tracker]},
                stream_mode="updates",
                subgraphs=True,
            ):
                for node in update:
                    if not node.startswith("__"):
                        where = "  (interview) " if namespace else ""
                        print(f"  {where}finished: {node}")
            return
        except Exception as error:
            record_failure(error, tracker.failing_node(error), config["run_name"])
            if not explain_error(error):
                raise RunAborted from error
            if ask("Press Enter to resume from the last checkpoint, or type q to quit: ").lower() == "q":
                raise RunAborted from error
            graph_input = None  # None means "continue from the checkpoint"


def print_analysts(analysts):
    print(f"\n{len(analysts)} analyst(s):")
    for number, analyst in enumerate(analysts, start=1):
        print("-" * 60)
        print(f"{number}. {analyst.name}")
        print(f"   Affiliation: {analyst.affiliation}")
        print(f"   Role:        {analyst.role}")
        print(f"   Description: {analyst.description}")
    print("-" * 60)


def ask_feedback():
    print('\nType "approve" to start the interviews, describe changes to regenerate, or "quit".')
    while True:
        answer = ask("> ")
        if answer.lower() == "approve":
            return "approve"
        if answer.lower() in {"quit", "q", "exit"}:
            print("Stopped before the interviews. No report written.")
            raise RunAborted
        if answer.lower() in NEAR_APPROVALS:
            print('To start the interviews, type exactly "approve".')
        elif answer:
            return answer


def research(args):
    topic = (args.topic or "").strip() or ask_topic()
    max_analysts = args.analysts or ask_analyst_count()

    # Imported here so that missing keys are reported before the Groq client is created.
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from research_assistant import builder

    # Analyst is our own class, so tell the checkpointer it is safe to deserialize.
    serde = JsonPlusSerializer(allowed_msgpack_modules=[("research_assistant", "Analyst")])
    graph = builder.compile(
        checkpointer=MemorySaver(serde=serde), interrupt_before=["human_feedback"]
    )

    slug = slugify(topic)
    session_id = uuid.uuid4().hex[:8]
    thread_id = f"{slug}-{session_id}"

    def config_for(phase):
        """Same thread for checkpointing; a readable LangSmith run name for each phase."""
        config = {
            "configurable": {"thread_id": thread_id},
            "run_name": f"research:{slug} [{phase}]",
            "tags": ["research-assistant", f"session:{session_id}"],
            "metadata": {"topic": topic, "max_analysts": max_analysts, "session_id": session_id},
        }
        if args.max_concurrency:
            config["max_concurrency"] = args.max_concurrency
        return config

    print(f"\nLangSmith: filter by tag session:{session_id}")
    print("Creating analysts...")
    config = config_for("create analysts")
    run_until_pause(graph, {"topic": topic, "max_analysts": max_analysts}, config)

    revision = 0
    while True:
        state = graph.get_state(config)
        if "human_feedback" not in state.next:
            break
        print_analysts(state.values["analysts"])
        feedback = ask_feedback()
        if feedback == "approve":
            config = config_for("interviews and report")
            print("\nRunning interviews and writing the report. This can take several minutes...")
        else:
            revision += 1
            config = config_for(f"feedback {revision}")
            print("\nRegenerating analysts...")
        # Write the answer into state as if the human_feedback node had produced it.
        graph.update_state(config, {"human_analyst_feedback": feedback}, as_node="human_feedback")
        run_until_pause(graph, None, config)

    report = graph.get_state(config).values.get("final_report")
    if not report:
        print("ERROR: the graph finished without producing a final report.")
        raise RunAborted
    path = save_report(slug, report)
    print(f"\nReport written to {os.path.relpath(path)}")
    print(f"LangSmith tag: session:{session_id}")


def main():
    args = parse_args()
    check_environment()
    try:
        research(args)
    except RunAborted:
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. No report written.")
        sys.exit(130)
    except Exception as error:
        # Failures outside the streaming loop, such as while recording your feedback.
        record_failure(error, "unknown (not inside a graph node)", "outside graph streaming")
        sys.exit(1)
    finally:
        flush_traces()


def flush_traces():
    """Give LangSmith a chance to upload traces before the process exits."""
    if "research_assistant" in sys.modules:
        from langchain_core.tracers.langchain import wait_for_all_tracers

        wait_for_all_tracers()


if __name__ == "__main__":
    main()
