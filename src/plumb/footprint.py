"""Everything this tool writes, and which of it is worth taking away (``dev00-1-4``).

The question this answers is *what do I back up, and what may I safely lose* — which nobody could
answer before, because the answer was spread across five modules and a reader had to find each
default by reading source. That is the shape of every inventory that goes stale: a list somebody
maintains beside the thing it describes.

So the list is **here, beside the code that writes**, and the documentation is a view of it rather
than a second copy (``dev00-1-4``). What each entry carries is not a path but a *disposition* — whether
it can be rebuilt, whether the repository already has it, whether it belongs to this project alone,
and whether it carries a credential — because those are the four facts anybody deciding what to
protect needs, and none of them is derivable from a filename.

Each states what the entry **is**, never what to do about it (``dev00-1-4-nfr3``). *Must never leave the
machine* was one of them, and it instructed a reader whose threat model, infrastructure and
obligations this tool cannot see.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Wrote:
    """One place the tool writes, and what losing it would cost."""

    where: str
    what: str
    #: ``False`` where it rebuilds itself from something else that survived. A cache and a derived
    #: key are both disposable for the same reason, and neither belongs in an archive.
    keep: bool
    #: In the project's own tree, which means the project's version control already carries it and
    #: an archive that took it again would be keeping a second copy of a thing git holds better.
    in_repo: bool = False
    #: Not this project's alone. One enrolment serves every repository that pushes to one holder,
    #: so restoring it *for* a project silently rebinds a credential that was never that project's.
    shared: bool = False
    #: Carries a credential (``dev00-1-4-ur2``). What follows from that is the reader's: their threat
    #: model, their infrastructure and their obligations are not things this tool can see, so it
    #: names what the file is and stops (``dev00-1-4-nfr3``).
    secret: bool = False
    #: Nothing else holds this. **Stated, never derived** (``dev00-1-4-ur3``): a series lives inside the
    #: project and is commonly git-ignored, so deciding by location marks everything in the tree as
    #: carried and drops the one file most worth naming. Irreplaceability is a property of the
    #: artifact — a run that was not recorded cannot be recovered from a later one — and not of
    #: which directory it landed in.
    irreplaceable: bool = False


def _home(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / fallback)


def user_level(run_cache: Path | None = None) -> tuple[Wrote, ...]:
    """What the tool writes outside any project — the half a repository does not carry.

    ``run_cache`` is one project's own directory under the cache, named where it is known: "keyed by
    its path" without the path sent a reader to work the key out by hand (``dev00-1-4-ur4``).
    """
    this_project = f" This project's is {run_cache}." if run_cache else ""
    config = _home("XDG_CONFIG_HOME", ".config") / "plumb"
    return (
        Wrote(str(config / "enrolment.json"),
              "the enrolment `plumb account redeem` writes, or one an operator placed — the file form, which carries a credential",
              keep=True, shared=True, secret=True),
        # **The support store is not here.** The capability left the core in the release that gave
        # the name up (`dev08-1-5`), and this list is what THIS tool writes. What a retired capability
        # left behind stays exactly where it is (`dev08-1-5-ur4`) and is the adopter's to keep or
        # delete; the module that took the name writes nothing at all, because a client that
        # reaches a service has nothing to hold.
        Wrote(str(_home("XDG_STATE_HOME", ".local/state") / "plumb"),
              "the opening reading of a session, keyed by project path. Scratch: a session that "
              "loses it is told its delta cannot be computed, and nothing else changes",
              keep=False),
        Wrote(str(_home("XDG_CACHE_HOME", ".cache") / "plumb"),
              "a per-version cache the tool rebuilds when it is missing, and under `runs/` each "
              "project's runs, keyed by its path — a directory of one run's input and output "
              "for each of the last few, so two runs at once never share one." + this_project, keep=False),
    )


def in_project(config, project: Path = Path(".")) -> tuple[Wrote, ...]:
    """What the tool writes inside one project, given what that project declared."""
    from plumb.config import CONFIG_NAME
    from plumb.core import series

    found = [
        Wrote(CONFIG_NAME, "your declaration — the whole of what `plumb init` may write",
              keep=True, in_repo=True),
    ]
    if config.cursor:
        found.append(Wrote(config.cursor, "the handoff between two sessions",
                           keep=True, in_repo=True))
    if config.series:
        found.append(Wrote(config.series,
                           "the history: every transition, losslessly — a run that is not "
                           "recorded cannot be recovered from a later one",
                           keep=True, in_repo=True, irreplaceable=True))
        # Kept with the series it describes. A lost mark loses no record, but it is not free: the
        # next push re-sends everything, and a holder appends what it is sent, so the repeat
        # over-counts `changes` there until compaction folds it away.
        found.append(Wrote(str(series.sent_mark(Path(config.series))),
                           "how far that history has been transmitted. Keep it wherever the "
                           "series is kept: losing it re-sends what already arrived, and the "
                           "holder stores the repeat", keep=True, in_repo=True))
    return tuple(found)


def from_modules() -> tuple[Wrote, ...]:
    """What mounted modules declare they write (``dev08-1-2-ur2``, ``dev00-1-5-ur5``).

    Imported lazily because `modules` reads this module for the entry type, and a footprint that
    could not be built without discovering modules would make the core's own answer depend on what
    happened to be installed.

    A module that declares nothing contributes nothing; there is no entry saying so, because a
    module with no state is the ordinary case rather than a finding. A module the core **refused**
    contributes nothing either — what it said about itself was not accepted, and printing it here
    would put unchecked text in the one list somebody protects a machine from.

    ``reserved`` is empty because a verb collision is the CLI's question and not this one: a module
    refused a name still wrote what it wrote, and an inventory that dropped it would be wrong about
    the disk.
    """
    from plumb.modules import discover

    return tuple(wrote for module in discover(reserved=set())
                 if module.declaration and not module.refused
                 for wrote in module.declaration.writes)


def everything(config, project: Path = Path(".")) -> tuple[Wrote, ...]:
    """Everything the **core** writes. Modules are not in it: `from_modules()` is composed beside
    this one, where it can be named as theirs, so a core answer never varies with what is installed.
    """
    return in_project(config, project) + user_level()
