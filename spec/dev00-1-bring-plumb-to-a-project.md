# dev00-1 · bring plumb to a project

**Last updated** 2026-12-26 v19

What a team does to get plumb, point it at their project, and keep the install accounted for —
without ever reading plumb's repository. Exits to [A developer's workflow](developer-day.md),
handing over the project's declaration the workflow runs on. The channel, artifact and release
statement it consumes are produced by whoever publishes the tool, and arrive here already made.

```mermaid
flowchart TD
    IN([<b>START</b> · a project with tests that cite<br/>something, and no tool yet]):::terminal

    INST[<b>dev00-1-1</b> · install the tool from a channel]:::process
    DECL[<b>dev00-1-2</b> · declare the project to it]:::process
    NEXT[<b>dev00-1-3</b> · take the named next step]:::process
    AGENTQ{is an agent doing<br/>the work?}:::question
    AGENT[<b>dev00-1-6</b> · connect an agent to it]:::process
    SEAM[<b>dev00-1-7</b> · seam between MCP and CLI interfaces]:::process

    OUT([<b>END</b> · the project declared, and the next<br/>command named — the developer's workflow begins]):::good

    LATER([<b>START</b> · later — the install needs upgrading,<br/>moving, removing, or extending]):::terminal
    WHICHQ{extend, or account for<br/>what is written?}:::question
    MAINT[<b>dev00-1-4</b> · account for what the tool wrote]:::process
    MODADD[<b>dev00-1-5</b> · add a module]:::process
    DONE([<b>END</b> · upgraded on its own stream, moved whole,<br/>or gone — with what was left named]):::good
    GREW([<b>END</b> · the one CLI grew a verb, and the<br/>footprint says what the module writes]):::good

    IN --> INST --> DECL --> AGENTQ
    AGENTQ -->|yes| AGENT --> SEAM --> NEXT
    AGENTQ -->|no| NEXT
    NEXT --> OUT
    LATER --> WHICHQ
    WHICHQ -->|account| MAINT --> DONE
    WHICHQ -->|extend| MODADD --> GREW

    classDef terminal fill:#eef0ee,stroke:#52514e,color:#0b0b0b;
    classDef process fill:#e9eef5,stroke:#2a78d6,color:#0b0b0b;
    classDef question fill:#fdf3d8,stroke:#b8860b,color:#0b0b0b;
    classDef good fill:#e2f2e2,stroke:#0ca30c,color:#0b0b0b;
```

## Nodes

### dev00-1-1 · install the tool from a channel

> **As a team with no access to plumb's repository I want to install it anyway, so that the
> tool's claims are true for people who are not already inside it.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-1-inf1 | In | `channel` | yes | authored |
| dev00-1-1-inf2 | In | `artifact` | yes | authored |
| dev00-1-1-inf3 | Out | `install` | yes | derived |
| dev00-1-1-inf4 | Out | `install.channel` | yes | observed |
| dev00-1-1-inf5 | Out | `annotation_artifact` | yes | generated |

#### User Requirements
  * dev00-1-1-ur01 - installing runs from a built artifact, and never requires reading, cloning or
    reaching plumb's source
  * dev00-1-1-ur08 - an adopter installs nothing beyond the tool's own runtime and what their
    project already builds with; an adapter for another language asks nothing of them
  * dev00-1-1-ur03 - which verification ran is said; one is skipped only when the adopter asks for that
    by name, and an emptied key fingerprint is refused by name rather than replaced
  * dev00-1-1-ur04 - a contradiction — a verified signature and no signature at once — is refused
    rather than resolved
  * dev00-1-1-ur05 - the installed artifact names the version it was built as, out of itself
  * dev00-1-1-ur06 - the channel is a property of the install, written down when it is resolved
  * dev00-1-1-ur07 - when the tool cannot supply machinery it ships, it refuses first, names its own
    install as the fault, and says how to repair it
  * dev00-1-1-ur10 - an adapter not yet recommended reaches only an adopter who asked for
    candidates, and every board it contributes to says how far along it is and what it does not
    observe yet

#### System Requirements
  * dev00-1-1-sr1 - the citation vocabulary ships as its own artifact — minimal, dependency-free,
    stable across releases
  * dev00-1-1-sr2 - an install that stops part-way leaves nothing of its download behind
  * dev00-1-1-sr3 - every shipped document is reachable from one index and leads with what the
    reader gets
  * dev00-1-1-sr4 - every adapter ships built, so the toolchain that builds it is the publisher's
    and never the adopter's, and only the adapter a project declares is ever loaded
  * dev00-1-1-sr5 - an adapter published beside the artifact is fetched by the first run that
    declares it, for the running platform alone, verified as the artifact is, and lands whole or
    not at all
  * dev00-1-1-sr6 - a platform the release publishes no adapter for is refused as not built yet,
    naming the platforms it is built for
  * dev00-1-1-sr7 - an adapter not yet recommended is published beside candidate releases alone; a
    stable install that declares it is refused naming the channel that carries it and what that
    channel promises, rather than as not built
  * dev00-1-1-sr8 - each adapter declares its maturity and what it does not observe yet, and the
    board, read by a person or as JSON, carries both for every run that adapter made

#### Non-Functional Requirements
  * dev00-1-1-nfr1 - the checksum runs always and the signature runs when it can; silence about not
    checking is worse
  * dev00-1-1-nfr2 - every command the install offers is the adopter's to perform

#### Unknowns
  * dev00-1-1-u1 - how the tool is present for a build nobody installed it on — CI that provisions
    from nothing — is undecided


---

### dev00-1-2 · declare the project to it

> **As a team adopting plumb I want adopting to write exactly one file into my repository, so that
> adopting a verifier is not adopting somebody's workflow.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-2-inf1 | In | `install` | yes | dev00-1-1 |
| dev00-1-2-inf2 | In | `detection` | yes | observed |
| dev00-1-2-inf3 | Out | `config` | yes | generated |
| dev00-1-2-inf4 | Out | `adoption.written` | yes | derived |
| dev00-1-2-inf5 | Out | `adoption.kept` | yes | derived |

#### User Requirements
  * dev00-1-2-ur1 - one project declaration and one command, whatever the project is written in
  * dev00-1-2-ur2 - adopting writes the project's declaration and nothing else
  * dev00-1-2-ur3 - what is missing is written, what is there is kept, and the run reports both
  * dev00-1-2-ur4 - a file the tool wrote once belongs to the project the moment it lands
  * dev00-1-2-ur5 - the project's declaration carries the version that wrote it
  * dev00-1-2-ur6 - a setting the run cannot use where it is written — a key filed under the wrong
    section, an address, a declaration left in a file no longer read — is named on the board and
    the run carries on; only a declaration that cannot be read at all leaves no board

#### System Requirements
  * dev00-1-2-sr1 - every adapter is handed values already resolved and reads no configuration format
    of its own
  * dev00-1-2-sr2 - a declaration that cannot be read names the line the reader stopped at, and where
    that line holds a backslash inside a double-quoted string — a Windows path, which TOML reads as
    an escape — says to write the path with forward slashes or in single quotes

#### Non-Functional Requirements

#### Unknowns
  * dev00-1-2-u1 - whether a project authoring a spec is any of this tool's business is undecided;
    nothing blocks a project that keeps none


---

### dev00-1-3 · take the named next step

> **As an adopter with a config file and no idea what to do with it I want the concrete next
> command, so that I can continue on my own.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-3-inf1 | In | `adoption.written` | yes | dev00-1-2 |
| dev00-1-3-inf2 | Out | `next_step` | yes | derived |

#### User Requirements
  * dev00-1-3-ur1 - the last thing an adopter is told is the concrete next action, in commands
  * dev00-1-3-ur2 - the next step teaches no method

#### System Requirements

#### Non-Functional Requirements

#### Unknowns
  * dev00-1-3-u1 - what a citing test is when the artifact is a decision — a document, not code —
    is undecided


---

### dev00-1-4 · account for what the tool wrote

> **As an adopter deciding what to back up, carry or delete I want the tool to hold that list,
> so that answering it never means reading somebody's source.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-4-inf1 | In | `install.channel` | yes | observed |
| dev00-1-4-inf2 | In | `footprint_entry` | yes | generated |
| dev00-1-4-inf3 | In | `release_statement` | optional | authored |
| dev00-1-4-inf4 | Out | `footprint` | yes | derived |

#### User Requirements
  * dev00-1-4-ur1 - an upgrade stays on the stream the install was on, decided against the statement
    of what changed
  * dev00-1-4-ur2 - every footprint entry carries a disposition: rebuilds itself, the repository has it,
    this project's alone, or carries a credential
  * dev00-1-4-ur3 - the list names which entries nothing else holds, so somebody can decide what to
    protect without reading the source
  * dev00-1-4-ur4 - each entry says whether it is on this machine now, and an entry kept per project
    names this project's own path, so the list describes this machine rather than the manual

#### System Requirements
  * dev00-1-4-sr1 - the footprint the tool reports and the one its documentation shows are one list,
    never two kept in step

#### Non-Functional Requirements
  * dev00-1-4-nfr1 - the tool lists what it wrote and never archives, copies or deletes it on the
    adopter's behalf
  * dev00-1-4-nfr2 - into the repository the tool writes only the project's declaration, the session
    cursor and, where the project keeps one, a series
  * dev00-1-4-nfr3 - a disposition states what an entry is and never what to do about it; what follows
    from it is the adopter's to judge

#### Unknowns
  * dev00-1-4-u1 - whether the list should be emitted in a form another tool consumes rather than read
    by a person is undecided; the answer decides whether *point your backup at these* is a
    sentence or an integration


### dev00-1-5 · add a module

> **As an adopter whose team needs a capability plumb lacks I want to install a module by the
> ordinary package gesture, so that the one CLI grows the verb and nothing else changes.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-5-inf1 | In | `install` | yes | observed |
| dev00-1-5-inf2 | In | `module_artifact` | yes | authored |
| dev00-1-5-inf3 | Out | `mounted_verbs` | yes | derived |
| dev00-1-5-inf4 | Out | `footprint_entry` | optional | generated |

#### User Requirements
  * dev00-1-5-ur1 - the module's verbs appear in the one CLI, and the tool lists every mounted module
    and its version
  * dev00-1-5-ur2 - a module that fails to import is named as an install fault, never silently absent
  * dev00-1-5-ur3 - a module the mount refuses, on the grounds in dev08-1-2-ur1 and dev08-1-2-ur5, is named
    whenever its verb is invoked and is never silently absent
  * dev00-1-5-ur4 - a module speaking a surface version the core does not is refused by name, with
    what the core speaks
  * dev00-1-5-ur5 - the module's declared footprint joins the tool's
  * dev00-1-5-ur6 - a module reaches an adopter carried inside the artifact they installed or installed
    separately beside it, and both mount by the module's declaration; what enables one is the name
    its package registers and never where its code came from

#### System Requirements
  * dev00-1-5-sr1 - installing a module is the whole of enabling it: the tool mounts what the installed
    package declares (dev08-1-4-ur1), and there is no second switch
  * dev00-1-5-sr2 - an artifact that carries a module carries what discovery reads, so a channel that
    delivers the tool delivers its modules mounted

#### Non-Functional Requirements
  * dev00-1-5-nfr1 - installing a module is the trust decision, made on the verbs, writes and reach its
    declaration states (dev08-1-2)
  * dev00-1-5-nfr2 - the core's own gates run with no modules mounted

#### Unknowns
  * dev00-1-5-u1 - whether an adopter should be able to tell a module carried in the artifact from one
    installed beside it is undecided; *where did this come from* is the first question anybody
    asks when one needs replacing
  * dev00-1-5-u2 - whether the tool should ever look for a newer core or module is undecided, and it is
    a decision about the guarantee rather than about convenience: a check is a network call in a tool whose promise is that it transmits nothing unless a destination is
    named. The candidates are refusing precisely and leaving the fetching to whoever packages, or
    an opt-in check as explicit as enrolment
  * dev00-1-5-u3 - where an adopter obtains a newer module is answered nowhere; the mount refuses a
    version it cannot speak and says what it speaks, which tells somebody they are stuck without
    telling them where to go

---

### dev00-1-6 · connect an agent to it

> **As a developer whose code is written by an agent, on a model I run myself or one I reach, I
> want the agent to have the tool's verbs as tools, so that it proves its work with the run and
> the verdicts I would get myself.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-6-inf1 | In | `install` | yes | dev00-1-1 |
| dev00-1-6-inf2 | In | `config` | yes | dev00-1-2 |
| dev00-1-6-inf3 | Out | `agent_connection` | yes | authored |

#### User Requirements
  * dev00-1-6-ur1 - the agent reaches the tool through the Model Context Protocol, the open standard
    agent clients speak, so no client and no model vendor is preferred or named, and a model run
    locally is served as well as one reached over a network
  * dev00-1-6-ur2 - the agent's tools are the tool's own verbs: running the board is running the
    suite, as it is for a developer, and it answers what the command line answers
  * dev00-1-6-ur3 - what a tool hands back fits a small model's context: the board's summary first,
    and one story's evidence, one test or one finding when it is asked for
  * dev00-1-6-ur4 - connecting an agent installs nothing beyond the tool, and sends nothing anywhere
    the command line would not, as dev07-6-2-1-2 asks
  * dev00-1-6-ur5 - the agent is served the folder its client has open, so no path is typed to
    connect it or to call a tool, as plumb-ops' ins5-ur1 asks
  * dev00-1-6-ur6 - the server's own instructions name goldspec's gates, so an agent connected to
    either one hears of the other and checks a spec before it writes the tests that cite it

#### System Requirements
  * dev00-1-6-sr1 - the tool serves its verbs over the protocol's stdio transport, from a process the
    client starts, and opens no port
  * dev00-1-6-sr2 - the server is written on the language's standard library, so it runs on the
    tool's floor runtime and inside the artifact, as dev00-1-1-ur08 asks
  * dev00-1-6-sr3 - every result is built from what the command line prints from, so a verdict is
    derived once and an agent and a developer can never be told different things
  * dev00-1-6-sr4 - a tool that writes says what it writes in its description, as the footprint
    does (dev00-1-4)
  * dev00-1-6-sr5 - a call that cannot run is answered as a result naming why and the repair, as
    dev00-1-1-ur07 asks, never as a protocol error a model cannot read
  * dev00-1-6-sr6 - the open folder is the client's roots, asked for over the protocol: a
    handshake-era client that declares roots is sent `roots/list` when a call needs the folder,
    and asked again after it says they changed; a current-revision client that declares roots is
    asked inside the call, as that revision's multi-round-trip requests are; a client that names
    no folder is served the one the server was started in
  * dev00-1-6-sr7 - each call runs in the folder served, so a path given as an argument is read
    from there; among several roots the first holding `plumb.toml` is served, or the first when
    none holds it, and the result says which and why
  * dev00-1-6-sr8 - the board kept for `story` is kept per board and published whole:
    two boards of one project at once never overwrite each other's, `story` reads the last to
    finish and never part of one, and a board that cannot run leaves no older board to be read as
    the last (`dev07-3-2-sr3`)

#### Non-Functional Requirements
  * dev00-1-6-nfr1 - a tool costs what its command costs; the board takes as long as the suite does,
    and no second run is made to serve the agent

#### Unknowns
  * dev00-1-6-u2 - whether a client's limit on how long a tool may run fits a long suite differs
    per client and is unchecked
  * dev00-1-6-u3 - the current revision deprecates roots and keeps them for at least twelve
    months; the replacements it names are a path in an argument or in the server's configuration,
    both typed, so what serves the open folder after that window is unknown

**Decision `dev00-1-D1` — an agent's tools are the board and one story, a set a small local model
holds.** Settled against small tool-calling models under a local client: from four billion
parameters up they call both reliably, read the summary, ask for one story and act on its next line.
What bounds such a model is the context the whole loop needs, not the tools: writing a step, gating
it, building it and proving it does not fit in 8k tokens and does fit in 16k.

### dev00-1-7 · seam between MCP and CLI interfaces

> **As a developer using both MCP and CLI, I want both interfaces to call the same underlying API so that functionality is not duplicated and both interfaces can be extended for AI agent needs.**

#### Information

| Information | IO | Description | Required | Provenance |
|---|---|---|---|---|
| dev00-1-7-inf1 | In | `config` | yes | parent |
| dev00-1-7-inf2 | In | `annotation` | yes | parent |
| dev00-1-7-inf3 | In | `working_tree` | yes | parent |
| dev00-1-7-inf4 | Out | `api_interface` | yes | derived |
| dev00-1-7-inf5 | Out | `mcp_client` | yes | derived |
| dev00-1-7-inf6 | Out | `cli_client` | yes | derived |
| dev00-1-7-inf7 | Out | `shared_api` | yes | derived |

#### User Requirements
  * dev00-1-7-ur1 - a board and one story can be asked for from a shell and through an agent, and the
    answer does not depend on how it was asked

#### System Requirements
  * dev00-1-7-sr1 - `plumb board` and the `board` tool derive a board through one use case, and either
    keeps the board it ran outside the project as the last one
  * dev00-1-7-sr2 - `plumb story ID` and the `story` tool read the last board kept, run nothing and
    give the same lines; an id it does not carry is named with the ids it does, and is not a pass

#### Non-Functional Requirements
  * dev00-1-7-nfr1 - asking about a story costs no second run of the suite

#### Unknowns

---


## Glossary

| Term | Meaning |
|---|---|
| Channel | A stream naming one version — a pointer, never a copy. Stable and edge, with the promise published beside the pointer. |
| Install | The resolved fact of the tool on this machine: which version, from which stream. |
| Project's declaration | The project's declaration file — the one file adoption writes: the adapter, and where production code lives. |
| Detection | What the init run found already present, so a second run finishes rather than destroys. |
| Footprint | Everything the tool wrote on a machine, each entry with its disposition — module entries included. |
| Agent connection | The tool's verbs, served as Model Context Protocol tools to whatever agent client the developer runs, so an agent proves its work the way a developer does. |
| Annotation artifact | The kilobyte the project compiles against — the citation vocabulary, and nothing to depend on. |

---
