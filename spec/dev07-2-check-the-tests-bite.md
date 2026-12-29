# dev07-2 · check the tests bite

**Last updated** 2026-12-28 v8

A sub-flow of [dev07 · run plumb](dev07-run-plumb.md). Entered when the project asks for
mutation, carrying the trace, the annotations and the story. Exits to
`dev07-3 · collect what the run did`, carrying a score per story — or nothing at all, which is
an answer and never a zero.

```mermaid
flowchart TD
    IN([<b>START</b> · mutation asked for, and a story's<br/>tests already green]):::terminal

    SCOPE[<b>dev07-2-1</b> · scope to the code the tests drove under an entry point]:::process
    PRICE[<b>dev07-2-2</b> · price the pass before it runs]:::process
    RUN[<b>dev07-2-3</b> · run every citing test against each mutant]:::process
    SCORE[<b>dev07-2-4</b> · report the score on the story]:::process

    NONE([<b>END</b> · nothing measured,<br/>and nothing reported as zero]):::good
    OUT([<b>END</b> · a score somebody can act on]):::good

    IN --> SCOPE --> PRICE
    PRICE -->|"nothing to mutate"| NONE
    PRICE -->|"priced, and the price is said first"| RUN
    RUN --> SCORE --> OUT

    classDef terminal fill:#eef0ee,stroke:#52514e,color:#0b0b0b;
    classDef process fill:#e9eef5,stroke:#2a78d6,color:#0b0b0b;
    classDef good fill:#e2f2e2,stroke:#0ca30c,color:#0b0b0b;
```

## Nodes

### dev07-2-1 · scope to the code the tests drove under an entry point

> **As a developer reading a mutation score I want it to be about the code this story's tests
> actually wired, so that the number distinguishes my stories.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev07-2-1-inf1 | In | `trace.executed_under_entry` | yes | parent |
| dev07-2-1-inf2 | In | `story.id` | yes | parent |
| dev07-2-1-inf3 | In | `annotation` | yes | parent |
| dev07-2-1-inf4 | In | `adapter.production` | yes | authored |
| dev07-2-1-inf8 | In | `adapter.sources` | optional | authored |
| dev07-2-1-inf6 | Out | `mutation_plan` — the story, its passing tests, its targets, its mutant count | yes | derived |
| dev07-2-1-inf7 | Out | `mutation_plan.mutants` | yes | derived |

#### User Requirements
  * dev07-2-1-ur1 - only code the story's tests drove under a declared entry point is mutated,
    never the whole call tree
  * dev07-2-1-ur2 - the scope is the union over every citing test, named as a trace names a
    frame
  * dev07-2-1-ur3 - only the story's passing citing tests enter the plan
  * dev07-2-1-ur4 - a frame the declared source roots cannot place in source is not a target — a
    project that declares nothing gets no mutants, never a guess
  * dev07-2-1-ur5 - the plan runs only with both tests and mutants in it; otherwise the pass
    reports nothing at all, because a score out of zero reads like an answer

#### System Requirements
  * dev07-2-1-sr1 - the scope is recomputed from the trace every run; no story-to-code map is
    written down
  * dev07-2-1-sr2 - targets are placed in the declared source roots, which are declared apart from
    production because mutation changes source, and a compiled language does not run its source

#### Non-Functional Requirements

#### Unknowns
  * dev07-2-1-u1 - narrowing further to only what changed needs a definite diff, and the
    mechanism is the adapter's to fix


---

### dev07-2-2 · price the pass before it runs

> **As a developer about to start this I want the price before I pay it, so that deciding whether
> it is worth an hour is a decision I can make.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev07-2-2-inf1 | In | `mutation_plan.mutants` | yes | dev07-2-1 |
| dev07-2-2-inf2 | In | `citation.elapsed` | optional | parent |
| dev07-2-2-inf3 | Out | `mutation_cost` | yes | derived |

#### User Requirements
  * dev07-2-2-ur1 - the price is reported before any mutant runs
  * dev07-2-2-ur2 - the price is per story, so a caller picks a subject they can afford
  * dev07-2-2-ur3 - the price is a floor and says so, and is revised from the first completed
    mutant — while stopping is still free
  * dev07-2-2-ur4 - the price is followed by what the run does to the working tree, said while
    stopping is still free: a run that writes a mutant into the source tells the person not to
    commit, check out or edit it until the run ends, and that stopping it puts it back; a run that
    never writes to the source tells the person it is not touched

#### System Requirements
  * dev07-2-2-sr1 - the count comes from one parse, never from generating the mutants
  * dev07-2-2-sr2 - the dominant term is what the story's citing tests cost earlier in this same
    run — measured moments before, never assumed
  * dev07-2-2-sr3 - the count is of distinct mutants: one that several stories scope is counted
    once, because it is run once (`dev07-2-3-sr11`). A run's price is therefore not the sum of its
    stories' prices, and each story's own price is still what it would cost alone — a floor that
    exceeds the work is a number that talks a person out of a run they could afford

#### Non-Functional Requirements

#### Unknowns


---

### dev07-2-3 · run every citing test against each mutant

> **As a developer whose story has four tests I want all four run against a mutant, so that
> *unnoticed* means no test of this story caught it.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev07-2-3-inf1 | In | `mutation_plan` | yes | dev07-2-1 |
| dev07-2-3-inf2 | In | `mutation_operator` | yes | authored |
| dev07-2-3-inf3 | Out | `mutant.noticed` | yes | observed |
| dev07-2-3-inf4 | Out | `parked_original` | optional | derived |

#### User Requirements
  * dev07-2-3-ur1 - every test citing the story runs against each mutant
  * dev07-2-3-ur2 - a run that does not finish inside its bound counts as killed — tests that
    never complete against broken code are the opposite of passing over it unmoved
  * dev07-2-3-ur3 - the original is parked before the mutant goes down and restored before the
    next run's tests, and a recovery names the source it restored
  * dev07-2-3-ur4 - a run its user interrupts stops the process that is mutating, puts the parked
    original back before the run ends, and names the file it put back, so the next thing they do
    — a commit, a checkout, a board — starts from their own source and not from a mutant
  * dev07-2-3-ur5 - a story's score is what it would be were it the only story in the run: a
    mutant several stories scope is faced by this story's own citing tests, and nothing another
    story's tests do to it — pass, fail or hang — is counted for this one

#### System Requirements
  * dev07-2-3-sr01 - exactly one site changes per mutant, enumerated from a fresh parse each
    time, so a survivor means one difference
  * dev07-2-3-sr02 - a mutation that changes nothing is never generated: a comparison flips to
    its negation, a return swaps for a different value
  * dev07-2-3-sr03 - the mutants are the adapter's own — no third-party engine, no version matrix
  * dev07-2-3-sr04 - mutation edits the real source in place, which is what lets the tests run
    against the project as it is — its own imports, plugins and configuration
  * dev07-2-3-sr05 - each mutant is loaded the way the project would load it, with nothing held
    over from the mutant before
  * dev07-2-3-sr06 - a mutant the project cannot build is neither killed nor survived: no test ran,
    so none could notice it, and counting it as unnoticed would hand the reader a survivor with
    nothing to assert against. It is left out of the story's total and out of its survivors, and
    the run says how many it left out. Decided from the build of the mutant itself, not from which
    operator or which construct produced it, so the next construct that cannot be built is
    covered too
  * dev07-2-3-sr07 - while a mutation run holds a project's source, no other run of that project
    starts: it says which run holds it and since when, and derives no board, because a board
    measured over a mutant is the silent failure this chapter exists to prevent
  * dev07-2-3-sr08 - a parked original is put back only when the run that parked it has ended: a
    run in progress is never recovered from under itself, and a run that has gone is never
    waited on, so a crashed run cannot wedge the project it died in
  * dev07-2-3-sr09 - a branch whose guard declares a pattern binding for its body is mutated by
    making the guard never match, in a form that keeps the binding in scope, because negating it
    takes the binding out of scope and the mutant cannot be built (`dev07-2-3-sr06`): the branch
    that is the dispatch of an event-driven class is then tested for the loss of its body, as any
    other branch is for the loss of its condition
  * dev07-2-3-sr10 - the parked original is the file's own bytes and is restored byte for byte,
    whatever its encoding and whatever the machine's default charset, so a recovery after a killed
    run never rewrites an adopter's source
  * dev07-2-3-sr11 - a mutant that more than one story scopes is built and run once, against
    every test citing any of those stories, and each story is read back from the results of its
    own citing tests alone — not built and run once per story to learn the same thing about the
    same bytes, and not run to a single answer that cannot be taken apart again
  * dev07-2-3-sr12 - a run that does not finish inside its bound counts as killed for the tests
    that had not finished, and for no others: a test that finished keeps its own result, and a
    test that had not started is run again without the one that hung. A hang in one story's test is therefore
    never a kill handed to another story (`dev07-2-3-ur5`), and a story whose tests all pass
    still survives a mutant that a neighbour's test hangs on

#### Non-Functional Requirements
  * dev07-2-3-nfr1 - off by default because a mutant costs a test run and a project has
    thousands; the check finds defects a fully green suite has signed off

#### Unknowns
  * dev07-2-3-u1 - where the operator set should stop is a cost and catch tradeoff, and is not
    fixed
  * dev07-2-3-u2 - while the pass runs, the file on disk is a mutant, and every other reader of
    the tree — a commit, a CI checkout, an editor — sees it, and what closes that window is
    unsettled
  * dev07-2-3-u3 - whether two plain boards of one project run side by side or one waits is open;
    `dev07-3-2-sr3` fixes only that neither reads the other's facts


---

### dev07-2-4 · report the score on the story

> **As a developer reading the result I want a proportion rather than a word, so that a story
> checked three ways out of forty reads apart from one checked thirty-nine.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev07-2-4-inf1 | In | `mutant.noticed` | yes | dev07-2-3 |
| dev07-2-4-inf2 | In | `mutation_plan.mutants` | yes | dev07-2-1 |
| dev07-2-4-inf3 | Out | `story.mutation` | yes | derived |
| dev07-2-4-inf4 | Out | `story.mutation.survivors` | optional | derived |
| dev07-2-4-inf5 | Out | `story.mutation.survived` | yes | derived |

#### User Requirements
  * dev07-2-4-ur1 - the score is killed out of total, on the story, because the mutant faced
    every citing test
  * dev07-2-4-ur2 - a story that drove nothing wired reports nothing at all, never a zero
  * dev07-2-4-ur3 - each survivor is named — what was changed, and where in the source — because
    the reader's next move differs per survivor
  * dev07-2-4-ur4 - a survivor no test reached is said apart from one no test noticed
  * dev07-2-4-ur5 - a shortfall is a candidate for triage and never a failure; whether one
    blocks is the opting team's policy, never the core's
  * dev07-2-4-ur6 - a survivor cannot move a story's status — the gate is the wiring fact, and
    mutation sits beside it
  * dev07-2-4-ur7 - a count nobody measured is reported as not reported, never as 0: where the run
    did not say whether a survivor was reached, how many went unreached is not reported, because a
    0 there claims every survivor was reached
  * dev07-2-4-ur8 - the total is the mutants that were run: one the project could not build is in
    no story's total, and a story left with none reports nothing, as `dev07-2-4-ur2` says, never a
    zero

#### System Requirements
  * dev07-2-4-sr1 - the proportion is checked at the manifest's edge: more killed than run is
    corrupt, never stricter; more names than shortfall is refused, and fewer is degradation, with
    the count read over the names

#### Non-Functional Requirements

#### Unknowns
  * dev07-2-4-u1 - an equivalent mutant is killed by nothing and cannot be told from a real
    survivor, which is why the score stays advisory


## Glossary

| Term | Meaning |
|---|---|
| Mutant | A small mechanical change to the story's wired code — flip a comparison, negate a branch, swap a return — one site at a time. |
| Killed / unnoticed | Killed if any citing test fails against it; unnoticed if every one passes. A run that never finishes counts as killed. |
| Unbuildable mutant | A mutant whose source the project's compiler refuses, such as a negated condition that was the only place a pattern binding was declared. Not run, so not killed and not survived (`dev07-2-3-sr06`). |
| Equivalent mutant | Semantically identical to the original; nothing can kill it, so its survival is a false positive. |
| Run in progress | A run that has started and not ended, on this machine — told apart from one that died by the run being alive, never by the file it left. |
| Parked original | The pre-mutation bytes of a file, kept beside the project while a mutant stands in for it; what an interrupted run recovers from. |
| Mutation scope | The qualified names a story's tests were seen to run under an entry point — what gets mutated, and nothing wider. |

---
