---
kind: how-to
role: [programmer, engineer]
summary: Give the coding agent you run the board as a tool, over the Model Context Protocol, so it proves its work the way you would.
---

# Connecting an agent

**For whoever has an agent writing code.** What you get: the agent runs your suite through Plumb
and reads, story by story, whether its work is proven — the same board you would read, from the
same run.

Plumb serves its board over the [Model Context Protocol](https://modelcontextprotocol.io), the open
standard agent clients speak. Any client that speaks it can use Plumb, whichever model it drives —
one you run on your own machine or one you reach over a network. Nothing here is specific to a
client or a model.

## Point your client at it

Your client starts Plumb itself, as a process, and talks to it over stdin and stdout. Add a server
to the client's configuration whose command is:

    plumb mcp

Most clients take that as a command and an argument list, in a JSON file shaped like this:

    {
      "mcpServers": {
        "plumb": { "command": "plumb", "args": ["mcp"] }
      }
    }

**Plumb boards the folder your client has open**, so you type no path:

- A client that shares its open folders (the protocol calls them roots) is asked for them, and asked
  again when you open another.
- With several folders open, Plumb boards the first one holding `plumb.toml` (or the first, if none
  does) and its answer starts with a line naming that folder.
- A client that shares no folders gets the folder it started Plumb in.

That is the whole setup: `plumb mcp` ships inside the artifact you installed, opens no port, and needs nothing beyond
the Python Plumb already runs on.

## The tools it gets

| tool | what it does | what it writes |
|---|---|---|
| `board` | **runs the suite**, under observation, and returns the board: every cited story, PROVEN or UNPROVEN, with what to do next | the run's scratch under your cache directory, never in the project; the series file, only if `plumb.toml` names one |
| `story` | one story from the last board: its conditions, and each citing test with its result, depth and what it reached | nothing |

**`board` is the test run.** An agent calls it where it would have run the tests, not as well as:
it takes exactly as long as your suite, because it is your suite. Its answer is what `plumb board`
prints, derived by the same code, so you and the agent are never told different things.

**`story` runs nothing.** It reads the board last run for that project, by the `board` tool or by
`plumb board`, so asking about one story costs no second run. Ask before any board and it says to
run one first. From a shell it is `plumb story ID`, with the same lines.

A call that cannot run — a `plumb.toml` that does not parse, a project that is not there — comes
back as a result naming why and what to change, which a model can act on, rather than as a protocol
error it cannot.

## What it sends

Nothing beyond what `plumb board` sends: no destination is reached unless your environment names
one, exactly as on the command line ([configuration](configuration.md)). The server itself makes no
network connection.

## Which version of the protocol

The current revision, `2026-07-28`, and the handshake revisions before it (`2025-11-25` back to
`2024-11-05`), from the same command — a client of either kind is served without being told which
it is.

## Pair it with the gates

[goldspec](https://gold.plumbspec.org) serves its gates the same way; its README gives the command.
With both configured, an agent can check a spec it wrote before it writes the tests that cite it,
and board the tests once they pass.
