"""What the core keeps of the account once the verb is the support module's (`dev08-1-5-sr2`):
the pointer to the services, the enrolment file and its one writer, and no identity of its own.
The verb itself, `plumb account`, is the module's, and so are its tests."""

import importlib.util
import json

import pytest


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_the_readme_and_the_entry_module_lead_to_the_services():
    """`dev00-1-1-ur09` — a reader of the tool, person or agent, who wants what plumbspec offers
    finds where the services are listed and the command that enrols, and does not stop."""
    from pathlib import Path

    from plumb import cli

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    for said in (readme, cli.build_parser().format_help(), cli.__doc__):
        assert "https://plumbspec.org" in said
        assert "plumb account open --email" in said
        # How it goes, not only what to type: on the machine, then one press in the mail.
        assert "Add this machine" in said and "on the machine" in said, said[:400]


def test_the_install_holds_no_identity():
    """The key, its derivations and the commands that made and exported it left together."""
    from plumb import cli

    assert importlib.util.find_spec("plumb.identity") is None
    assert importlib.util.find_spec("plumb.account_client") is None
    for gone in ("create", "export", "show"):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(["account", gone])


@pytest.mark.proves("dev07-6-2", depth="component")
def test_what_would_be_sent_carries_the_adopters_names_as_written(tmp_path):
    """A preview built by the push's own path shows the records exactly; nothing replaces a name."""
    from plumb import transmit

    store = tmp_path / "history.jsonl"
    store.write_text(json.dumps({"seq": 1, "subject": "acme-api", "test": "tests/t.py::t",
                                 "about": "the refund", "result": "passed",
                                 "grounding": "grounded", "when": None}) + "\n")

    records, _ = transmit.wire_form(store)
    [record] = records
    assert record["test"] == "tests/t.py::t" and record["about"] == "the refund"


@pytest.mark.proves("dev07-6-2-1-1", depth="unit")
def test_an_enrolment_is_owner_only_from_the_moment_it_exists(monkeypatch, tmp_path):
    """`dev07-6-2-1-1-sr6` — the one writer a module calls. The file is never readable by anyone
    else, not even before a chmod, and the enrolment it replaces is kept, owner-only too."""
    import os
    import stat

    from plumb import enrolment

    where = tmp_path / "plumb" / "enrolment.json"
    created = []
    real_open = os.open

    def watching(path, flags, mode=0o777, *rest, **kw):
        if flags & os.O_CREAT:
            created.append((str(path), mode))
        return real_open(path, flags, mode, *rest, **kw)

    monkeypatch.setattr(os, "open", watching)

    assert enrolment.store("first", "https://a.example.invalid", path=where) == where
    assert enrolment.store("second", "https://b.example.invalid", path=where) == where

    assert created and all(mode == 0o600 for _, mode in created), created
    assert json.loads(where.read_text()) == {"relationship": "self", "credential": "second",
                                             "endpoint": "https://b.example.invalid"}
    replaced = where.with_suffix(".json.replaced")
    assert json.loads(replaced.read_text())["credential"] == "first"
    for path in (where, replaced):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path
    assert enrolment.load(where).credential == "second"
