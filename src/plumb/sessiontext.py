"""What the two session commands say, from the values :mod:`plumb.sessions` returns.

Each function takes values and returns the text, ending in a newline where it ends a line; the command prints it.
Nothing here does any work or reads anything, so every sentence a session says is tried without running one.
"""

from __future__ import annotations

import textwrap

from plumb import sessions

INDENT = " " * 12


def cursor(place: sessions.Place) -> str:
    """What the last session left, or both reasons there is nothing (`dev03-1`)."""
    out = [f"  cursor    {place.config.cursor}"]
    if place.cursor is None:
        out += [f"{INDENT}none — either this is the first session, or the last one did not wrap.",
                f"{INDENT}Not reconstructed from the log: which of the two it is is not something",
                f"{INDENT}the repository can be read to find out."]
        return "\n".join(out) + "\n"
    out.append(f"  next      {place.cursor.get('NEXT_TASK') or '(unset)'}")
    out.append(f"  ref       {place.cursor.get('REF') or '(unset)'}")
    out += [f"{INDENT}{line}" for line in textwrap.wrap(place.cursor.get("CONTEXT"), 76)]
    return "\n".join(out) + "\n"


def started(opened: sessions.Opened) -> str:
    """The ground, the board, the history and the targets, and how to finish."""
    reading, out = opened.reading, []
    out.append(f"  ground    {'clean' if not opened.unclean else 'UNCOMMITTED in ' + ', '.join(opened.unclean)}")
    if opened.unclean:
        out.append(f"{INDENT}the last session did not wrap, so the cursor may not describe what is here")
    out.append(f"  board     {reading.total - reading.proven} unproven of {reading.total}")
    if opened.history is not None:
        out.append(f"  history   {opened.history.series} · {opened.history.transitions} transition(s) recorded")
        for row in opened.history.moved:
            out.append(f"{INDENT}{row.subject} has moved in {row.changes} runs — today's move is not its first")
    for target in opened.targets:
        out.append(f"  target    {target.sid} is {target.status}"
                   + (" — already proven; check the cursor is current" if target.proven else ""))
    out.append("")
    out.append("When you are done:  plumb session wrap-up --next '…' --ref … --context '…'")
    return "\n".join(out) + "\n"


def refused(reasons) -> str:
    """The gate's refusal. Says explicitly that nothing was written, because the previous order made the opposite
    true and a reader who learned it there would go looking for what to undo."""
    out = ["plumb: not wrapped —", *(f"  · {reason}" for reason in reasons),
           "", "  nothing was written and no reading was taken — fix the above and run the same command again."]
    return "\n".join(out) + "\n"


def closed(done: sessions.Closed) -> str:
    """The board, the delta, the history, the cursor, and what to commit."""
    reading, out = done.reading, []
    out.append(f"  board     {reading.total - reading.proven} unproven of {reading.total}")
    if done.before is None:
        out.append(f"{INDENT}no opening reading — this session's delta cannot be computed.")
        out.append(f"{INDENT}Differencing against something older would report a number this run does not support.")
    else:
        delta = done.delta
        sign = f"+{delta.moved}" if delta.moved >= 0 else str(delta.moved)
        out.append(f"  session   {sign} proven since {done.before.when}")
        out += [f"{INDENT}+ {sid}" for sid in delta.became]
        # Reported exactly as readily as a gain: a proof that later fails un-proves its story, and a loop that
        # made the honest end of a hard day expensive is one people route around (`dev07-4-3`, `dev10-2`).
        out += [f"{INDENT}- {sid} is no longer proven" for sid in delta.lost]
    if done.recorded is not None:
        if done.recorded.count is None:
            out.append(f"  history   appended → {done.recorded.series} (no opening reading, so this "
                       f"session's transitions are not counted)")
        else:
            out.append(f"  history   {done.recorded.count} transition(s) recorded this session → {done.recorded.series}")
    out.append(f"  cursor    set → {done.cursor.get('REF')}")
    out.append("")
    if done.wrote:
        # What this command cannot require committed is what it just wrote, so it is named as the last step
        # rather than left for the next close to refuse (`dev10-1`).
        out.append(f"OK — commit {', '.join(done.wrote)}; the next session runs: plumb session start")
    else:
        out.append("OK — the next session runs: plumb session start")
    return "\n".join(out) + "\n"
