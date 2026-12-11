# Documentation

## Tutorials

*Start here.*

- [Getting started](getting-started.md) — Configuration to your first proven story, one step at a time.
- [Writing a citation](writing-a-citation.md) — The one thing you write by hand — what goes in it, where it goes, and what it lets you say.

## How-to guides

*A specific situation, and the steps for it.*

- [A history beside the board](a-history-beside-the-board.md) — Keep a history alongside the board, so you can answer when something broke, how often it moves, and when anyone last looked.
- [Connecting an agent](connecting-an-agent.md) — Give the coding agent you run the board as a tool, over the Model Context Protocol, so it proves its work the way you would.
- [Integrating with your tooling](integrating-with-your-tooling.md) — Wire Plumb into the tracker and pipeline you already run, so status arrives from a run instead of from somebody typing it. The complete CI recipe is here.
- [Installing Plumb](installing.md) — Install Plumb, verify what you installed, pin a version or a channel, or remove it.
- [Recording a decision](recording-a-decision.md) — Record a choice with the condition that would make it wrong, so its standing is derived rather than typed by whoever wrote it down.
- [Running a series holder](running-a-series-holder.md) — Run a holder of your own for your projects' run histories, and keep it inside the disk it shares.
- [Tracking a parameter](tracking-a-parameter.md) — Give a tuned value a model and a measurement, so whether the number still earns its place is derived rather than assumed.

## Reference

*Exact behaviour, when you already know what you want.*

- [The adapter contract](adapter-contract.md) — What a language adapter must produce for the core to read it.
- [The Java adapter](../adapters/java/README.md) — How the JVM adapter observes a JUnit run, and what its build does and does not do.
- [The module contract](module-contract.md) — What a contributed module receives, owes, and may never do.
- [Configuration](configuration.md) — Every key `plumb.toml` is read for, what it does and what it defaults to.
- [The board, as JSON](consuming-the-board.md) — The JSON document `plumb board --json` emits, field by field, for the tooling that parses it.
- [The command line](command-line.md) — Every command and option, and how they cancel each other out.

## Explanation

*Why it works this way.*

- [Testing depth, and the roles it serves](testing-depth.md) — What a depth claim means, and which role each rung serves.
- [The tool and the method](the-tool-and-the-method.md) — Why Plumb requires no spec and no methodology, and what to install if you want one.
- [Time per story](time-per-story.md) — What a story takes to add, and what Plumb adds to every run of your suite.
- [What to expect the first time](what-to-expect.md) — Why Plumb reports less than you expect, and what each surprise means.

## By role

**Exec / manager** — [Recording a decision](recording-a-decision.md) · [The tool and the method](the-tool-and-the-method.md)

**PM / BA** — [Recording a decision](recording-a-decision.md) · [The tool and the method](the-tool-and-the-method.md)

**Engineer** — [A history beside the board](a-history-beside-the-board.md) · [Connecting an agent](connecting-an-agent.md) · [Recording a decision](recording-a-decision.md) · [Testing depth, and the roles it serves](testing-depth.md) · [The tool and the method](the-tool-and-the-method.md) · [Tracking a parameter](tracking-a-parameter.md) · [What to expect the first time](what-to-expect.md)

**Programmer** — [A history beside the board](a-history-beside-the-board.md) · [The adapter contract](adapter-contract.md) · [The module contract](module-contract.md) · [The command line](command-line.md) · [Configuration](configuration.md) · [Connecting an agent](connecting-an-agent.md) · [Getting started](getting-started.md) · [Installing Plumb](installing.md) · [Recording a decision](recording-a-decision.md) · [Testing depth, and the roles it serves](testing-depth.md) · [The tool and the method](the-tool-and-the-method.md) · [Time per story](time-per-story.md) · [Tracking a parameter](tracking-a-parameter.md) · [What to expect the first time](what-to-expect.md) · [Writing a citation](writing-a-citation.md)

**QA / Test** — [Testing depth, and the roles it serves](testing-depth.md) · [Writing a citation](writing-a-citation.md)

**DevOps** — [A history beside the board](a-history-beside-the-board.md) · [The command line](command-line.md) · [Configuration](configuration.md) · [Getting started](getting-started.md) · [Installing Plumb](installing.md) · [Integrating with your tooling](integrating-with-your-tooling.md) · [Running a series holder](running-a-series-holder.md) · [Time per story](time-per-story.md)
