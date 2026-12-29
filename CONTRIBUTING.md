# Contributing to Plumb

Thanks for helping keep requirements true to the code.

## Running the suite

    pip install -e ".[dev]"
    pytest

That is the whole suite, spread over every core (`-n auto --dist loadgroup`, set in `pyproject.toml`): about three
minutes on four. `pytest -m "not mutation"` leaves out the tests that run a mutation pass, the most expensive kind here, and
takes about a minute and a half; `pytest -n 0` is one process, for a debugger.

**Each file is a group, and stays on one process.** The tests of one file share what they build and what they board, so
`tests/conftest.py` names the groups: a file each, and for the files that hold one check for every worker, a worker each. A new
file needs nothing; a new test of a kind that runs a pass is in the `mutation` category by what it is, decided in the same place.

**`plumb board` is spread the same way, and says what the suite says.** Each worker observes the tests it runs and hands what it saw
to the process that makes the board, so the board of this project is `plumb board`: about three minutes on four cores, the same
46 proven as one process gives. `plumb board -- -n 0` is the one-process board, and it is what to reach for when a worker is
what you are debugging.

**The install is required.** `plumb series` is a module, mounted through the `plumb.modules` entry
point, and entry points are read from installed distribution metadata — so a bare checkout on
`PYTHONPATH` has no modules and the series tests fail with `invalid choice`. The same is true of
the tool itself: run it from an uninstalled checkout and `plumb series` is simply absent.

**The spec checks need goldspec.** The tests under `spec/` import the `goldspec` library, which is
a separate product and not a dependency of Plumb. Install its wheel, or put a goldspec checkout's
`src/` on `PYTHONPATH`, before running the whole suite.

If an `src/plumbspec.egg-info/` is present and stale, it shadows the real metadata and the entry
point disappears with it. Delete it and reinstall.

## Ground rules

- **The spec is the authority.** `spec/` is Plumb's own gold-spec — its flows,
  starting from `spec/developer-day.md`, and the checks over them, run with `pytest`. Behavior changes land with the story and tests that prove them —
  Plumb traces itself with its own gates.
- **No core feature without a real consumer.** The core grows only when an actual project needs it;
  a second adapter lands only when a second project adopts Plumb. That discipline is what proves
  the abstraction rather than guessing at it.
- **Adapters follow the contract.** New language adapters implement
  [`docs/adapter-contract.md`](docs/adapter-contract.md) and produce the manifest from a real test
  run.

## Checking the documentation is true

[`QUALITY.md`](QUALITY.md) — three passes over the documentation, and the rule that every finding a
test could hold becomes a test. Run when a change alters what the pages assert.

## Scope

Plumb keeps its scope tight on purpose. Before a large change, propose it at
[support.plumbspec.org](https://support.plumbspec.org) so we can agree it fits before you build it.
