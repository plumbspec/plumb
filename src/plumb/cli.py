"""``plumb`` — the command line: the board, the session and the series.

``plumb board`` runs the adapter over a test run and emits the derived result (``dev07-5-1``).

**The support verb is not here.** It was, and it left with the capability in the release that gave
the name up (``dev08-1-5``). What answers that name now is a module, mounted through the
`plumb.modules` entry point like any other — and the core keeps no copy of it, because a core that
still ships the verb is a core that still claims the capability (``dev08-1-5-ur3``, ``dev08-1-5-nfr1``). What
stayed is what a module builds on: the transport surface and the enrolment it resolves through
(``dev08-1-5-sr2``).
"""

from __future__ import annotations

import argparse
import os
import json
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

from plumb import __version__, boardtext, statefile
from plumb.boarding import (Ask, CannotBoard, EXIT_CANNOT_BOARD, EXIT_NOTHING_OBSERVED, EXIT_OK,
                            board)

#: Said once, because three commands offer the same flag and three wordings would drift.
ENROLMENT_HELP = "enrolment file (default: ~/.config/plumb/enrolment.json)"

#: Which project the command is *about*, which is not always the one you are standing in. The pull
#: already read this flag through `getattr` and no parser defined it, so the answer was always
#: `None` and the subject came from wherever the shell happened to be.
PROJECT_HELP = ("the project whose subject this series belongs to (default: the project the series "
                "file lives in)")


def _push_series(store: Path, enrolment: str | None, project: str | None = None) -> str:
    """Send what the service has not been given, and say what happened in one line.

    Shared by `board --push` and `series push` so there is one implementation and two triggers.
    Which one you reach for is a question about *when*, never about *what*, and two answers to
    *what* would drift.
    """
    from plumb.transmit import push_series

    outcome = push_series(store, Path(enrolment) if enrolment else None, project)
    if outcome.reason:
        return f"series: not pushed — {outcome.reason}"
    if not outcome.sent:
        return "series: nothing to push"
    return f"series: pushed {len(outcome.sent)} record(s)"


def _unreadable_project(store: Path, project) -> str | None:
    """Why the project a series belongs to cannot be read, or ``None`` when it can.

    Read before anything is sent or fetched, so a configuration that cannot be read at all is a
    sentence and an exit code, not a traceback from wherever the file happened to be read first.
    A setting written where it cannot be used — an address in plumb.toml among them
    (`dev07-6-2-1-1-sr4`) — is named here and the command carries on (`dev00-1-2-ur6`).
    """
    from plumb.config import Config, InvalidConfig
    from plumb.transmit import _owning_project

    root = Path(project) if project else _owning_project(Path(store).resolve().parent)
    if root is None:
        return None
    try:
        config = Config.find(root)
    except InvalidConfig as bad:
        return str(bad)
    for note in config.ignored:
        print(f"plumb: {note}", file=sys.stderr)
    return None


def cmd_series_push(args) -> int:
    """``dev07-6-3-sr1`` — push a series on its own, whenever the operator chooses.

    **Never fails on an unreachable holder.** A board is derived from a run and complete without
    the network, so the exit code says whether the *store* was readable rather than whether the
    network was up — otherwise a holder outage becomes a red build for a reason that has nothing
    to do with the project (`dev07-6-2-1-4-ur3`, `dev07-5-3`'s shape).
    """
    store = Path(args.file)
    if not store.is_file():
        print(f"no series at {store} — run `plumb board --series {store}` first", file=sys.stderr)
        return 1
    unreadable = _unreadable_project(store, getattr(args, "project", None))
    if unreadable:
        print(f"series: not pushed — {unreadable}", file=sys.stderr)
        return 2
    if getattr(args, "dry_run", False):
        from plumb.transmit import wire_form

        records, how = wire_form(store, Path(args.enrolment) if args.enrolment else None,
                                 getattr(args, "project", None))
        print(f"series: {len(records)} record(s) would be {how}\n")
        for record in records:
            print("  " + json.dumps(record, separators=(",", ": ")))
        if not records:
            print("  (nothing pending — an unchanged project has nothing to say)")
        return 0
    print(_push_series(store, getattr(args, "enrolment", None), getattr(args, "project", None)))
    return 0


def cmd_series_show(args) -> int:
    """``dev07-6-3`` — read a history back: when it changed, when we last looked, what keeps changing.

    Facts and no verdict. Status derives from a run (`dev07-4-3`), so a history that graded anything
    would be a second source of truth about it — and the two would disagree the first time somebody
    opened an old file.
    """
    from plumb.core.series import (CACHE, InvalidSeries, discarded, extent, history, overview,
                                   read, sent_mark)

    store = Path(args.file)
    if not store.is_file():
        print(f"no series at {store} — run `plumb board --series {store}` first", file=sys.stderr)
        return 1

    try:
        entries = read(store)
    except InvalidSeries as bad:
        print(f"series: {bad}", file=sys.stderr)
        return 1
    if not entries:
        # Not an error and not an empty table: a store that exists and holds nothing is a project
        # that has run once and changed nothing, which is the healthy case (`dev07-5-2`).
        print(f"{store}: no history yet")
        return 0

    for gone in discarded(entries):
        # First, and never as a footnote. A reader who scrolls past this reads the rest as the
        # whole history, which is the one thing `dev07-6-2` exists to prevent.
        print(f"discarded {gone.discarded_from}–{gone.discarded_through}"
              + (f" at {gone.when}" if gone.when else "") + f" — {gone.reason}")

    # What this copy is, and what it holds (`dev07-6-3`). Stated on every read from either end, because
    # the invariant underneath the whole hierarchy is that **no store answers a question about a
    # range it does not hold as though it held it** — and a reader with two files open has nothing
    # to correct toward unless one of them says it is derived.
    mark = sent_mark(store)
    through = int(mark.read_text().strip() or 0) if mark.is_file() else 0
    holds = extent(entries, through)
    if holds.role == CACHE:
        print(f"cache of {holds.holder or 'a holder that keeps the history'}"
              + (f", seq {holds.first}–{holds.last}" if holds.first is not None else "")
              + " — derived, not a second opinion")

    # `dev07-6-2`'s reason applied one step further out (`dev07-6-1`): a history that cannot show it began
    # here is not a short history, and a reader handed a confident small number with nothing
    # disagreeing has been told something false about a fortnight. Below the discarded lines and
    # above the table — `dev07-6-2` claims the first position outright and this claims only that a
    # reader cannot reach a count without passing it.
    if not holds.whole:
        print("history of UNKNOWN EXTENT — this file carries no origin stamp, so it cannot show "
              "whether it\n  is the whole history. A count below is a floor, never a total. A "
              "series written before\n  stamping existed reads this way; so does one restored "
              "from a partial copy.")

    if args.subject:
        for entry in history(entries, args.subject):
            went = f"{entry.result} · {entry.grounding}" if entry.result else "gone"
            print(f"  {entry.when or 'when unknown':<22}{went:<26}{entry.test}"
                  + (f" · {entry.about}" if entry.about else ""))
        return 0

    rows = sorted(overview(entries), key=lambda s: (-s.changes, s.subject))
    print(f"{'subject':<28}{'last changed':<22}{'last looked':<22}{'changes':>7}")
    for row in rows:
        print(f"{row.subject:<28}{row.changed or '—':<22}{row.checked or 'never':<22}"
              f"{row.changes:>7}")
    return 0


def _where_subject_was_looked_for(file, project) -> str:
    """Which plumb.toml a subject was read from, said so the reader edits the right one.

    The owner of the file being written, which is not necessarily the directory the command was run
    from — so naming it is the difference between a fix and a search.
    """
    from plumb.config import CONFIG_NAME
    from plumb.transmit import _owning_project

    looked = [Path(project).resolve() / CONFIG_NAME] if project else []
    owner = _owning_project(Path(file).resolve().parent)
    if owner is not None:
        looked.append(owner / CONFIG_NAME)
    if not looked:
        return (f"{Path(file).resolve().parent} has no plumb.toml above it, so the file belongs to "
                f"no project")
    return "no `subject` in " + " or ".join(str(p) for p in dict.fromkeys(looked))


def cmd_series_pull(args) -> int:
    """``dev07-6-3`` — fetch the history the holder keeps for this subject, and write it down.

    The custodial half made real: a store that cannot hand it back is holding nothing for anyone
   , and until this existed the only way to see it was a hand-written `curl`. Retrieval is
    also the signal eviction ranks on, so reading your history is what keeps it.
    """
    from plumb.transmit import _configured_subject
    from plumb.transport import for_capability, variables

    project = getattr(args, "project", None)
    unreadable = _unreadable_project(Path(args.file), project)
    if unreadable:
        print(f"series: not pulled — {unreadable}", file=sys.stderr)
        return 2
    # Found the way a push finds it (`dev07-6-3-sr2`), so a history is read back from where it
    # was sent rather than from wherever an enrolment file happens to point.
    destination = for_capability("series",
                                 enrolment_path=Path(args.enrolment) if args.enrolment else None,
                                 root=project or Path(args.file).resolve().parent)
    if destination is None:
        endpoint_var, credential_var, _ = variables("series")
        print(f"series: not pulled — no destination named for series: set {endpoint_var} and "
              f"{credential_var}, or enrol", file=sys.stderr)
        return 1
    subject = args.subject or destination.subject or _configured_subject(Path(args.file), project)
    if not subject:
        looked = _where_subject_was_looked_for(args.file, project)
        print(f"series: no subject to ask for — {looked}\n"
              "  Name one with `subject = \"…\"` in the project's plumb.toml — it names a series "
              "inside the store you own, so it is yours to choose — or pass --subject NAME, or "
              "--project . to read this directory's plumb.toml instead", file=sys.stderr)
        return 1

    import json
    import urllib.error
    import urllib.request

    from plumb.transmit import TIMEOUT_SECONDS

    headers = {"Authorization": f"Bearer {destination.credential}"}
    endpoint = destination.url
    request = urllib.request.Request(f"{endpoint.rstrip('/')}/series/{subject}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
            held = json.loads(answer.read())
    except urllib.error.HTTPError as refused:
        try:
            explained = json.loads(refused.read().decode())
            note = explained.get("error") or ""
            for extra in ("holder", "hint", "grants"):
                if explained.get(extra) is not None:
                    note += f" [{extra}: {explained[extra]}]"
        except (ValueError, OSError):
            note = ""
        if refused.code == 404:
            print(f"series: the holder has nothing for {subject}", file=sys.stderr)
            return 1
        print(f"series: the holder said {refused.code}"
              + (f" — {note}" if note else ""), file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, TimeoutError) as unreachable:
        from plumb.transmit import where

        print(f"series: holder unreachable: {unreachable} — "
              f"{where(request.full_url, destination)}", file=sys.stderr)
        return 1

    # The copy says it is a copy (`dev07-6-3`). Written into the file rather than worked out later
    # from configuration, because the question is about *this file* and its answer has to survive
    # being moved, mailed, or opened somewhere the project is not. Last, so the holder's own
    # sequence is untouched and a reader diffing two copies sees the same records in the same order.
    from dataclasses import asdict
    from datetime import datetime, timezone

    from plumb.core.series import Retrieved

    records = list(held["records"])
    marker = Retrieved(seq=max((r.get("seq", 0) for r in records), default=0) + 1,
                       retrieved_from=f"{endpoint.rstrip('/')}/series/{subject}",
                       at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    out = Path(args.file)
    out.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records)
                   + json.dumps(asdict(marker), separators=(",", ":")) + "\n")
    print(f"series: pulled {len(records)} record(s) for {subject} -> {out}")
    return 0


def cmd_manifest_migrate(args) -> int:
    """Bring a manifest forward on disk. Offered, never automatic.

    The command two of `manifest.py`'s own messages have named since before it existed, including
    the one printed to a reader whose manifest is out of the window — so until now the tool told
    them to run something it did not have.
    """
    from plumb.core.manifest import SCHEMA_VERSION, InvalidManifest, Manifest

    path = Path(args.file)
    try:
        text = path.read_text()
    except OSError as unreadable:
        print(f"cannot read {path}: {unreadable}", file=sys.stderr)
        return 1

    was = json.loads(text).get("schema_version") if text.strip().startswith("{") else None
    if str(was) == SCHEMA_VERSION:
        print(f"{path} is already at schema {SCHEMA_VERSION}")
        return 0
    try:
        climbed = Manifest.migrate(text)
    except (InvalidManifest, ValueError) as refused:
        # Named, never guessed at: a shape outside the chain cannot be inferred, and writing a
        # plausible file over the only copy of the evidence is worse than refusing (`dev07-3-1`).
        print(f"{path}: {refused}", file=sys.stderr)
        return 1

    path.write_text(climbed.to_json())
    print(f"{path}: schema {was} -> {SCHEMA_VERSION}")
    return 0


def cmd_init(args) -> int:
    """``dev00-1-2``, ``dev00-1-3`` — write what is missing, keep what is there, say what to do next."""
    from plumb.scaffold import init, next_steps

    outcome = init(args.project)
    for name in outcome.written:
        print(f"wrote    {name}")
    for name in outcome.kept:
        # Never overwritten, and never silent about it: a file the tool wrote once belongs to the
        # project the moment it lands, and the adopter has to know which half they are looking at.
        print(f"kept     {name}  (already present — left exactly as it is)")
    print(f"\ndetected {outcome.detected.adapter}")
    for note in outcome.detected.notes:
        print(f"  still to do: {note}")
    print(next_steps(outcome.detected))
    return 0


def _say_cursor(cursor, config) -> None:
    """What the last session left, or both reasons there is nothing (`dev03-1`)."""
    print(f"  cursor    {config.cursor}")
    if cursor is None:
        print("            none — either this is the first session, or the last one did not wrap.")
        print("            Not reconstructed from the log: which of the two it is is not "
              "something\n            the repository can be read to find out.")
        return
    print(f"  next      {cursor.get('NEXT_TASK') or '(unset)'}")
    print(f"  ref       {cursor.get('REF') or '(unset)'}")
    for line in textwrap.wrap(cursor.get("CONTEXT"), 76):
        print(f"            {line}")


def _say_history(config, project) -> None:
    """Where a history stands, for the projects that keep one (`dev10-3`)."""
    from plumb import session

    if not config.series:
        return
    moved = session.volatile(config, project)
    print(f"  history   {config.series} · {session.transitions(config, project)} "
          f"transition(s) recorded")
    for row in moved:
        print(f"            {row.subject} has moved in {row.changes} runs — "
              f"today's move is not its first")


def cmd_session(args) -> int:
    """Open from a cursor, close by measuring against the spec (`dev03`).

    Two commands and a deliberate asymmetry: opening reports everything it finds and refuses
    nothing, because the cost of a wrong open lands on the person who can see it; closing refuses,
    because the cost of a wrong close lands on a session that cannot (`dev10-1`).
    """
    from plumb import session
    from plumb.config import Config, InvalidConfig
    from plumb.core.gate import PROVEN
    from plumb.launch import LaunchFailed

    project = Path(args.project)
    try:
        config = Config.find(project)
    except InvalidConfig as bad:
        print(f"{bad}", file=sys.stderr)
        return EXIT_CANNOT_BOARD

    cursor_path = project / config.cursor
    reading_path = session.reading_path(project)
    cursor = session.read_cursor(cursor_path)

    if args.command == "start":
        _say_cursor(cursor, config)

        unclean = session.dirty(project, config.repos)
        try:
            reading, _ = session.take_reading(config, project)
        except (LaunchFailed, InvalidConfig) as bad:
            print(f"plumb: cannot take a reading — {bad}", file=sys.stderr)
            return EXIT_CANNOT_BOARD

        print(f"  ground    {'clean' if not unclean else 'UNCOMMITTED in ' + ', '.join(unclean)}")
        if unclean:
            print("            the last session did not wrap, so the cursor may not describe "
                  "what is here")
        print(f"  board     {reading.total - reading.proven} unproven of {reading.total}")
        _say_history(config, project)
        statefile.replace(reading_path, reading.to_json())

        if cursor is not None and cursor.get("REF"):
            standing = {sid: st for sid, st in reading.statuses.items()
                        if cursor.get("REF").startswith(sid) or sid in cursor.get("REF")}
            for sid, status in sorted(standing.items()):
                print(f"  target    {sid} is {status}"
                      + (" — already proven; check the cursor is current" if status == PROVEN
                         else ""))
        print(f"\nWhen you are done:  plumb session wrap-up --next '…' --ref … --context '…'")
        return EXIT_OK

    # ── wrap-up: the gate, and it is held before anything is spent or written ──
    #
    # The order is the load-bearing part. This ran the board first, appended to the series, wrote
    # the cursor, and only then asked whether the tree was committed and the cursor filled in — so
    # a session caught by the gate had already had a cursor written to disk and a transition
    # appended to its history, and satisfying the gate meant running the whole board a second time
    # and appending a second time. The refusal is free and the reading is not, so the free half
    # goes first: nothing here is spent, and nothing is written, until the gate has passed.
    #
    # What that costs is the delta on a refused close, which is the right thing to lose — the
    # session is not over, and the number is reported on the run that actually ends it (`dev10-2`).
    intended = dict(cursor.fields) if cursor else {}
    sets_cursor = bool(args.next_task or args.ref or args.context)
    for key, value in (("NEXT_TASK", args.next_task), ("REF", args.ref),
                       ("CONTEXT", args.context)):
        if value:
            intended[key] = value

    # What this run will write, exempted from the check the same way it used to be exempted after
    # the fact: a command cannot both write a file and require it to have been committed already,
    # which would make the gate unsatisfiable in one pass (`dev10-1`). Computed from the intent
    # rather than from the act, which is the only difference — the set is identical.
    #
    # Keyed on *being given* the fields rather than on the values differing. Passing the same values
    # a second time still rewrites the file, and a cursor left uncommitted by an earlier run has to
    # stay exempt on the run that writes over it, or the gate is unsatisfiable in one pass for
    # exactly the session that already failed to close once.
    will_write = []
    if sets_cursor:
        will_write.append(config.cursor)
    if config.series:
        will_write.append(config.series)

    reasons = []
    if not intended:
        reasons.append(f"no cursor at {config.cursor} — set one with --next/--ref/--context")
    else:
        for missing in session.Cursor(intended).missing:
            reasons.append(f"cursor field {missing} is empty")

    unclean = session.dirty(project, config.repos, ignoring=will_write)
    if unclean:
        # Committing is checked and pushing is not: a remote is somebody else's availability, and a
        # gate that fails when a network does trains people to pass --force (`dev10-1`).
        reasons.append(f"uncommitted work in {', '.join(unclean)} — the reasoning lives in the "
                       f"commit message")

    if reasons:
        print("plumb: not wrapped —", file=sys.stderr)
        for reason in reasons:
            print(f"  · {reason}", file=sys.stderr)
        # Said explicitly, because the previous order made the opposite true and a reader who
        # learned it there would go looking for what to undo.
        print("\n  nothing was written and no reading was taken — fix the above and run the same "
              "command again.", file=sys.stderr)
        return 1

    try:
        reading, manifest = session.take_reading(config, project)
    except (LaunchFailed, InvalidConfig) as bad:
        print(f"plumb: cannot take a reading — {bad}", file=sys.stderr)
        return EXIT_CANNOT_BOARD

    before = None
    if reading_path.is_file():
        try:
            before = session.Reading.from_json(reading_path.read_text())
        except (OSError, ValueError):
            before = None

    print(f"  board     {reading.total - reading.proven} unproven of {reading.total}")
    if before is None:
        print("            no opening reading — this session's delta cannot be computed.\n"
              "            Differencing against something older would report a number this "
              "run does not support.")
    else:
        delta = session.difference(before, reading)
        sign = f"+{delta.moved}" if delta.moved >= 0 else str(delta.moved)
        print(f"  session   {sign} proven since {before.when}")
        for sid in delta.became:
            print(f"            + {sid}")
        for sid in delta.lost:
            # Reported exactly as readily as a gain: a proof that later fails un-proves its story,
            # and a loop that made the honest end of a hard day expensive is one people route
            # around (`dev07-4-3`, `dev10-2`).
            print(f"            - {sid} is no longer proven")

    # The gate has passed, so from here the writes happen and nothing after them can refuse.
    wrote = []
    if config.series:
        from plumb.core import series

        series.append(project / config.series, manifest)
        wrote.append(config.series)
        if before is None:
            # With no opening reading there is no mark to count from, and a count from the start of
            # the store would claim earlier sessions' transitions as this one's.
            print(f"  history   appended → {config.series} (no opening reading, so this "
                  f"session's transitions are not counted)")
        else:
            moved = session.since(config, project, before.series_seq)
            print(f"  history   {len(moved)} transition(s) recorded this session → "
                  f"{config.series}")

    if sets_cursor:
        session.write_cursor(cursor_path, intended)
        cursor = session.read_cursor(cursor_path)
        wrote.append(config.cursor)

    print(f"  cursor    set → {cursor.get('REF')}")
    if wrote:
        # What this command cannot require committed is what it just wrote, so it is named as the
        # last step rather than left for the next close to refuse (`dev10-1`).
        print(f"\nOK — commit {', '.join(wrote)}; the next session runs: plumb session start")
    else:
        print("\nOK — the next session runs: plumb session start")
    return EXIT_OK


def cmd_footprint(args) -> int:
    """What this tool has written, where, and what losing each place would cost (`dev00-1-4`).

    Printed rather than only documented, because the reference cannot show an adopter *their* paths:
    every location honours an `XDG_*` variable and two have overrides of their own, so the answer to
    "where is my friction store" is a property of the machine and not of the manual.
    """
    from plumb import footprint
    from plumb.config import Config, InvalidConfig
    from plumb.launch import _runs_dir

    try:
        config = Config.find(args.project)
    except InvalidConfig as bad:
        print(f"{bad}", file=sys.stderr)
        return EXIT_CANNOT_BOARD

    def here(wrote) -> str:
        """Whether this place exists on this machine now (`dev00-1-4-ur4`). A module names its
        places in words rather than paths, so for those there is nothing to look at."""
        if wrote in modules:
            return ""
        place = Path(wrote.where)
        return "present" if (place if place.is_absolute()
                             else Path(args.project) / place).exists() else "absent"

    modules = footprint.from_modules()

    sections = (("in this project — your repository already carries these",
                 footprint.in_project(config, Path(args.project))),
                ("outside it — the half a repository does not carry",
                 footprint.user_level(_runs_dir(config))),
                # Last, and named as theirs. A module's state is invisible to whoever is deciding
                # what to protect otherwise, and the core stops being able to answer for it the
                # moment a capability moves out (`dev08-1-2-ur2`). Omitted entirely where no module
                # declares anything, because a module with no state is ordinary, not a finding.
                ("added by modules — the core does not own these", modules))
    for heading, places in (s for s in sections if s[1]):
        print(f"\n{heading}\n")
        for wrote in places:
            # `dev00-1-4-ur3` — the list names what is irreplaceable, so somebody can point the backup
            # they already run at it. That is what the archive this tool used to offer was for, and
            # saying it costs a word where taking custody cost three policies core cannot own.
            marks = " ".join(filter(None, [
                here(wrote),
                "" if wrote.keep else "disposable",
                "IRREPLACEABLE" if wrote.irreplaceable else "",
                "shared" if wrote.shared else "",
                "SECRET" if wrote.secret else ""]))
            print(f"  {wrote.where}" + (f"   [{marks}]" if marks else ""))
            # A path is never broken across lines: the reader copies it.
            for line in textwrap.wrap(wrote.what, 72, break_on_hyphens=False,
                                      break_long_words=False):
                print(f"      {line}")
    # Facts, and then nothing. What to do about a secret depends on a threat model, an
    # infrastructure and a set of obligations this tool cannot see, and `dev00-1-4-nfr3` is the whole
    # argument: naming what a thing is leaves the judgement where it belongs.
    print("\nIRREPLACEABLE means nothing else holds it: a run that was not recorded cannot be\n"
          "recovered from a later one, and a record that has not reached a holder exists only\n"
          "here. SECRET means the file carries a credential.\n\n"
          "Plumb takes no archive of any of it.")
    return EXIT_OK


def _say_left(left) -> None:
    """What the archive refused, and which of it a restore will have to be given by hand."""
    needed = [entry for entry in left if entry.get("needed")]
    other = [entry for entry in left if not entry.get("needed")]
    if needed:
        print("\n  left out, and a restore is incomplete without it:")
        for entry in needed:
            print(f"    {entry['where']}")
            for line in textwrap.wrap(entry["why"], 70):
                print(f"        {line}")
    if other:
        print("\n  left out, and nothing is missing for it:")
        for entry in other:
            first, *rest = textwrap.wrap(f"{entry['where']} — {entry['why']}", 74) or [""]
            print(f"    {first}")
            for line in rest:
                print(f"        {line}")


def cmd_registry_moved(args) -> int:
    """Named where it is performed, rather than failing where it is used (`dev00-1-1-nfr2`)."""
    print("plumb: managing a registry is the service operator's, and this is the client.\n\n"
          "  It belongs to whoever runs a holder, where it can actually be performed.\n"
          "  If you are enrolling, you do not mint your own credential — the operator sends one.\n"
          "  If you want an account of your own:  plumb account open --email <address>",
          file=sys.stderr)
    return 1


def cmd_board(args) -> int:
    """Run a board and note what it was asked to do.

    A wrapper rather than a line at each `return`: this function has several exits and a note taken
    on only some of them is worse than none — a filing would carry the shape of whichever run
    happened to end the way somebody remembered to record.
    """
    import sys as _sys

    outcome = "unfinished"
    try:
        code = _board(args)
        outcome = f"exit {code}"
        return code
    except SystemExit as leaving:
        outcome = f"exit {leaving.code}"
        raise


def _cited(args) -> int:
    """`board --cited`: what the tests cite, from each adapter, with no test run (`dev07-3-1-ur16`).

    The output is the board's own pair of forms — `--json` for a machine, lines for a person — and
    stdout carries only the answer. No answer writes nothing there (`dev07-3-1-sr5`).
    """
    import json

    from plumb.config import Config, InvalidConfig
    from plumb.launch import LaunchFailed, cited

    try:
        found = cited(Config.find(args.project or "."), pytest_args=args.pytest_args,
                      report=lambda line: print(line, file=sys.stderr, flush=True))
    except (LaunchFailed, InvalidConfig) as bad:
        print(f"{bad}", file=sys.stderr)
        return EXIT_CANNOT_BOARD
    if args.json:
        print(json.dumps({"cited": found}, indent=2))
    else:
        for one in found:
            print(one)
    return EXIT_OK


def _board(args) -> int:
    """Ask for a board, print it, and exit with what the run was.

    Every number printed is one the gate produced. What is asked, and what is found, is `plumb.boarding`'s;
    the words are `plumb.boardtext`'s. This is the part that is the command: which stream each goes to.
    """
    if getattr(args, "cited", False):
        return _cited(args)

    # Progress and the series lines go to stderr on every path, a manifest read as much as a run.
    say = lambda line: print(line, file=sys.stderr, flush=True)
    ask = Ask(project=args.project, manifests=tuple(args.manifest or ()), scope=args.scope,
              mutation=args.mutation, pytest_args=tuple(args.pytest_args or ()),
              tests=getattr(args, "tests", False), emit_manifest=args.emit_manifest,
              series=getattr(args, "series", None))
    try:
        # The runner writes its own progress to stdout, which would corrupt the neutral format on the way to
        # a consumer (`dev07-5-3`). Its chatter goes to stderr; stdout carries only the board.
        boarded = board(ask, say=say, chatter=sys.stderr)
    except CannotBoard as bad:
        print(f"{bad}", file=sys.stderr)
        return EXIT_CANNOT_BOARD

    if ask.series and getattr(args, "push", False):
        say(_push_series(Path(ask.series), getattr(args, "enrolment", None),
                         args.project if args.project is not None else "."))

    if args.json:
        print(boarded.board.to_json())
        return boarded.exit_code

    said = boardtext.guidance(boarded.board, boarded.adapter)
    if said is not None:
        print(said, file=sys.stderr)
    print(boardtext.text(boarded.board, survivors=getattr(args, "survivors", False)), end="")
    return boarded.exit_code


def _channel() -> str:
    """Which stream this install came from, if it was resolved through one (``dev00-1-1``).

    Read from a marker the installer wrote beside the binary rather than from the artifact, because
    the channel is a property of the install: one build can be named by both channels at once, so
    the version cannot tell an adopter — or a defect report — which stream they are following.
    Silent when there is no marker, which is what a pinned version or a checkout looks like.
    """
    try:
        marker = Path(sys.argv[0]).resolve().parent / ".plumb-install"
        channel = marker.read_text().split()[0]
    except (OSError, IndexError):
        return ""
    return "" if channel == "pinned" else f" ({channel})"


def build_parser() -> argparse.ArgumentParser:
    """``plumb <group> <command>`` — the board and friction capture. The nesting was added
    before it was needed, so that gaining a second group moved no existing command."""
    parser = argparse.ArgumentParser(prog="plumb", description="Plumb — runs your tests, says which stories they prove",
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    # `dev00-1-1`. The first thing anyone does with an unfamiliar tool is ask what it is, and until
    # this existed the answer was an argument-parsing error. It is also the only way to get the
    # version out of an artifact installed from a rolling `latest` URL, where the user never typed
    # one — which is what makes a defect report actionable and a friction record unambiguous.
    parser.add_argument("--version", action="version", version=f"plumb {__version__}{_channel()}")
    groups = parser.add_subparsers(dest="group", required=True)

    board = groups.add_parser("board", help="run the tests, report which stories they prove")
    board.add_argument("--json", action="store_true",
                       help="emit machine-readable JSON instead of the text board")
    board.add_argument("--cited", action="store_true",
                       help="list the subjects the project's tests cite, reading them without "
                            "running any (one id a line, or JSON with --json). No list and exit "
                            "2 when an adapter cannot read them: an empty list means the tests "
                            "cite nothing")
    board.add_argument("--manifest", metavar="FILE", action="append",
                       help="derive from a manifest file instead of running the tests — how a "
                            "run from another language gets a board")
    board.add_argument("--mutation", action="store_true",
                       help="also check that the tests citing a story would notice its code "
                            "being broken. Slow — minutes on a small project, longer on a real "
                            "one; it prints the cost before starting. Never fails a build")
    board.add_argument("--survivors", action="store_true",
                       help="list the mutants no test noticed, once each, after the board. Off by "
                            "default: a survivor sits in every story that scoped it, so printing "
                            "them under each one repeats the same work item many times — measured "
                            "measured at 205 distinct sites printed 2,378 times, burying the "
                            "verdicts under them")
    board.add_argument("--tests", action="store_true",
                       help="list every test the run observed and what it grounded, instead of "
                            "counting them. On a mature suite the citing tests are a small "
                            "minority, so this is off by default: the board's output should scale "
                            "with the spec, not with the suite")
    board.add_argument("--scope", metavar="NAMESPACE",
                       help="show only stories whose id begins with NAMESPACE, for a repository "
                            "carrying more than one spec. A view, never a gate: every story reads "
                            "exactly what it reads unscoped")
    board.add_argument("--emit-manifest", metavar="FILE",
                       help="write the manifest the runner produced, to inspect or replay")
    # No default here, so a board can tell "told this project" from "standing in a directory":
    # with --manifest only the first is a reason to read a plumb.toml (`dev07-3-3-ur7`).
    board.add_argument("--project", metavar="DIR", default=None,
                       help="the project to read plumb.toml from (default: this directory). With "
                            "--manifest, read only when given: that project's `specs` and "
                            "declared ids are then checked as on a run")
    board.add_argument("pytest_args", nargs="*",
                       help="passed to the runner, e.g. a path to limit collection. Put `--` "
                            "first to pass the runner its own flags: plumb board -- -k orders")
    board.add_argument(
        "--series", metavar="FILE",
        help="also append what this run changed to the history kept in FILE; only when asked, "
             "never as a side effect")
    board.add_argument(
        "--push", action="store_true",
        help="with --series, also send what the service has not been given. A failure to reach it "
             "reports and never fails the board")
    board.add_argument("--enrolment", help=ENROLMENT_HELP)
    board.set_defaults(func=cmd_board)

    init = groups.add_parser("init", help="set a project up for plumb board")
    init.add_argument("--project", metavar="DIR", default=".",
                      help="the project to write plumb.toml into (default: this directory)")
    init.set_defaults(func=cmd_init)

    prints = groups.add_parser(
        "footprint", help="what Plumb has written, where, and what losing each place would cost")
    prints.add_argument("--project", metavar="DIR", default=".",
                        help="project directory (default: .)")
    prints.set_defaults(func=cmd_footprint)

    # Optional, and nothing else in the tool reads any of it (`dev03`). Offered because of what it
    # does when it is run: opens at the spec and closes by measuring against it.
    sess = groups.add_parser(
        "session", help="open from a cursor and close by measuring the session against the spec")
    sess.add_argument("--project", metavar="DIR", default=".",
                      help="project directory (default: .)")
    loop = sess.add_subparsers(dest="command", required=True)
    loop.add_parser("start", help="what is next, whether the ground is sound, and a reading")
    closing = loop.add_parser(
        "wrap-up", help="the delta since the open, and the gate: committed, and a cursor set")
    closing.add_argument("--next", dest="next_task", metavar="TEXT",
                         help="the single next thing")
    closing.add_argument("--ref", metavar="ID",
                         help="where it is specified — a story or an open unknown")
    closing.add_argument("--context", metavar="TEXT",
                         help="the one line the next session cannot reconstruct by reading")
    sess.set_defaults(func=cmd_session)

    # Kept as a parser rather than removed, so the command that moved says where it went instead of
    # answering with argparse's "invalid choice" (`dev00-1-1-nfr2`).
    served = groups.add_parser(
        "mcp", help="serve the board to an agent over the Model Context Protocol, on stdin and "
                    "stdout — the command an agent client is configured to start")
    served.set_defaults(func=cmd_mcp)

    moved = groups.add_parser("registry", help="moved: operator-side, on the series holder's command")
    moved.add_argument("rest", nargs="*")
    moved.set_defaults(func=cmd_registry_moved)

    manifest = groups.add_parser("manifest", help="work with a manifest a run produced")
    man_sub = manifest.add_subparsers(dest="manifest_command", required=True)
    man_migrate = man_sub.add_parser(
        "migrate", help="bring a manifest written by an older schema forward, in place")
    man_migrate.add_argument("file", help="the manifest to rewrite")
    man_migrate.set_defaults(func=cmd_manifest_migrate)

    modules = groups.add_parser("modules", help="what is mounted, what it adds, and what it reaches")
    modules.set_defaults(func=cmd_modules)

    # Last, and after every core verb exists, because what the core owns is the set a module may
    # not name (`dev08-1-2-ur1`) — and that set is only complete here. A mount placed earlier would let
    # whichever module happened to load first take a name the core was about to add.
    from plumb.modules import mount

    found = mount(groups, reserved=set(groups.choices),
                  say=lambda line: print(line, file=sys.stderr))
    # Carried to the command rather than recomputed by it (`dev08-1-2-sr3`). It asked `discover` again
    # with an empty reserved set, so the listing could refuse nothing for naming a core verb and
    # printed a module as mounted — verbs, surfaces and writes — while every invocation of the
    # tool refused that same module. The trust decision is made on this list.
    modules.set_defaults(mounted=found)
    return parser


def cmd_mcp(args) -> int:
    """``dev00-1-6`` — the verbs as tools, to an agent, over the Model Context Protocol."""
    from plumb import mcp

    return mcp.main(args)


def cmd_modules(args) -> int:
    """``dev08-1-4`` — the mounted modules, their verbs, their surfaces and their reach."""
    from plumb.modules import render

    print(render(args.mounted))
    return 0


def main(argv=None) -> int:
    from plumb.streams import write_utf8

    write_utf8()
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
