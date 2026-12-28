"""The board as a person reads it: lines on a terminal, built from a `Board` and nothing else.

The text of a board used to be printed by the command as it went, a hundred and twenty lines inside the
function that also found the manifest, read the config and appended to the series. A tool wanting the same
words had to run the command and take what it printed. These are those lines as a function of a board, so the
command prints them and the agent's tool returns them, and one board has one text.
"""

from __future__ import annotations

from plumb.core.board import Board, natural_key
from plumb.core.gate import CONFIG_IGNORED, label, prose, run_conditions


def text(board: Board, *, survivors: bool = False) -> str:
    """The board as printed: every line, ending in a newline. ``survivors`` lists the mutants no test
    noticed, once each, after the verdicts."""
    out: list[str] = []
    out.append("\n══════ BOARD ══════")
    for sid, verdict in sorted(board.verdicts.items(), key=lambda kv: natural_key(kv[0])):
        depth = f"  [{' · '.join(verdict.achieved)}]" if verdict.achieved else ""
        fact = board.manifest.stories[sid].mutation
        # A score, never a word: "survived" reads as a failing grade, and a story whose tests
        # check most of what they run has not failed anything.
        # A score, and beside it the part of the shortfall that is not about the tests at all.
        # `82/185 checked · 61 never reached` and `82/185 checked` say very different things to
        # somebody deciding whether their tests are weak.
        score = f"  {fact.killed}/{fact.total} checked" if fact else ""
        if fact and fact.unreached:
            score += f" · {fact.unreached} never reached"
        elif fact and fact.unreached is None:
            # Not measured, so not a number (`dev07-2-4-ur7`): a 0 here would say every survivor
            # was reached, and the run did not look.
            score += " · never reached: not reported"
        if verdict.aspects:
            # One line per aspect and no line pretending to be the subject (`dev07-4-3-ur05`). A
            # decision's aspects close at different times, so a row summarising them would be the
            # one thing every other row on this board is not: a status nobody derived.
            out.append(f"  {'':28} {sid}{score}")
            words = board.manifest.stories[sid].lexicon
            for aspect, per in verdict.aspects.items():
                rung = f"  [{' · '.join(per.achieved)}]" if per.achieved else ""
                said = label(per, words)
                # The condition is dropped once the word already carries it — `breached` says
                # more than `unproven (evidence.failed)` and repeating the code beside it is
                # noise. Where the lexicon has no word, the code stays and the reader is not
                # left guessing why nothing was said.
                why = "" if said != per.status else (
                    f"  ({per.conditions[0]})" if per.conditions else "")
                out.append(f"  {said.upper():>28} · {aspect}{rung}{why}")
            continue
        said = label(verdict, board.manifest.stories[sid].lexicon)
        out.append(f"  {said.upper():28} {sid}{depth}{score}")
        # NOT HERE. A survivor sits in the scope of every story that reached its method, so
        # printing them under each story repeats one work item once per story — measured on a
        # measured at 205 distinct sites printed 2,378 times, in a board of 2,449 lines. That is
        # `dev07-3-2`'s defect one field over, and it was introduced by the same reasoning: *the
        # reader asked for mutation, so give them everything*. They are collected and printed
        # once, below.
    # ONCE EACH, and only when asked. The manifest carries every story's list because a consumer
    # wants them keyed by story; a person wants the work items, and the same site under nine
    # stories is one thing to go and fix.
    if survivors:
        # ONE ROW PER SITE. Keying reach into the identity split a site that one story reached and
        # another did not into two rows — the same line printed twice, once excused and once not.
        # Reach belongs to the site across the stories that scoped it: unreachable only if NONE of
        # them evaluated it, because one story reaching it makes it a real work item.
        distinct: dict[tuple, set] = {}
        anywhere: dict[tuple, bool] = {}
        for sid, story in board.manifest.stories.items():
            for one in (story.mutation.survivors if story.mutation else ()):
                key = (one.file, one.line, one.where, one.operator)
                distinct.setdefault(key, set()).add(sid)
                anywhere[key] = anywhere.get(key, False) or one.reached is not False
        if distinct:
            unreached = sum(1 for key in distinct if not anywhere[key])
            said = f"\n  {len(distinct)} surviving mutant(s) — no citing test noticed these"
            if unreached:
                said += (f"\n  {unreached} of them were never reached: no citing test evaluates "
                         "that line, so no assertion could have caught them")
            out.append(said)
            for key, stories in sorted(distinct.items()):
                file, line, where, operator = key
                # Named rather than counted: `(2 stories)` leaves the reader to work out which
                # two, and the stories are where they go to read the tests that missed it.
                named = sorted(stories, key=natural_key)
                shared = f"  ({', '.join(named[:8])}" + (
                    f" and {len(named) - 8} more)" if len(named) > 8 else ")")
                # The distinction the reader acts on. Never reached means no citing test evaluates
                # this line, so no assertion could have caught it; the rest are tests that ran the
                # code and did not check it.
                why = "" if anywhere[key] else "  — never reached"
                out.append(f"    {file}:{line}  {operator} · {where}{shared}{why}")

    for code, sids in sorted(_conditions(board).items()):
        # Nothing is silently skipped: say what could not run, what to do, and what that looks
        # like (`dev07-1-4`, `dev07-5-1`). Each part is labelled so the reader can tell the diagnosis
        # from the instruction rather than parsing one long sentence.
        condition = prose(code)
        named = ", ".join(sids[:8]) + (f" and {len(sids) - 8} more" if len(sids) > 8 else "")
        out.append(f"\n  {len(sids)} {'story' if len(sids) == 1 else 'stories'}  [{code}]  {named}")
        if condition:
            out.append(f"       what · {condition.what}")
            out.append(f"       next · {condition.next_step}")
            if condition.example:
                out.append(f"    example · {condition.example}")
    for code in run_conditions(board.manifest, board.namespaces, board.absent_adapters,
                               board.blind_adapters, declared=board.declared, ignored=board.ignored):
        # On the board itself, not only on stderr above: what a reader keeps, pastes into a
        # ticket or scrolls back to is the board, and a run-level fact that lives only in the
        # chatter is one the board still fails to state (`dev07-5-2`).
        condition = prose(code)
        out.append(f"\n  this run  [{code}]")
        if code == CONFIG_IGNORED:
            for note in board.ignored:
                out.append(f"         · {note}")
        out.append(f"       what · {condition.what}")
        out.append(f"       next · {condition.next_step}")
        out.append(f"    example · {condition.example}")
    for unlock in board.as_dict()["unlocks"]:
        # The board markets its own next step from its own output — no selling (`dev07-5-2`).
        out.append(f"\n  unlock  [{unlock['code']}]")
        out.append(f"       what · {unlock['what']}")
        out.append(f"       next · {unlock['next_step']}")
    out.append("\n  " + " · ".join(f"{k}: {v}" for k, v in sorted(board.summary().items())))
    if board.verdicts:
        # The board states its own scope, every run (`dev07-3-2`). Without it the counts above are the
        # whole message, and a reader takes them for their project rather than for the part of it
        # something happened to cite — the denominator that is not there reading as one that is.
        # Said beside the counts rather than once at adoption, because the misreading is available
        # on every run and the person at risk of it is whoever is looking now.
        out.append(f"  answering for the {len(board.verdicts)} subject(s) this run's tests cited, and "
              f"nothing else — a subject nothing cites is absent here rather than unproven, and "
              f"what is left to do lives with the project")
    out.append("═══════════════════\n")
    return "\n".join(out) + "\n"


def guidance(board: Board, adapter: str) -> str | None:
    """What to do about an empty board, or ``None`` when it is not empty.

    Printed *instead of* the nothing-cited guidance, not beside it, when the run observed nothing: telling
    someone whose runner discovered no tests to go and write a citation sends them to fix the one thing that
    is not broken.
    """
    if board.observed_nothing:
        return _nothing_observed()
    if not board.verdicts:
        return _nothing_cited(adapter)
    return None


#: What to do when a board is empty, in the spelling of whichever adapter ran. The launcher may
#: name a language; the core may not (`dev07-3-3`), which is why this lives here and not in the gate.
_FIRST_CITATION = {
    "java": '    @Proves(value = "APP-1", depth = "unit")\n    void yourTest() { ... }',
    "python": '    @pytest.mark.proves("APP-1", depth="unit")\n    def test_your_thing(): ...',
}


def _nothing_cited(adapter: str) -> str:
    """An empty board is the most likely first run, and silence reads as a broken tool rather
    than as "you have not cited anything yet"."""
    return (
        "\nNo stories are cited yet, so there is nothing to derive a board from.\n\n"
        "Cite one from a test — the id is yours, and Plumb keeps no catalog of them:\n\n"
        f"{_FIRST_CITATION.get(adapter, _FIRST_CITATION['python'])}\n\n"
        "Then say where your production code lives, in plumb.toml beside your project:\n\n"
        '    production   = ["src/myapp"]\n'
        '    entry_points = ["myapp.cli:main"]\n\n'
        "Without entry_points a story can still pass; it just cannot be checked for reaching\n"
        "the wired system, and the board says so rather than pretending otherwise.\n"
    )


def _nothing_observed() -> str:
    """The run discovered no tests, which is a broken run and not a young project.

    Deliberately says nothing about citations. The two empty boards are told apart precisely so
    that each can be answered with the thing that is actually wrong, and the older message —
    *"you have not cited anything yet"* — is the wrong answer here in the most expensive way: it
    reads as reassurance, and it sends the reader to edit a test file when the fault is in how the
    suite is being invoked (`dev07-5-2`).
    """
    return (
        "\nNo tests were observed, so there was nothing to derive a board from.\n\n"
        "This is not the same as having no citations yet — the runner found no tests at all,\n"
        "which usually means it was pointed somewhere they are not:\n\n"
        "  · run your own test command first and check it reports a non-zero count\n"
        "  · check the test path or classpath this project declares in plumb.toml\n"
        "  · if you narrowed the run yourself, check the filter still matches something\n\n"
        "An empty board from a run that observed nothing looks exactly like a correct first\n"
        "run, which is why this says so rather than leaving you to notice.\n"
    )


def _conditions(board) -> dict[str, list[str]]:
    """Each condition, and the subjects it is about (`dev07-5-2-ur12`)."""
    about: dict[str, list[str]] = {}
    for sid, verdict in sorted(board.verdicts.items()):
        for code in verdict.conditions:
            about.setdefault(code, []).append(sid)
    return about
