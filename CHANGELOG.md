# Changelog

What each release gives you, and what to change to take it.

## Unreleased — `plumb story` reads one story from the last board

`plumb story ORD-2` prints what the agent's `story` tool prints: the status, each condition with its
next step, and each citing test. It runs nothing. Every `plumb board` that runs tests now keeps its
manifest in your user cache for it, where only a board run through the `board` tool was kept before.

## Unreleased — the JVM and .NET take a request another thread or process served as the test's

The same rule, on the other two adapters. A door a test's work enters on another thread reads `grounded` and is named in
`entered_through`, where the JVM and .NET read it `dispatched` and the story stopped short of `PROVEN`. `dispatched` is what is
left: work seen leaving that arrived at no door. And a process the test starts is seen too. On the JVM, `ProcessBuilder.start`
lends the open window to the process, which is told where to put the doors it enters and, if it is a JVM, carries the agent
(through `JAVA_TOOL_OPTIONS`, so such a process prints the JVM's own `Picked up JAVA_TOOL_OPTIONS` line on its stderr). On .NET,
`Process.Start` does the same and the run sets `DOTNET_STARTUP_HOOKS` for every process it starts.

That last one fixes a failure that was not about grounding. A .NET program a test started as a shell would, with your production
code in it, died on `FileNotFoundException` for `PlumbSpec.Adapter` at the first door it reached, because the weave called
into an assembly that process could not find. It finds it now, whether or not the test went through `Process.Start`. A project
that starts its own programs from tests, on either runtime, should declare each as an entry point and expect the stories their
tests prove to read `PROVEN` for the first time.

## Unreleased — a front door entered on another thread or in another process is the test's

A test that sends a request to a server, or starts a process that runs your command, used to read as having run nothing
that mattered: the tracer follows the test's own thread, so the door being entered somewhere else was invisible. It is
credited now. A door entered by anything the run started — a thread that was already running, a process the test
started, a process that process started — while a test is running grounds that test and is named in its `entered_through`,
and only the entry is carried, so what the other side ran beyond it is not read as unreachable code the test touched.

What this asks of a project is to declare every way in. `entry_points` was always a list; a request handler is a way in
the same as `main` is, and a method is written `module:Class.method`. A server whose tests send it real requests had been
reading `UNPROVEN` because only its `main` was declared. A process that ends after the test does is credited to nobody.
This needs Python 3.12 or later on the project's own runtime, and on an older one the fact is what it was.

Plumb's own board: the seven stories that were refuted for claiming a wired depth their tests reached only through a server's
thread or a process they started no longer are, and a board takes no longer than it did.

## Unreleased — a board of a suite that runs over several processes

A project that runs its suite under `pytest-xdist` (`-n auto` in its options, or `-n 4` after `--`) now gets the board it would get
in one process. Until now the board traced the process it ran in, which under xdist ran none of the tests, so the board came out
empty, with every story unproven.

Each worker observes the tests it runs with the declaration the board was given, and sends what it saw — claims, outcomes,
grounding, entry points, edges — back to the process that makes the board, which joins them before anything is derived. This
project's own board went from 561s in one process to 190s over four, with the same 46 proven.

A worker that ends without sending what it saw fails the observation and names itself: a board made of the rest would read as
the whole of one. A project without xdist installed is run exactly as before.

## Unreleased — a Java run names the entry point a test came in through

A Java citation now says which door the test entered and whether it also ran past it, as Python and .NET citations already did.

**`entered_through`** names the entry points the test's work came in through, outermost only, in the order first used, in Java's
own spelling (`App#handleRequest`). A door reached inside another is not named, so declaring one more entry point never rewrites
the fact for a test that did not change. Work the test handed to a pool still names the door it arrived at.

**`reached_outside_entry`** is `true` when the test ran production code with no entry point's window open: before it was entered,
or after it returned. A thread the test's window started counts as inside it. Where no entry point is declared there is no window
to be outside of, and the answer is whether production ran at all. Where the agent reached none of your classes, both facts are
`null`, not reported.

- an entry point is now wrapped on every run, as it was only while `--mutation` scoped: the window has to close when the door
  returns, or code run after it would count as inside. Entry points are the few you declared.
- with an entry point declared, a production method makes one call where it made one store. A static initializer keeps the store:
  the JVM runs it once, for whichever test first loads the class, so it never counts as running outside.

## Unreleased — .NET draws the call graph and reports `inert`

A .NET run now says two things Python and Java runs already said.

**Which production member called which.** The adapter writes `edges.tsv` beside its manifest, one `caller<TAB>callee` line a
distinct pair, and the same program written in C#, Python and Java draws the same graph, built in debug and in release. A
production method the adapter probes is no longer folded into its caller by the runtime: an inlined method has no probe and no
frame, so a release build used to lose it from the trace.

**`inert` for a test that reads the artifact and runs none of it.** It read `untouched` always. A read is now seen where the
test makes it, for `File.ReadAll*`, `File.Open*`, `new FileStream(path, …)`, `new StreamReader(path)`, a type's `GetMethods`,
`GetMethod`, `GetProperties`, `GetFields`, `GetMembers`, `GetConstructors`, `GetCustomAttributes` and an assembly's `GetTypes`,
and what is read is a production assembly, its symbols, the source they name, or a type of one:

- a read made by a library the adapter did not rewrite — a loader handed a path — is not seen, and the test reads `untouched`.
- a test that reads the artifact and then drives it reads `grounded`, as it did.

## Unreleased — .NET mutation

`plumb board --mutation` now runs over a .NET project, as it does over Python and Java projects, and **it never writes to your
source and builds nothing**: a mutant changes a few instructions of the assemblies your tests already run, as the runtime
compiles them, through the engine the adapter already loads.

- needs at least one declared entry point and the CLR Instrumentation Engine, and says which is missing when it is refused.
- a story is mutated in the methods its passing tests drove through an entry point, and each mutant is run once for every story
  that shares it, with the tests that hung or were not reached named as they are for Java.
- a mutant the instructions cannot express (`!` on a string, say) is named and left out of every score, and a mutant the
  runtime did not take is an error and never a survivor.
- a debug build and a release build of the same source are both mutated; the two are different instructions.
- what an `async` method returns is mutated as a `return` is, for `Task<T>` and `ValueTask<T>`: the value does not leave by `ret`
  but by the builder's `SetResult`, and a method that returns no value, or only `null`, has none to change.

## Unreleased — Java mutation never writes to your source

Java mutation rewrote your source file in place, compiled it, ran the tests and put the file back, with a copy of the
original parked beside it. A run killed part-way left your tree mutated until the next board; `git status` going red mid-run
was how adopters noticed.

**A Java mutant is now compiled from memory into a folder of its own and run from there. Your source is not opened for
writing**, so a killed run leaves nothing to put back, and you can edit, commit or check out while it runs:

- the banner after the price now says `mutation: your source is not touched`, where it said the source was rewritten in place.
- a hang is pinned on the test that hung. One test of one story hanging against a mutant used to count as noticing it for every
  story that shared the mutant; it is now unfinished for the story that owns the test and for no other.
- a project with several test roots can be mutated. It was refused, because a mutant was compiled into one of them.

Python mutation still edits in place, as `docs/what-to-expect.md` says.

**What to change.** Nothing. Scores do not change.

## Unreleased — a Python mutant that does not compile is left out and not counted killed

Mutation of Python code wrote a mutant, ran the tests, and counted every test that failed as having noticed it. A mutant
that Python cannot compile failed to import, so every test failed with it and it was counted **killed**: a story's score
rose for a mutant no test had looked at.

**A mutant that does not compile is one the project could not build, and it is left out of the score.** It is counted
beside the others as *left out*, as a Java mutant that does not compile already was, and no test is run against it:

- a bare `return` in an `async def` that also `yield`s, made to `return True`, is a syntax error. It was a kill; it is
  now left out, and the story's `killed/total` no longer includes it.

**What to change.** Nothing. A project whose mutants all compile scores as it did.

## Unreleased — a mutant several stories share is run once

Mutation ran each story on its own. A function the tests of thirty stories drive was mutated, built and tried thirty
times, and the price announced beforehand added the thirty counts together.

**A mutant that more than one story scopes is run once, against every test citing any of those stories, and each story
is scored from its own tests alone.** A story's score is what it would be were it the only story in the run, whatever
the others' tests pass, fail or hang on:

- two stories drive `double()`; one test checks its result and the other only calls it. The mutants of `double()` are
  each run once, with both tests. The first story kills them and the second does not, as each would alone.
- a test of one story hangs against a mutant. It counts as killed for the story that owns that test and for no other: a
  test of another story that had not begun is run again, without the one that hung, and keeps its own result.
- a run stops once every story that shares the mutant has a test that failed against it, as it always stopped at the
  first failure of a lone story.

**The price counts a shared mutant once.** `mutation: 8 mutants over 2 stories — at least …` names the mutants that will
run. Where stories overlap it is smaller than the stories' own prices added together, and a story's own price is still
what it would cost alone.

**What to change.** Nothing. Scores are unchanged; a pass over stories that overlap is shorter, and the number it
announces is lower.

## Unreleased — a project folder that is not there is refused by name

Naming a folder that does not exist with `--project` ended in a `FileNotFoundError` traceback from
inside the standard library: no folder named, and nothing to say the folder was the trouble.

**A `--project` that is not a folder is refused, naming it, before anything runs.** The refusal is one
line on stderr, nothing is printed ahead of it, and the exit status is 2, as for any launch that cannot
happen:

```
plumb: /work/no-such-place is not a folder — --project names the project's folder
```

It is the same for every command that takes the option, and for a file where a folder is named:

- `plumb board --project /work/no-such-place` and `plumb board --project /work/plumb.toml`
- `plumb init --project /work/no-such-place`
- `plumb session --project /work/no-such-place start`
- `plumb session --project /work/no-such-place wrap-up --next … --ref … --context …`

Without `--project`, a command works in the folder it is run from, as before.

**What to change.** Nothing.

## 0.12.1 — an interrupted run ends everything it started, however its processes are related

An interrupted run now stops every process it started on Windows as well as elsewhere. 0.12.0 was
tagged and never published, because the Windows suite failed on the race this release closes, so
this release carries it: read its entry below as well, and 0.11.0's under it.

**An interrupted run leaves nothing behind.**

- **The run's processes are stopped as a family, not as a tree read after the interrupt.** Ctrl-C
  reaches every process the terminal has, so `dotnet test` could already be leaving when Plumb read
  the process tree to stop it, and the test host it had started was then nobody's child and was not
  found. It went on running tests against the build the next board would read. It was found on a
  Windows run that failed once and passed once on the same code.
- **On Windows each suite and mutation process Plumb starts is put in a job object.** Everything it
  goes on to start is in the job whoever its parent has since become, and the job is ended whole. It
  is set to end with Plumb, so a `plumb board` that is killed, and not only interrupted, leaves no
  test host either. Where a job cannot be had, Plumb stops the tree as it did before.
- **Elsewhere each is started in a session of its own and stopped as a group.** A process that left
  the group and is still somebody's descendant is stopped too. The one thing you may notice: the
  terminal's Ctrl-C now reaches Plumb and not the suite directly, and Plumb stops the suite, a moment
  later. A wrapper that sent its own signal to the suite's processes meets them stopped by Plumb.
- **What is not stopped.** A helper the toolchain starts and leaves running by design is the
  toolchain's, not the run's: the MSVC linker's telemetry process (`vctip.exe`), the MSBuild
  node-reuse server and the compiler server. They are reused by the next build, or end by themselves.

**What to change.** Nothing.

## 0.12.0 — every adapter says where it has got to, and Plumb runs on Windows

A long run now tells you how far it has got on all three adapters, not only Java. What a Windows
machine hands Plumb, a path or a code page, is read and answered, where it ended in a traceback.
0.11.0 was tagged and never published, so this release carries it: read its entry below as well.

**Every adapter says where a run has got to.**

- **A Python or .NET run prints its position, as a Java run already did.** While the suite runs, the
  line that said only that it was running now says how many tests are done out of how many were
  found, and how long that leaves at this pace:
  `python: suite running, 40s — 120/300 tests (40%), ~60s left at 3.0 tests/s`. The label is the
  adapter's: `python:`, `java:` or `dotnet:`. A finished suite reads `— 300/300 tests (100%),
  finished`, not a countdown to zero beside a mutation pass that goes on in the same process.
- **The position is a file you can read at any moment.** Each adapter keeps `progress.txt` beside its
  manifest, `done discovered milliseconds`, rewritten on every test, so a wrapper or a second
  terminal can read it without following the run's own output.
- **A .NET run counts its tests first.** Its runner never says how many there are, so Plumb asks it
  (`dotnet test --list-tests`) before the run starts, theory rows included. Where that fails the run
  carries on and says how many are done without a total: `dotnet: suite running, 12s — 37 tests done`.

**Plumb runs on Windows.**

- **`plumb board` piped or redirected on Windows gives you the board.** A redirected stream there is
  encoded in the legacy code page, which has no box-drawing characters, so the board's own heading
  ended the run in `UnicodeEncodeError` and a redirect to a file got nothing. Plumb now writes
  UTF-8 on both streams whatever the platform defaults to, and a character even UTF-8 cannot carry
  is replaced and never raised. **A script that reads the output on Windows reads UTF-8.**
- **What a run reads back from its children is read as UTF-8.** The adapter, the JVM and `git` were
  read in the machine's code page, so a byte that page lacks raised on a reader thread and the
  suite's own words were lost with a warning. Every such read is UTF-8, a byte that is not is
  replaced, and the Python adapter writes UTF-8 to match.
- **A Windows path in `plumb.toml` is told how to be written.** TOML reads a backslash inside double
  quotes as an escape, so a path pasted from Windows was refused with a message about escapes. The
  refusal now names the line and the two ways to write it:
  `plumb.toml is not valid TOML — … (at line 3, column 9)` then `line 3 has a backslash inside a
  double-quoted string … Write a path with forward slashes (C:/Users/me/x) or in single quotes
  ('C:\Users\me\x').` Only that cause is told; a file broken another way is not.
- **The .NET adapter is built and run on `win-x64`.** The instrumenter is published once per
  platform; `adapters/dotnet/BUILDING.md` lists what each platform's builder needs, including the MSVC
  linker and a Windows SDK for `win-x64`. Plumb's own .NET suite now looks for the instrumenter of
  the platform it runs on and runs there, an interrupted run included.

**A series holder counts the room it has.**

- **A holder whose store does not exist yet refuses under its reserve, as one that does.** The
  directory is made by the first write, and the free space of a path that is not there was taken for
  an unreadable disk, so a holder on its first day accepted whatever `--reserve` said and printed no
  startup line about free space. It now reads the volume the store will be on. **A holder on a disk
  with less free than its reserve now answers 507 from the first write**; lower `--reserve` or make
  room.
- **A push the holder refused for room says what the holder said.** The client logged only
  `destination said 507`; it now carries the holder's own words, cut to one printable line:
  `destination said 507: this holder has no room to accept more; the backlog is still yours`.

**A depth that is not a rung is named.**

- **A typo in a claimed depth no longer reads as proven.** `depth="wirring"` came back `PROVEN
  [wirring]` with nothing said. A depth outside the seven (`unit`, `component`, `wiring`,
  `standards-integration`, `smoke`, `smoke/e2e`, `e2e`) now raises `depth.unsupported` and is left
  out of the depths a story achieved; the condition says to spell it as one of the seven. A test
  that claims no depth at all claims none, and is not told it is wrong.

**The .NET instrumenter is compiled with the patched compiler.** SDK 10.0.402 resolved
`Microsoft.DotNet.ILCompiler` 10.0.13, which advisory GHSA-p3jp-9v83-76w9 (a Brotli decoder
out-of-bounds write, fixed in 10.0.14) names, and every restore warned NU1903. The adapter is built
with SDK 10.0.403, which resolves the fixed one, so the published adapter no longer comes from a
compiler with a known high-severity advisory. Anyone who builds the adapter needs exactly 10.0.403: `adapters/dotnet/global.json` pins it and
refuses to roll forward.

## 0.11.0 — a run that leaves nothing behind

Most of this release comes from running Plumb against real projects and watching what it left
behind. An interrupted run now stops everything it started, on all three adapters, and puts your
source back when it was mutating. Java mutation no longer scores a mutant your compiler refused,
and mutates a branch that tests a type and binds it. Two runs of one project no longer share a
directory, and a mutation run holds the project while it rewrites your source. Several diagnostics
now name the likelier cause.

**A run you interrupt leaves nothing behind.**

- **An interrupted Python or Java run no longer leaves processes of its own running.** The launcher stopped
  the adapter, or the JVM, and handed what it had started to init: a process a test started, the
  pytest judging each mutant on a Python run, and the compile or JVM in flight on a Java mutation
  pass. It now stops the whole tree, as the .NET path does, before it puts your source back. A
  terminal's Ctrl-C reached the whole group and hid this; an interrupt to the launcher alone, as a
  wrapper or a cancelling CI step sends, did not. A Java suite that is not mutating was affected
  too, by whatever its own tests had started.
- **An interrupted .NET run, or one that outlives its limit, no longer leaves test processes running.**
  `dotnet test` starts the VSTest console, which starts the test host, and the launcher stopped only
  the first, so the other two were left to run against your build after the board had gone. It now
  stops the whole tree, asking first and insisting after a few seconds. A terminal's Ctrl-C reached
  the whole group and hid this; an interrupt to the launcher alone, as a wrapper or a cancelling CI
  step sends, did not.
- **A Python mutation run you interrupt now stops and puts your source back.** Interrupting the launcher
  alone, as a wrapper or a cancelling CI step does, left the adapter mutating in the background, a
  mutant in your tree and the parked original behind it, with only a traceback to show for it. The
  launcher now stops the adapter, restores the file and names it, as a Java run already did. A
  terminal's Ctrl-C reaches the adapter too and was never affected.
- **Ctrl-C during a Java run puts your source back.** A mutation run rewrites your source in place,
  and stopping it left the mutant in your working tree: `git status` went red, and the next board
  ran against code you never wrote. An interrupted run now stops the JVM, puts the parked original
  back, and says which file: `mutation: put back src/main/java/…/Bars.java — a previous run was
  interrupted mid-mutant`. This holds for the suite phase and the mutation phase. A run killed
  outright, with `kill -9` or a lost machine, is still recovered by the next board, as before.
- **A Java mutation run that was killed puts your source back byte for byte.** The original was parked
  through the machine's default charset and read back as UTF-8, so on a JVM whose default is not
  UTF-8, such as a POSIX locale in a CI container on Java 8 to 17, recovering from a killed run
  rewrote any non-ASCII character in your source as something else. Silent: it still compiled.
  A source file that is not UTF-8 at all came back wrong under any default. It now parks and restores
  the file's own bytes. An ordinary run, which restores the bytes it read, was never affected.
- **The mutation banner says what the run does to your working tree.** After the cost, Python and
  Java both print: `mutation: your source is rewritten in place while this runs — don't commit,
  check out or edit it until it finishes; Ctrl-C puts it back`. The window was always there, and
  `git status` going red mid-run was how it got noticed.

**Mutation counts what it can build.**

- **A mutant your project cannot build is no longer counted against you.** Java mutation counts
  only the mutants that compiled and ran. One the compiler refuses is left out of every story's
  total and out of its survivors, and the run says how many it left out:
  `3 mutants would not compile and are not counted in any story's total`. Two cases that did this
  are a negated `if (o instanceof Foo f)`, where `f` goes out of scope, and a `return` inside a
  lambda in a `boolean` method, which is swapped for `!("x")`. Each was an unkillable survivor that
  held its story under 100%. The rule is the build's, not a list of constructs, so a case nobody
  has met yet is covered. **Expect killed-out-of-total to rise on a project that had any;** compare
  ratios only within one version. A story left with no built mutant reports no score, not a zero.
- **A branch that tests a type and binds it is now mutated.** On Java 16 or later,
  `if (e instanceof Fill f) { … f.price() … }` was negated into `if (!(e instanceof Fill f))`, which
  takes `f` out of scope, so the mutant could not be built and the branch went untested. In an
  event-driven class that is the whole dispatch: one pilot had 21 such guards in its state machine.
  The mutant is now the guard that never matches, with the binding kept in scope, so a test that
  checks what the body does kills it, as it would any other branch's. It is still reported as
  `negate-branch`. This covers a pattern at the top of the condition or in a conjunct
  (`e instanceof Fill f && f.price() > 0`). A guard clause that binds on the way *out*
  (`if (!(o instanceof String s)) return; use(s);`) cannot be negated in any form that builds, and
  is left out of the totals, as any mutant the compiler refuses is. **Expect more mutants on a
  project that dispatches on patterns, and its ratio to move either way:** compare ratios only
  within one version.

**Two runs of one project do not collide.**

- **Two runs of one project no longer share a directory, and a mutation run holds the project.** Each
  run now has a directory of its own under the project's, so a second board never begins over the
  first's run file and manifest; the last five are kept. A board begun while `--mutation` is running,
  or `--mutation` begun while another run is in progress, is refused, names the run that holds the
  project and since when, and exits `2`: mutation rewrites your source in place, and anything
  measured meanwhile would be measured over a mutant. A run that has ended or died holds nothing, and
  the next run puts back any source it left parked, from a run that has gone and never from one in
  progress. Before this, a board begun during a mutation run restored the parked original from under
  it. Plain boards still run side by side. **Where a reader of "the last run's files" looked** is
  now the last run's directory, not one shared one; `plumb footprint` names the runs directory.
- **The MCP server keeps each board whole, and `story` reads the last to finish.** The board the
  server kept for `story` was one file per project, so a second board began over the first's. Each
  board now has a file of its own, published whole when it finishes, and the last few are kept. A
  board that cannot run no longer leaves an older board for `story` to answer from as though it were
  the last: `story` says to call `board` first, as it did before. Two servers on one project, or
  two boards in a row, no longer collide.

**The run says what it could not tell you.**

- **A board where every passing citation read `dispatched` says the build may be stale.** On a
  pilot, a first board after a version bump and a mutation run, without a clean build, gave
  `dispatched` on all 42 stories and proved none; after `mvn clean` the same tree proved 42. The
  board now adds a run condition, `grounding.all-dispatched`, when every passing citation agrees
  over at least five of them: do a clean build and run again, and if the same board returns the
  hand-offs are real. It is advice: no verdict moves, because a project whose one front door hands
  off to a pool reads the same way. It does not find the stale file; it tells you to look.
- **A Java board says so when your build was not rebuilt since another version of plumb ran over it.**
  On a pilot, the first board after a version bump read `dispatched` on every story and proved none;
  after a clean build the same tree proved 42. The board now notes which version last ran over a
  build output and whether the output has changed since, and prints before the run: `java: this
  build output has not been rebuilt since plumb 0.10.0 ran over it — if every story reads
  `dispatched`, do a clean build first`. Said once; the run goes on. The record is kept in your
  cache, never in your project. It starts with this version, so upgrading *from* one that kept no
  record says nothing, and it covers Java only. A mutation run no longer needs a clean build after
  it: it compiles into its own directory and leaves your build output alone.
- **A Java `production` pattern that matches one class says so when a run weaves nothing.** A pattern
  matches a class by name unless it ends in `*`, so `production = ["com.acme"]` instruments nothing,
  and the run's only explanation was the production classes sitting under a test root. It now names
  each pattern with no `*` and what to write: `com.acme.*` for a package and everything under it. The
  configuration page says the same.
- **A .NET run that meets no production assembly now says when a pattern is a name.** Like a Java
  class pattern, an assembly pattern with no `*` matches that one assembly exactly, so
  `production = ["Acme"]` finds none, and the run named only "check that `production` names the
  production assemblies". It now names each pattern with no `*` and what to write.
- **The Maven command Plumb prints now works on a build of several modules.** `dependency:build-classpath`
  writes its file once per module, so the line that read only the root's left the classpath with no
  JUnit on it, and the next failure blamed your build for Plumb's instruction. With more than one
  module the printed line now reads every module's dependencies and keeps empty entries off the
  classpath, since an empty entry means the current directory.
- **The `grounding.inert` advice says what a structural subject is held to.** It sent you to
  re-declare the subject as structural and stopped, so a test that runs the code came back as
  `structural.executed`. It now adds: a structural citation must stay inert, reading the shape
  (source text, an import graph) and never executing it.

**The command line.**

- **`plumb board --cited` lists what your tests cite, without running them.** One id a line, or
  with `--json` `{"cited": ["ORD-1", "ORD-2"]}`. Python, Java and .NET each answer from their own
  adapter, so another tool, such as goldspec, asks plumb what is cited instead of reading your
  tests itself. `{"cited": []}` means your tests cite nothing. When an adapter cannot read them, a
  test file that does not collect for example, there is no list and the exit code is `2`.
- **`plumb --help` says that `board` runs your tests.** The tagline and the `board` line now say
  it runs them and reports which stories they prove, where `board` read as a report on a run you had
  already done.
- **`plumb --help` and the README no longer carry the paragraph about plumbspec's services.** The
  command and its documentation describe the tool; the pointer to enrolling is still said where a
  push has nowhere to go.

**What to change.**

- **Nothing is required.** The command line is unchanged apart from `plumb board --cited`.
- **Do not begin a second run of a project while `--mutation` is running on it.** It is refused,
  names the run that holds the project, and exits `2`. A CI that runs two boards on one checkout
  at once and mutates in either needs them one after the other. Plain boards still run side by side.
- **A script that read "the last run's files" from one directory** now reads the last run's
  directory under the project's runs directory. `plumb footprint` names it.
- **Compare mutation ratios only within one version.** On Java the killed-out-of-total can rise
  where a mutant could not be built, and a project that dispatches on patterns has more mutants.
- **A `production` pattern with no `*` at the end names one class, or one assembly.** If you meant a
  package or a family, end it with `.*`. A run that wove nothing now says so.

**Still not in this release.** Mutation for .NET. A Java test that inspects shape through reflection
without running the code reads `untouched` and cannot prove a structural story, because only a
file read, through `Files` or `getResourceAsStream`, is seen as a read; read the class file or the
source that way instead. The build-staleness
note covers Java only.

## 0.10.0 — the board as an agent's tool

**The board as an agent's tool is pre-alpha: try it, and expect it to change.** `plumb mcp`
serves the board over the [Model Context Protocol](https://modelcontextprotocol.io), the open
standard agent clients speak, so a coding agent can prove its work the way you would. Point the
client at the command `plumb` with the argument `mcp`. It speaks over stdin and stdout, opens no
port, and ships inside the artifact you already installed. [Connecting an agent](docs/connecting-an-agent.md) gives the
configuration.

- **`board` is the test run.** It runs your suite under observation and returns what `plumb board`
  prints. It takes as long as your suite, so an agent calls it where it would have run the tests.
- **`story` runs nothing.** It reads one story from the last board, with its conditions and each
  citing test.
- **The folder your client has open is the one boarded**, so you type no path. A client that shares
  its open folders is asked for them. With several open, the first holding `plumb.toml` is boarded,
  and the answer names it. A client that shares none gets the folder it started `plumb mcp` in.

A call that cannot run, such as a `plumb.toml` that does not parse, comes back as a message saying
why and what to change. The current protocol revision and the earlier handshake revisions are both
served from the same command.

Which tools a small model running on your own machine calls reliably is still being measured. The
tools' names, arguments and wording can change before they leave pre-alpha.

**Enrolling is one command on the machine and one press in the mail.** Run
`plumb account open --email you@example.com` on the machine you are enrolling, then press **Add this
machine** in the mail the service sends. Nothing is copied or pasted. `plumb account` now comes from
plumbspec's support module, 0.2.0 in this release, and the installer's single file carries it along
with the series module, so `plumb series` is in that file too. The enrolment file is owner-only from
the moment it is written.

**A test can name the case it ran.** Where a story's spec keeps cases, a test that ran one says
which: `@pytest.mark.proves("ch1-3", depth="component", case="invalid-card-expired")`, or by
handing the test the case goldspec's `story_cases` gives it. Each citation in `plumb board --json`
and the agent's `story` carries it, beside the result. A case is breadth and changes no story's
status. The manifest is now `9.1`, which adds `case` to a citation, and a reader now takes the
fields it knows from a newer minor and leaves the rest. The Java and .NET adapters write `9.1` too.

**What to change.**

- **Enrolling:** there is no link to open and no token to paste. Run `plumb account open` on the
  machine and press the button in the mail. `PLUMB_ENDPOINT` still names another service.
- **Enrolling from a `pip install plumbspec`:** that install has no support module, so it has no
  `plumb account`. Enrol with the installer's single file.
- **Reading this release's manifests with a 0.9 Plumb:** take 0.10.0 there too. A 0.9 Plumb reads a
  `9.1` manifest until a citation names a case, then refuses the whole file as carrying a field
  `9` does not define.

**Still not in this release: .NET.** The adapter now carries the `libxml2.so.2` the instrumentation
engine needs on a Linux that has dropped it, such as Ubuntu 26.04, and uses it only when the machine
lacks its own. It is still built from the source tree only, until it is built and tested on Windows
as well.

## 0.9.1 — the Python adapter costs about what your tests cost

**Faster.** Under `plumb board`, the Python adapter's cost no longer grows with how often your
code runs. A suite measured at 7× its plain pytest time under 0.8.3 runs at about 1.05× under this
release.

- Each production function is named once per run, not on every call. A test that drove thousands
  of requests through an entry point ran 80× slower than plain pytest, and now runs about 2× slower.
- A file your fixtures open is placed once per run, not once per fixture. A fixture applying a
  hundred migration files spent most of a second on this, every time it ran.
- On Python 3.12 and later, the adapter observes through `sys.monitoring`, which stops reporting
  code outside your production roots after its first call. Python 3.9 to 3.11 keep `sys.settrace`.
  Both record the same facts, so a board does not depend on the interpreter that ran it.

**Fixed.**

- Work queued to a thread pool is followed. A task sent with `submit`, `map` or asyncio's
  `run_in_executor` to a `ThreadPoolExecutor` that was already running used to go unobserved, so its
  test read `dispatched` or `ungrounded`. It now reads what the task did, such as `grounded`.
- Work on another thread is no longer dropped while the test's own thread opens a file. On Python
  3.9 this lost every task `run_in_executor` ran.

**What to change.** Nothing. A test that read `dispatched` because its work went to a thread pool
may now read `grounded`.

## 0.9.0 — enrolling takes only your address

**Enrolling takes your address and nothing else.** `plumb account open --email ADDR` reaches
plumbspec's own service at `https://support.plumbspec.org` when neither `--endpoint` nor
`PLUMB_ENDPOINT` names another. A run still sends only where an enrolment or your environment says:
the tool knowing the address never makes it a destination. `plumb --help` names where plumbspec's
services are listed, at [plumbspec.org](https://plumbspec.org).

**What to change.** Nothing. A script that relied on `plumb account` exiting `1` when no service
was named now enrols with plumbspec's service instead. Pass `--endpoint` to keep it pointed
elsewhere.

**`evidence.failed` reads true on a proven story.** A failing test beside passing ones leaves the
story proven, and the next step used to read as though it were not. It now says what to do in each
case. On an unproven story, the failure is why the story is unproven. On a proven story, the other
citations proved it and this test still says no: fix the code, or narrow the claim this test makes.

**Not in this release: .NET.** The adapter is in the source tree and builds from it. No release
carries it until it is built and tested on Windows as well as Linux. A .NET project run with this
release is told the adapter could not be fetched.

## 0.8.3 — `--json` keeps the series

**Fixed.** `plumb board --json --series FILE` printed the board and never wrote the history, without
a word; `--push` beside it was dropped the same way. The run is now appended, and pushed if asked,
whichever way its board is printed, and stdout still carries only the JSON board. A CI step that
ran the board a second time to keep the history can drop that step and add `--series` to the one
that prints the JSON.

## 0.8.2 — where to report

**Changed.** Vulnerability reports and proposals for a large change go to
[support.plumbspec.org](https://support.plumbspec.org), not to GitHub issues. A contribution no
longer needs a `Signed-off-by:` line; the pull request is the ask. The package links to
plumbspec.org and its source.

## 0.8.1 — the series-holder page is listed

**Fixed.** "Running a series holder" carried no front matter, so the documentation index left it
out. It is listed again, and every page is now held to the front matter the index is built from.

## 0.8.0 — a report, never a halt

### An account is your address

`plumb account open --email ADDR` hands the address to the support service, which mails you a
link; `plumb account redeem TOKEN` stores the credential it answers with. Nothing is generated on
your machine first, and there is no key to keep.

**What to change.** `plumb account create`, `export` and `show` are gone, and so are `--account`,
`--root`, `PLUMB_ROOT`, `PLUMB_PASSPHRASE`, `PLUMB_ACCOUNT` and `PLUMB_KEY_LABEL`. A push goes with
the credential its destination names, as it already did wherever no account was set up. The
`plumbspec[account]` extra is gone; nothing else needs `cryptography`. A `~/.config/plumb/account.json`
or `root` left from before is no longer read, and is yours to delete.

### An address is named where the run is

`plumb.toml` never names a destination. An `endpoint` key there is not read: the run names it and
the variable to set instead, and carries on, rather than being read on one path and ignored on
another. `series pull` now finds its holder exactly as `push` does, `PLUMB_SERIES_*` first, so a
history is read back from where it was sent.

**What to change.** Move an `endpoint` from `plumb.toml` to `PLUMB_ENDPOINT`, or
`PLUMB_SERIES_ENDPOINT` for the series alone.

**A run never halts on a setting it cannot use.** A top-level key written inside a section, an
`endpoint`, or a leftover `[tool.plumb]` in `pyproject.toml` used to stop the run with exit 2. Each
is now named on the board as `config.ignored`, and the run carries on without it.

**Fixed.** A board read with `--manifest` and `--series` no longer crashes after appending. An
unreachable service is a message from `plumb account`, and an unreadable `plumb.toml` one from
`series pull`, not a traceback. A copy pulled from one holder and pushed to another no longer
carries the first holder's *fetched from* note, so the second holder's history does not read as a
cache. `evidence.not-observed` prints its explanation and next step. `python -m plumb.series_holder`
runs the holder. Push messages name the destination rather than a support service.

## 0.7.0 — one Python, and Java 8

**One Python, not two.** Plumb needed 3.11 while your tests ran on whatever they ran on. It needs
3.9 now, so you keep one interpreter. On RHEL 9 and Ubuntu 22.04 the `python3` you already have is
enough, and you can drop the `apt install python3.11` step. `pip install plumbspec` succeeds on 3.9,
where it refused.

**Java 8.** Run a board on the JVM your tests already use, down from 17. Mutation comes with it. If
you are holding at Java 8, stay on the JUnit 5 line — JUnit 6 requires 17.

### Upgrade and carry on

Same command, same `plumb.toml`, same citations.

### Your board may read differently

**Your mutation scores can move.** Plumb now names a story's wired code for the source definition it
belongs to, so work done inside a lambda or a comprehension counts toward the function or method
holding it. A story whose tests drive that kind of code may come back with a different score.

### `plumb series` is the first module

**The one CLI can be extended without touching the core.** An installed package declaring the
`plumb.modules` entry point has its verbs mounted into `plumb`, and `plumb series` is now the first
thing to arrive that way — `plumb.cli` names none of its commands. `plumb series push` works
exactly as it did.

`plumb modules` lists what is mounted, what each one adds, which surfaces it speaks and whether it
reaches the network, so trusting a module is a decision about a list. A module that names a verb
the core owns, speaks a surface the core publishes no version of, or fails to import is named and
refused — and every other module still mounts.

**What this asks of you.** A module is discoverable only where its distribution is installed.
`pip install plumbspec` has `plumb series` as before. A source checkout run from `PYTHONPATH`, or a
zipapp run against an interpreter nothing was installed into, has no modules and `plumb series` is
absent rather than broken. Running the suite now needs `pip install -e ".[dev]"` for the same
reason.

The core publishes two versioned surfaces for a module to build against: the board, and the series
interface — which now carries a version at all, where it published none.

### `plumb support` has left the core

**It is a module now, not a core verb.** Filing, reading and answering a support case are gone
from this tool. What answers that name is a package you install like any other, mounted through
the `plumb.modules` entry point — the same mechanism `plumb series` arrived by.

An open-source tool does not carry a support desk. A core that kept shipping the verb would keep
claiming the capability, and the surviving name would go on telling adopters this project supports
them. So nothing was kept behind and there is no alias: with no support module installed, `plumb
support` is not a command this tool has, and `plumb modules` says what is mounted.

**Your records are exactly where they were.** This release moves nothing and deletes nothing — a
conversion run by the half that is leaving is one nobody could run a second time. The core no
longer writes to that directory and no longer lists it in `plumb footprint`, because that list is
what *this* tool writes. It is yours to keep or remove.

**What stayed is what a module builds on**: the transport surface, the enrolment it resolves
through, and the account that signs. A holder you run yourself must never come to depend on the
software of whoever answers a different capability.

Gone with it: `plumb support file|list|send|show|withdraw|migrate|pull|poll|turn`, the
`PLUMB_SUPPORT_*` destination variables as far as this tool is concerned, and the record contract
reference — the record is the module's now, and so is documenting it.

### `plumb footprint` names what a module writes

A module declares the places it writes, each with a disposition — whether it rebuilds itself,
whether your repository already carries it, whether it holds a credential, whether **nothing else
holds it**. `plumb footprint` prints them under a heading of their own, last, named as the
modules' and not the core's. A module that writes nothing adds no section.

This is what keeps the list honest as capabilities move out of the core. The release that hands a
capability to a module is the release the core stops naming what that capability wrote — and the
files do not stop existing. Whoever is deciding what to protect would simply stop being told, with
no error and nothing to notice.

A module whose declared writes are not footprint entries is **refused by name**, the same as one
that mounts a core verb or speaks a surface the core publishes no version of. `plumb modules`
names the same places without the dispositions.

### A destination belongs to a capability, not to the machine

`PLUMB_ENDPOINT` and `PLUMB_CREDENTIAL` named one address for everything Plumb sends, so a team
running its own series holder had to accept whoever answered that address for support as well.
Each capability can name its own now:

    PLUMB_SERIES_ENDPOINT     where run histories go
    PLUMB_SERIES_CREDENTIAL
    PLUMB_SUPPORT_ENDPOINT    somewhere else entirely, if you want

Three places are read, most specific first: the capability's own pair, the machine-wide pair, then
an enrolment file. **Nothing you have set stops working** — one address for everything is still
one line, it is just no longer the only thing you can say.

With no destination named for a capability, what it produced stays on this machine and the run
says so. There is no default address, which is what makes that a guarantee rather than a promise
about your configuration.

`transport` joins the board and the series interface as a surface a module declares the version it
speaks of, so a contributed module can send without carrying its own credential handling.

### `plumb backup` and `plumb restore` are retired

**Plumb takes no archive.** `plumb footprint` marks what is `IRREPLACEABLE` — your series, and the
support store — and you point whatever you already back up at those paths.

Taking custody meant Plumb deciding what counts as a secret, what your repository already carries
and what a restore may overwrite. Those are three policies belonging to whoever runs the machine,
on a machine that is already being backed up somehow. The story behind those verbs only ever asked
the tool to *hold the list* so that answering *what do I back up* never meant reading the source —
and holding the list is what remains.

**If you have an archive**, unpack it with `tar`: the layout is a `project/` directory and a
`plumb-backup.json` naming what was taken and what was left.

### `friction` is retired, with no replacement

`plumb support file --kind friction` and `plumb support why` are gone. Filing what rubbed against a
bar, locally, was an alpha-testing practice, and an open-source tool does not carry a support desk.
Nothing took its place.

What is left is the three shapes that address somebody else — `question`, `idea` and `report`,
which is now the default — and **no kind requires `--implication`**. State one where it helps a
reader; a record without one is no longer refused. A record you file with one is carried on the
wire whatever its kind, where it used to be dropped for every kind but friction.

The wire itself is unchanged: a support service still holds records filed as friction and older
clients still send them, and what a service accepts is the service's to narrow.

### Fixed

- **`plumb support` works on 3.9.** The record's own timestamp parser refused the `Z` it writes, so
  on the floor this release lowers to, every record was invalid at the moment it was made.
- **`plumb init` reports on the file it kept.** Run it on a project that has already declared its
  entry points and it no longer says `entry_points is empty` above a file naming two, and no longer
  opens its numbered steps with one you have taken.
- **The Java sample builds at Java 8**, so the one example you can copy compiles on the JDK the
  install page tells you to have.
- **`pip install plumbspec[dev]` resolves on 3.9.** It pinned a pytest that does not reach it.
- **`plumb footprint` names the directory your records are actually in.** It carried its own copy
  of where the store lives, and the copy went stale — it pointed at `plumb/friction`, which the
  tool stopped writing to, and honoured only the superseded `PLUMB_FRICTION_DIR`. The one command
  whose job is to say what is irreplaceable was naming somewhere that does not exist.

### Smaller things

- Plumb names a frame the same way whichever Python or JVM observed it. If you keep a series that
  spans an interpreter upgrade, the names either side of it match — across 3.11 to 3.12 they did
  not.
- The documentation was checked against the tool. The Maven classpath recipe now puts test outputs
  ahead of main, which is the order Plumb requires and Surefire uses — the old one built a
  classpath the guard refuses, and on a project without the guard it loads production
  configuration under test. Decisions and parameters are shown as the `plumb.toml` tables that
  actually configure them. The board reference spells `passed-wiring-not-verified` the way the
  board emits it. `plumb account add-key`, `plumb modules` and a spec file that never existed are
  gone from the pages that named them.

## 0.6.0 — the debugger is gone

**If you run Plumb on Java, take this one.** A second process used to watch grounding over JDWP.
Plumb now observes it inside the process where it happens, with probes it weaves into the bytecode
as your classes load. No port, no handshake, no attach, no second process, no timing.

| | with the debugger | now |
|---|---|---|
| a pilot's 1,928-test Spring Boot board | 2.3–5.4 hours | **41 seconds** |
| that board's overhead over the bare suite | — | **+1.2%** |
| a 973-test suite, bare against observed | — | 93.8/93.8, 92.4/92.1, 92.2/91.4 |
| mutation-mode observation | ~90× | **no measurable cost** |

A malformed probe fails immediately and loudly — the JVM verifies transformed bytecode as it loads —
so you get a refusal rather than a board that is quietly wrong.

### Your board may read differently

Every movement is a **correction**, and all three run one way: toward saying less where less was
known. Nothing here makes a story proven that was not.

| you had | you may get | why |
|---|---|---|
| `inert` | `not-checked` | `inert` is the positive claim *no production code ran*, and may now only be made where a surface was declared **and** the instrument actually rewrote something. It used to be read from an absent hit, which an instrument that never attached produces just as well as a test that touched nothing. |
| `ungrounded` | `dispatched` | work handed to another thread that *reaches* an entry point is now seen arriving, rather than inferred from a hand-off going out. Measured: 142 hand-offs seen where the debugger saw 137. |
| `dispatched` | `grounded` | the same, from the other side. |

You do not have to remember a version to tell which side of the line a board came from. Every fact
carries the instrument that made it: the mechanism field reads `JDWP breakpoints …` before and
`bytecode probes, in process …` after. If a story moved, read the mechanism before reading the
story.

`observation.failed` now means the instrument was declared and never reached your code. On Java the
usual cause is a production class sitting under a declared test root.

### Mutation runs on the same instrument

- **The window follows the work across a hand-off.** A system that hands work to a pool runs almost
  all of it on a thread the entry point never opened. The window is carried by the work, so an
  unrelated thread running production code at the same moment records nothing. On a pilot whose
  front door is `CompletableFuture.supplyAsync(…)`, this took the scope from 6 classes to 33.
- **Each mutant is compiled once**, not once per story that scopes it. On that pilot: 3,877
  story-mutant pairs, **308 distinct**, 17 minutes where the same scope undeduplicated would have
  run about four hours.
- **The board tells a survivor nobody reached from one nobody noticed.** Scope is per method, so a
  story gets mutants on paths its tests never enter. On that pilot the reported kill ratio went from
  **38% to 71%**, and the list of things to go and fix from 205 to 109.
- **A mutant that changes nothing no longer counts against you.** Plumb stops generating them.
  `swap-return` on `return null;` produced byte-identical source: unkillable, counted as a survivor
  forever, capping a story below 100% however strong its tests became.

**The board names each survivor** — operator, `Class#method`, file and line — once each behind
`--survivors`, and the manifest carries them per story.

**`--mutation` tells you when you have declared no entry point**, and refuses with an explanation.
With no entry point there is no window, and every story came up clean without having been looked at.

**Expect your killed-out-of-total to move on both halves of the fraction.** Compare ratios only
within one version.

### Update your `--json` reader, and your classpath file

**`mutation.survivors` changed shape.** `mutation.survivors` was an **integer** — the shortfall —
and is now the **list** of named mutants. The integer is `mutation.survived`. Anything reading
`survivors` as a number now reads a list. There is also `mutation.unreached`, counting survivors no
citing test evaluated.

**And check the order of your Java classpath file.** The guard's own remedy used to say to *append*
your build's output directories, which yields `deps:classes:test-classes` while Maven's runtime
order is the reverse. Both directories carry the resources Maven copied into them, so the main
`application.properties` was shadowing the test one — on a pilot that lost a test-only Flyway
location, killed a shared Spring context, and made citations read *did not pass* for tests that are
green under Surefire. The guard now checks order as well as membership and will refuse a classpath
it used to run; the remedy it prints is the whole classpath, already ordered, from your own project.

### Smaller things

- **A long run says where it has got to.** `suite running, 340s — 812/1941 tests (41%), ~27m left`,
  and the mutation phase counts its own mutants.
- **The board counts the tests it observed instead of listing them.** `--tests` restores the list.

---

## 0.5.3 — 0.5.2's Java half, which 0.5.2 did not contain

**If you took 0.5.2 for the Java fix, take this one instead.** 0.5.2 is published, signed and
verifiable, and the adapter inside it is the one the fix replaced. The Java source landed; the
compiled jar the artifact bundles is gitignored, the release host already had one built two days
earlier, and it was packaged without complaint. Everything downstream agreed with itself — the
checksum matched, the signature was good, the version was right — over the wrong bytes.

The artifact refuses to build when the jar is older than the Java it ships, and names the source
that is newer.

Everything 0.5.2's notes describe is true of this release, and was not true of that one.

## 0.5.2 — a Java board finishes

**If you run Plumb on Java, take this one.** A pilot's 1,928-test Spring Boot suite ran for over
seven hours without producing a board. The same suite now boards in **43 seconds**, against 40.7
seconds for the tests alone.

- **Plumb watches the production surface only for tests that cite something.** Grounding is only
  ever recorded against a citation, so the verdict computed for an uncited test was thrown away.
  That project has three citations and was paying for 1,928.
- **The instrument matches what the test does.** A structural test reads the artifact rather than
  running it; a behavioral test runs production code immediately. The archetype you already declare
  in `plumb.toml` picks which. An ArchUnit suite that cost 242 seconds costs 6.7.

Two defects found on the way, both of which could report something false:

- A test in the **mutation scope** could be one that never reached a declared entry point, so
  chapter 4 was mutating code no test had driven through the wired system.
- `plumb init` wrote **"still to do" notes into the config it was describing**, so a project that
  named its entry points still had a file saying it had not. The notes are printed now, not kept.

### Upgrade and carry on

`inert` means exactly what it meant, no condition code changed, and no configuration moves. If your
board was correct before it is correct now, and if it was slow it is not.

## 0.5.1 — a signing key you can actually check

**The only reason this release exists is the key.** Nothing about the tool changed; if you installed
0.5.0 and it works, it still works and it is still the same code.

The key that signed 0.5.0 and every release before it has been **withdrawn and published as
revoked**. `gpg --verify` on those releases now reports the key as compromised, and
`git tag -v v0.5.0` says the same. The signature on 0.5.0 is no longer evidence of anything.

The installer served from `plumbspec.org/install.sh` pinned the withdrawn key, so anyone installing
with `PLUMB_REQUIRE_SIGNATURE=1` was having the install refused. This release replaces it.

### Fetch the new key

- **Fetch it and re-verify.** The signing identity is now
  `208BC1279656FEEA7C2F9A1D830604D51CA7D4FB`, published at keys.openpgp.org and
  keyserver.ubuntu.com. It is a primary key, not a subkey, so a routine subkey rotation will not
  break your pin again.

      gpg --keyserver hkps://keys.openpgp.org --recv-keys 208BC1279656FEEA7C2F9A1D830604D51CA7D4FB

- **Drop the old key from your keyring if you pinned it by fingerprint.** Anything still configured
  to require the previous fingerprint will refuse this release, correctly.
- **Nothing you built or pinned needs rebuilding.** 0.5.0's bytes are unchanged and still served
  under their own version directory.

## 0.5.0 — the methodology leaves, and Plumb stops reading specs

**Plumb does not read a spec, verify one, or check against one.** Everything that did has moved out
or gone. If you adopted Plumb for the board, nothing you rely on changed. If you adopted it for the
spec gates, they are still available — as a separate product you install yourself.

### What to redo before you upgrade

- **Re-create your account.** Every one made before 0.5.0 is void — Plumb derives signing keys under
  a label now, so the same passphrase produces a different key and the receiver does not recognise
  it. Run `plumb account create` and `plumb account claim` again. Running a matrix? Set
  `PLUMB_KEY_LABEL` per leg so each derives its own key from the one secret — two legs sharing a key
  race for one counter.
- **Move a top-level `adapter` into a block of its own.** Plumb refuses a `plumb.toml` carrying both
  that and `[[adapters]]` blocks. It used to drop the top-level line silently, so a project
  declaring two languages got a board covering one. If yours has both, that refusal is why, and an
  earlier board may have been quieter than it looked.
- **Keep or delete the spec files `init --spec` wrote.** `init` writes only `plumb.toml` now. Any
  `spec/` directory it wrote before is yours and is untouched. `status.py`, `conventions.py`,
  `flowcheck.py`, `test_spec_backlog.py` and `test_spec_status_guardrail.py` are yours to keep, edit
  or delete. If your project is not Python, deleting them is the point.
- **`plumb spec` is gone.** Those gates ship as **goldspec** now — a separate product, its own
  version, installed and run on its own:

      curl -fsSL https://plumbspec.org/gold/install.sh | sh
      goldspec <spec-directory>

It is optional and Plumb never asks whether you have it. If you ran `plumb spec check` against a
spec in goldspec's conventions, that is the replacement and the checks are unchanged.
- **`plumb catalogue` is gone, and nothing replaces it.** It derived what a release changed by
  diffing two story *feeds*, and the feed is gone: a set of subjects handed to us is a copy of a
  list your project already owns, stale the moment yours moves. If you used it for a changelog, that
  is yours to write now.

### New

- **Three condition codes, and two fire on stories whose tests are green.** `grounding.not-wired`
  and `grounding.inert` name a cited subject whose citations *passed* and which is still unproven —
  the first because nothing it ran reached the wired system, the second because nothing it ran
  touched the implementation at all. `structural.executed` is the same for a structural subject
  whose citing test executed production code. Nothing changed status: these were already unproven,
  and the board simply carried no reason. If you consume `--json`, a check treating an empty
  `conditions` list as *no problem here* will now see an entry, and that entry is the point.
- **Condition prose resolves offline.** `evidence.none`, `evidence.failed` and `aspects.per-aspect`
  used to be emitted with `what`, `next_step` and `example` present and empty. If you built a lookup
  table of your own, delete the workaround.
- **`plumb session`** — open from a cursor, close by measuring the session against the board.
  Opt-in; nothing else in the tool depends on it.
- **A refused `session wrap-up` changes nothing.** The gate is held before the board is run and
  before anything is written, so a refusal costs you the time it takes to read it. It used to run
  the board, append to your series and write the cursor *first*.
- **`plumb account`** — an identity nobody has to issue, derived from a passphrase rather than
  stored, so an ephemeral CI host can be handed a string instead of a file. `account show` answers
  whether it can still sign, offline.
- **Two channels.** `stable` is what an unqualified install gives you; `edge` is the candidate,
  published so it can be tested before it is recommended. Both pointers are signed.

## 0.4.1 — a spec written by `plumb init --spec` could not run

If you had:

    ModuleNotFoundError: No module named 'flowcheck'
    !!!! Interrupted: 1 error during collection !!!!

re-run `plumb init --spec`.

## 0.4.0 — the series, decisions and parameters

- **`plumb series`** — a history beside the board: when a subject last changed, when it was last
  looked at, and which subjects move most. Kept locally, and optionally pushed to a holder without
  the run depending on it.
- **Decisions** — record a choice together with the condition that would make it wrong, and its
  standing is derived rather than typed. One running past its own condition, or one nobody has
  looked at in a year, shows up instead of reading as settled.
- **Parameters** — a threshold or a window is a decision with a number in it. Where you can state a
  model and a measurement for it, its standing derives too — **supported**, **unvalidated**,
  **refuted**.
- **Subjects that are never *done*** — cite one with `informs` instead of `proves`, and it derives
  in its own words: **holding**, **breached**, **silent**, **unwatched**.
- **Aspects** — a subject may make several claims and gets a verdict for each, with no aggregate to
  collapse them.
- **`unproven` now says which kind it is** — `evidence.none` when nothing cited it,
  `evidence.failed` when a citing test ran and failed, `evidence.not-observed` when it was cited and
  nothing ran. They were one row before.
- **A declared set, handed over as data** — CSV or JSON, read by the core, so the board shows what
  is **left** beside what is proven. This is the only way to get that in a language whose spec your
  test runner does not execute.
- **`plumb board --scope`** — one board, scoped to one namespace.
- **`plumb manifest migrate`** — carries an older manifest forward; the chain reaches two majors
  back.

## 0.3.10 — two defects the suite could not see

- A test session that dies while **collecting** — an import error in one test file — used to be
  reported as a healthy run in which nothing was proven. It exits **2** now, because a board that
  could not be derived is a different thing from a board with nothing on it.
- The artifact could not ground a project that shares its own package name.

## 0.3.9 — a Java run no longer needs a Python test framework

## 0.3.8 — a run that observed nothing exits non-zero, and the codes are documented

- **A run that discovered no tests now exits 3** with `observation.none`, where it used to print an
  empty board and exit **0**. This is the difference between a CI step that passes when it saw
  nothing and one that fails, so it is worth checking before you upgrade.
- You can look the return codes up, and a check holds the documentation equal to the tool.

## 0.3.7 — the Java adapter runs on a JVM that is not the build host's

- The adapter ships at a **declared** bytecode floor, Java 17, so the JDK that built it no longer
  decides what yours must be.
- A broken Plumb install no longer presents as a broken project.
