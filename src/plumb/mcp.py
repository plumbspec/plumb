"""``plumb mcp`` — the tool's verbs, served to an agent over the Model Context Protocol (`dev00-1-6`).

**An open standard, and no client named.** Whatever agent a developer runs, on a model they run
themselves or one they reach, speaks the protocol; nothing here knows or prefers which (`ur1`).
Both eras of it are served from one process, as the protocol's own compatibility rules describe:
the current revision is stateless, every request carrying its version in ``_meta``, and the
earlier revisions open with an ``initialize`` handshake that clients in use still send.

**The tools are the verbs** (`ur2`, `sr3`, `dev00-1-7`). ``board`` *is* the run, asked of
:mod:`plumb.api` as ``plumb board`` asks it, and hands back the board the command prints. ``story``
is ``plumb story``: one story of the board that run kept, so asking about it costs no second run of
the suite (`nfr1`) and is told nothing the board would not say.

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


def _board(arguments: dict) -> tuple[str, bool]:
    """Derive a board from the project (`dev00-1-7`)."""
    from plumb.api import PlumbError, run_board

    try:
        return run_board(project=arguments.get("project", "."), scope=arguments.get("scope")), False
    except PlumbError as bad:
        return f"Plumb could not board this project: {bad}", True


def _story(arguments: dict) -> tuple[str, bool]:
    """One story of the last board, as `plumb story` prints it (`dev00-1-7`)."""
    from plumb.api import PlumbError, get_story

    try:
        return get_story(project=arguments.get("project", "."), story_id=arguments["id"]), False
    except PlumbError as bad:
        return str(bad), True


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
