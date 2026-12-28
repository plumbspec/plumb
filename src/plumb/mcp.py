"""``plumb mcp`` — the tool's verbs, served to an agent over the Model Context Protocol (`dev00-1-6`).

**An open standard, and no client named.** Whatever agent a developer runs, on a model they run
themselves or one they reach, speaks the protocol; nothing here knows or prefers which (`ur1`).
Both eras of it are served from one process, as the protocol's own compatibility rules describe:
the current revision is stateless, every request carrying its version in ``_meta``, and the
earlier revisions open with an ``initialize`` handshake that clients in use still send.

**The tools are the verbs** (`ur2`, `sr3`). ``board`` *is* the run: it is ``plumb board``, called
in this process, and hands back exactly what the command prints. ``story`` re-derives one story from
the manifest that board left, through the same command with ``--manifest``, so asking about a story
costs no second run of the suite (`nfr1`) and is told nothing the board would not say.

**The folder the client has open is served** (`ur5`, `sr6`, `sr7`). A client that declares roots
is asked for them — in the handshake era by a ``roots/list`` this server sends when a call needs
them, held until the client says they changed; in the current revision inside the call itself, as
its multi-round-trip requests are — and each call runs in the folder chosen, so the tool reads what
it would had it been started there. A client that names none is served the folder the server
started in.

**stdout is the protocol's alone.** The suite Plumb runs is somebody else's code and prints what it
likes, and so do runners. Where stdout is a real descriptor, the protocol takes a private copy of it
and descriptor 1 is pointed at stderr, so everything anything else writes, in this process or a
child, lands where a client logs it (`sr1`).

Written on the standard library, so it runs on the tool's floor and from inside the artifact
(`sr2`). The protocol layer is :mod:`plumb.mcpwire`, the same text goldspec serves its gates with; the two
products share no code, so each carries its own copy. What is here is plumb's alone: what its tools say, and
what each does.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from plumb import __version__
from plumb.mcpwire import Tool, stdio

INSTRUCTIONS = (
    "Plumb says whether each story a project's tests cite is proven. Call `board` where you would "
    "run the tests: it runs the project's suite under observation and returns, per story, "
    "PROVEN or UNPROVEN with what to do next. Then call `story` with one id for that story's "
    "evidence, test by test; it reads the last board and runs nothing. Where goldspec's `gates` tool "
    "is connected too, check the spec with it before writing the tests that cite it.")


# ----------------------------------------------------------------------------------------------
# plumb's own tools


def _project_root(project: str) -> Path:
    """The folder a project's boards are kept under, outside it (`dev00-1-1`)."""
    from plumb.config import Config

    return Config.find(project).root


def _cannot(code: int, said: str) -> str:
    tail = "\n".join(said.strip().splitlines()[-30:])
    return f"Plumb could not board this project (exit {code}):\n{tail}"


def _board(arguments: dict) -> tuple[str, bool]:
    from plumb import boardtext, runs
    from plumb.boarding import Ask, CannotBoard, EXIT_CANNOT_BOARD, board
    from plumb.config import InvalidConfig

    project = arguments.get("project", ".")
    try:
        root = _project_root(project)
    except InvalidConfig as bad:
        return f"Plumb could not read the project at {project}: {bad}", True
    # This board's own file, published whole when it finishes (`dev00-1-6-sr8`): a second board never
    # begins over this one's, and `story` reads the last to finish.
    began, kept = runs.kept_name(root), runs.kept_new(root)
    said = io.StringIO()
    try:
        boarded = board(Ask(project=project, scope=arguments.get("scope") or None, emit_manifest=str(kept)),
                        say=lambda line: said.write(line + "\n"), chatter=said)
    except CannotBoard as bad:
        said.write(f"{bad}\n")
        runs.unkeep_if_unchanged(root, began)
        return _cannot(EXIT_CANNOT_BOARD, said.getvalue()), True
    if not kept.is_file():
        runs.unkeep_if_unchanged(root, began)
        return _cannot(boarded.exit_code, said.getvalue()), True
    runs.keep(root, kept)
    return boardtext.text(boarded.board).rstrip("\n"), False


def _story(arguments: dict) -> tuple[str, bool]:
    from plumb import runs
    from plumb.boarding import Ask, CannotBoard, EXIT_CANNOT_BOARD, board
    from plumb.config import InvalidConfig

    project, wanted = arguments.get("project", "."), arguments["id"]
    try:
        kept = runs.kept(_project_root(project))
    except InvalidConfig as bad:
        return f"Plumb could not read the project at {project}: {bad}", True
    if kept is None:
        return (f"no board has been run for {project} yet — call `board` first; `story` reads the "
                "last board and runs nothing"), True
    said = io.StringIO()
    try:
        boarded = board(Ask(project=project, manifests=(str(kept),)), say=lambda line: said.write(line + "\n"))
    except CannotBoard as bad:
        said.write(f"{bad}\n")
        return _cannot(EXIT_CANNOT_BOARD, said.getvalue()), True
    stories = boarded.board.as_dict()["stories"]
    story = stories.get(wanted)
    if story is None:
        return (f"{wanted} is not on the last board. It carries: "
                f"{', '.join(sorted(stories)) or 'no stories'}"), True
    return _render_story(wanted, story), False


def _render_story(wanted: str, story: dict) -> str:
    """One story from the board's JSON, in the board's own words, a line per fact."""
    achieved = ", ".join(story.get("achieved") or []) or "none"
    lines = [f"{wanted} — {story.get('label') or story.get('status')} (reached: {achieved})"]
    for condition in story.get("conditions") or []:
        lines.append(f"  [{condition['code']}] {condition.get('what', '')}")
        if condition.get("next_step"):
            lines.append(f"      next · {condition['next_step']}")
    evidence = story.get("evidence") or []
    lines.append(f"evidence — {len(evidence)} citing test(s):")
    for cited in evidence:
        through = ", ".join(cited.get("entered_through") or []) or "-"
        lines.append(f"  {cited.get('result')} · {cited.get('depth')} · {cited.get('grounding')} · "
                     f"through {through} · {cited.get('test')}"
                     + (f" · case {cited['case']}" if cited.get("case") else ""))
    if story.get("mutation"):
        lines.append(f"mutation — {json.dumps(story['mutation'], ensure_ascii=False)}")
    return "\n".join(lines)


PROJECT = {"type": "string", "description": "omit to board the folder the client has open; give "
                                            "a directory only for a different project"}

TOOLS = [
    Tool("board", "Run the suite and board it",
         "Run the project's test suite under observation and report, for each story its tests "
         "cite, whether it is PROVEN, with what to do next. This IS the test run: call it where "
         "you would run the tests, not as well as. It takes as long as the suite. Writes: the "
         "run's scratch under the user's cache directory, never inside the project; and the "
         "series file, only if the project's plumb.toml names one. Sends nothing anywhere.",
         {"project": PROJECT,
          "scope": {"type": "string",
                    "description": "show only stories whose id begins with this, for a project "
                                   "carrying more than one spec"}},
         [], _board),
    Tool("story", "One story's evidence",
         "One story from the last board: its status, every condition with its next step, and "
         "each citing test with its result, depth and what it reached. Reads the last `board` "
         "and runs nothing. Writes nothing.",
         {"id": {"type": "string", "description": "the story id, as the board prints it"},
          "project": PROJECT},
         ["id"], _story),
]


def main(args=None) -> int:
    return stdio(TOOLS, name="plumb", version=__version__, instructions=INSTRUCTIONS,
                 marker="plumb.toml")
