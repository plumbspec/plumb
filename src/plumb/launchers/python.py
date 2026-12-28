"""The Python launcher: run a project's tests under the in-process adapter, or read what they cite.

Python observes in-process: the adapter is called with a resolved :class:`ProductionSurface` rather than
handed a run file, so this launcher also finds the interpreter the project's tests run under and what that
interpreter must be able to import (`dev07-3-3`).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from plumb import family, launch, runfile
from plumb.config import Config, PYTHON
from plumb.core.manifest import Manifest
from plumb.launch import LaunchFailed, RUN_FILE


def _cited_python(config: Config, pytest_args: list[str],
                  report: Callable[[str], None] | None) -> list[str]:
    interpreter = _interpreter(config)
    say = report or (lambda line: None)
    work = launch._scratch(config)
    manifest_path = work / "manifest.json"
    (work / "cited.txt").unlink(missing_ok=True)
    run_file = runfile.write(config, work / RUN_FILE, pytest_args=tuple(pytest_args),
                             surface=False, cited=True)
    done = subprocess.run(
        [str(interpreter), "-m", "plumb.adapters.python", str(run_file), str(manifest_path)],
        cwd=config.root, env={**os.environ, "PYTHONPATH": _subprocess_path(config, say)},
        encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode != 0:
        print(done.stdout[-3000:], file=sys.stderr)
        raise LaunchFailed(
            f"the Python adapter could not read what the tests cite under {interpreter} "
            f"(exit {done.returncode})")
    return launch._read_cited(work / "cited.txt", "Python", work)


def _python(config: Config, pytest_args: list[str], *, mutation: bool,
            report: Callable[[str], None] | None, tests: bool = False) -> Manifest:
    """Always the project's own interpreter, over a run file, out to a manifest.

    The adapter imports the project's code and its test framework, so it has to run where those
    live. While Plumb is a checkout on the path that happens to be this interpreter; installed as
    its own artifact it is emphatically not, and running the adapter here would fail to import the
    project — or worse, import a *different* copy of it that happens to be on the path.

    **The same shape as the JVM adapter, and now for the same reason.** An adapter is a separate
    program the launcher hands already-resolved values to (`dev07-3-3`), and one the launcher can also
    *import* is a privileged one. That privilege is where a language's assumptions get in: the
    archetype was collected from an executing Python spec for months and no other language could
    have offered it, which is the shape a second home takes when one adapter can do what the
    others cannot.

    There was an in-process fast path taken when the interpreter matched. It went unmeasured here
    by construction — `_shadowing_root` sends any project supplying a package by the tool's own
    name out of process — so the branch this project ran was never the branch its adopters ran,
    which is the standing objection to shipping a path no board can see.
    """
    interpreter = _interpreter(config)
    say = report or (lambda line: None)
    work = launch._scratch(config, mutating=mutation)
    manifest_path = work / "manifest.json"
    launch._clear_stale(manifest_path)
    run_file = runfile.write(config, work / RUN_FILE,
                             pytest_args=tuple(pytest_args), mutation=mutation)
    say(f"python: {interpreter}")
    # The adapter keeps the run's position current beside its manifest, and the heartbeat reads it
    # (`dev07-1-5`). Cleared first, so a position said here was produced by THIS run.
    progress = work / "progress.txt"
    progress.unlink(missing_ok=True)
    stop, watcher = launch._heartbeat("suite", say, progress, label="python")
    # The child's chatter is relayed by this process rather than handed the descriptor. Letting it
    # inherit stdout corrupts the neutral format (`dev07-5-3`), because `contextlib.redirect_stdout`
    # rebinds only Python's `sys.stdout` and a subprocess writes straight onto the channel `--json`
    # is emitted on. Handing it `sys.stderr` instead traded that for a narrower fault: a caller
    # whose `sys.stderr` is not a real file — a test harness capturing it, an embedding host — has
    # no `fileno` to give, and the run dies in `subprocess` rather than saying anything. Relaying
    # costs one loop and works for both, and it is read line by line so the suite's progress still
    # arrives while it runs rather than in one block at the end.
    child = family.spawn(
        [str(interpreter), "-m", "plumb.adapters.python", str(run_file), str(manifest_path)],
        cwd=config.root, env={**os.environ, "PYTHONPATH": _subprocess_path(config, say)},
        encoding="utf-8", errors="replace", bufsize=1, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with child:
        try:
            for line in child.stdout or ():
                print(line.rstrip("\n"), file=sys.stderr, flush=True)
        except KeyboardInterrupt:
            # `with child` only waits, so an interrupt that reached this process and not the adapter
            # (a wrapper, a CI step that cancels) left the adapter mutating in the background and a
            # mutant in the adopter's tree. Stop it first, then put the source back and say which
            # file (`dev07-2-3-ur4`) — the Java path's behaviour, for the same promise.
            launch._stop_and_restore(child, config.root, say)
            raise
        finally:
            stop.set()
            watcher.join(timeout=1)
    if child.returncode != 0 or not manifest_path.is_file():
        raise LaunchFailed(
            f"the Python adapter failed under {interpreter} (exit {child.returncode})")
    manifest = Manifest.read(manifest_path)
    if tests:
        # The per-test fact, named — what a reader needs when a board is not what they expected
        # (`dev07-3-2`), the same as the Java path gives.
        seen = {}
        for story in manifest.stories.values():
            for cited in story.citations:
                seen.setdefault(cited.test, cited.grounding)
        for test, grounding in sorted(seen.items()):
            say(f"python: {grounding:<11} {test}")
    return manifest


def _interpreter(config: Config) -> Path:
    """The interpreter the *project* runs under, which is not necessarily the tool's.

    Declared beats discovered beats current. The discovery is deliberately dumb — a venv in the
    usual place, or one already active — because guessing harder is how a tool picks the wrong
    Python and reports a project's own code missing.
    """
    declared = config.options.get("interpreter") if config.adapter == PYTHON else None
    if declared:
        return _absolute(config.root / declared)
    active = os.environ.get("VIRTUAL_ENV")
    candidates = [Path(active) / "bin" / "python"] if active else []
    candidates += [config.root / ".venv" / "bin" / "python", config.root / "venv" / "bin" / "python"]
    for candidate in candidates:
        if candidate.is_file():
            return _absolute(candidate)
    return Path(sys.executable)


def _absolute(path: Path) -> Path:
    """Absolute, and deliberately **not** resolved.

    A virtualenv's ``bin/python`` is a symlink to the base interpreter, and Python works out
    ``sys.prefix`` from the path it was *invoked* by. Following the link therefore runs the base
    interpreter with none of the venv's packages — the project's own test framework included.

    This passed a first test anyway, because the machine happened to have pytest installed
    globally too: the venv was destroyed and the run succeeded on the wrong interpreter's
    packages. A resolved path is the kind of tidiness that silently answers a different question.
    """
    return Path(os.path.abspath(path))


def _own_path() -> str:
    """Where this code lives, so a subprocess under another interpreter can import it.

    A zipapp is a zip, and Python imports out of a zip on ``sys.path`` — so the artifact adds
    itself to ``PYTHONPATH`` and needs nothing installed into the project's environment. That
    only works because the core has no dependencies: there is nothing else to bring along.
    """
    here = Path(launch.__file__).resolve()
    for parent in here.parents:
        # Inside a zipapp the package sits under the archive itself, which is a file, not a dir.
        if parent.is_file():
            return str(parent)
    return str(here.parent.parent)


def _import_roots(config: Config) -> tuple[str, ...]:
    """Where the *project's* own code is imported from. A declared production path names the
    code; the directory Python imports it *from* is its parent when it is a package, and itself
    when it is not."""
    roots: list[str] = []
    for path in config.resolved(*config.production):
        root = path.parent if (path / "__init__.py").is_file() else path
        if root.is_dir() and str(root) not in roots:
            roots.append(str(root))
    return tuple(roots)


def _shadowing_root(config: Config) -> str | None:
    """The project's import root that supplies a package by *our* top-level name, if any.

    Only one project has ever had one — Plumb — which is precisely why it went unnoticed: the
    reference project is the single case the defect can reach, and it reaches it in the direction
    that flatters.
    """
    ours = __name__.split(".")[0]
    return next((r for r in _import_roots(config) if (Path(r) / ours / "__init__.py").is_file()),
                None)


def _subprocess_path(config: Config, say: Callable[[str], None]) -> str:
    """The child's ``PYTHONPATH``: **the project first, the artifact last**, inherited kept.

    The artifact puts itself on the path so a foreign interpreter can import the adapter
    (:func:`_own_path`), and for almost every project that is invisible — the artifact carries one
    top-level package, ``plumb``, and a project does not have one.

    A project supplying a package by the tool's own name is the case that exposes this. Putting
    the artifact first shadowed the project's own package: ``-m plumb.adapters.python`` binds
    ``sys.modules['plumb']`` at interpreter startup, before pytest applies any path configuration
    of its own, so every ``import plumb`` in the suite resolved to the *shipped* copy instead of
    the tree. Nothing then ran under a declared production root, grounding read `inert` for every
    behavioural story, and the board reported the tool as almost entirely unproven while the same
    commit run from source read 41 proven. It failed silently and in the flattering direction —
    a passing suite over the wrong code.

    Ordering the project ahead of the artifact is also the honest semantic: a run is supposed to
    exercise the code in the tree. Inherited ``PYTHONPATH`` is preserved rather than discarded,
    because a project entitled to set it is entitled to have it survive.
    """
    roots = _import_roots(config)
    inherited = (p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p)
    own = _own_path()
    shadow = _shadowing_root(config)
    if shadow:
        # Surfaced rather than silent (`dev07-5-1`): which copy of itself the tool just ran is the one
        # thing a reader cannot recover from the board afterwards.
        say(f"python: the project supplies its own 'plumb' package from {shadow} — using it")
    return os.pathsep.join([*roots, *inherited, own])


# ---- the contract every launcher keeps (`plumb.launchers`) ---------------------------------------------


def produce(config: Config, *, pytest_args, mutation: bool, report, tests: bool) -> tuple[Manifest, bool]:
    """This project's manifest from running its tests, and whether its observation failed doing so
    (`dev07-1-3`). Python observes in-process, so it has no run of its own that can be unobserved."""
    return _python(config, list(pytest_args), mutation=mutation, report=report, tests=tests), False


def cited(config: Config, *, pytest_args, report) -> list[str]:
    """The subjects this project's tests cite, read and not run (`dev07-3-1-ur16`)."""
    return _cited_python(config, list(pytest_args), report)
