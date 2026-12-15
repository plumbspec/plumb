"""The account is an address (D50): a person opens one by mail and redeems the link for a
credential, and the install holds no key of its own."""

import importlib.util
import json

import pytest


class _Answer:
    def __init__(self, said):
        self._said = json.dumps(said).encode()

    def read(self):
        return self._said

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_opening_an_account_hands_over_an_address_and_nothing_else(monkeypatch, capsys):
    """No root to make first and nothing signed: the body is the address, and the service mails
    the link that proves it."""
    from plumb import cli

    sent = []

    def answer(request, timeout=None):
        sent.append(request)
        return _Answer({"state": "pending", "expires_at": "soon"})

    monkeypatch.setattr("urllib.request.urlopen", answer)

    assert cli.main(["account", "open", "--email", "someone@example.org",
                     "--endpoint", "https://support.example.invalid/"]) == 0

    [request] = sent
    assert request.full_url == "https://support.example.invalid/account"
    assert json.loads(request.data) == {"email": "someone@example.org"}
    headers = {name.lower() for name in request.headers}
    assert not {"plumb-signature", "plumb-key", "plumb-timestamp"} & headers, (
        "an address is the whole of what opening an account presents")
    assert "redeem" in capsys.readouterr().out


@pytest.mark.proves("dev07-6-2-1-1", depth="component")
def test_opening_an_account_needs_only_the_address(monkeypatch):
    """`dev07-6-2-1-1-ur4` — the first thing an adopter types is their own address; where
    plumbspec's service is, the tool knows."""
    from plumb import cli

    sent = []
    monkeypatch.delenv("PLUMB_ENDPOINT", raising=False)
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda request, timeout=None: sent.append(request) or
                        _Answer({"state": "pending", "expires_at": "soon"}))

    assert cli.main(["account", "open", "--email", "someone@example.org"]) == 0
    [request] = sent
    assert request.full_url == "https://support.plumbspec.org/account"


@pytest.mark.proves("dev07-6-2-1-1", depth="component")
def test_a_named_service_is_used_instead(monkeypatch):
    """The default is where nothing else is named; `PLUMB_ENDPOINT` and `--endpoint` still win."""
    from plumb import cli

    sent = []
    monkeypatch.setenv("PLUMB_ENDPOINT", "https://support.ourteam.invalid")
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda request, timeout=None: sent.append(request) or
                        _Answer({"state": "pending", "expires_at": "soon"}))

    cli.main(["account", "open", "--email", "someone@example.org"])
    cli.main(["account", "open", "--email", "someone@example.org",
              "--endpoint", "https://flag.example.invalid"])
    assert [r.full_url for r in sent] == ["https://support.ourteam.invalid/account",
                                          "https://flag.example.invalid/account"]


@pytest.mark.proves("dev07-6-2-1-1", depth="component")
def test_redeeming_names_the_service_the_account_was_opened_with(monkeypatch, tmp_path):
    """`dev07-6-2-1-1-sr5` — the link is redeemed where it was issued, and the enrolment it writes
    names that service; until then, nothing was a destination."""
    from plumb import cli, enrolment

    where = tmp_path / "enrolment.json"
    sent = []
    monkeypatch.delenv("PLUMB_ENDPOINT", raising=False)
    monkeypatch.setattr(enrolment, "DEFAULT_ENROLMENT", where)
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda request, timeout=None: sent.append(request) or
                        _Answer({"credential": "issued", "label": "someone"}))

    assert cli.main(["account", "redeem", "tok3n"]) == 0
    [request] = sent
    assert request.full_url == "https://support.plumbspec.org/account/credential/tok3n"
    assert json.loads(where.read_text())["endpoint"] == "https://support.plumbspec.org"


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_the_readme_and_the_entry_module_lead_to_the_services():
    """`dev00-1-1-ur09` — a reader of the tool, person or agent, who wants what plumbspec offers
    finds where the services are listed and the command that enrols, and does not stop."""
    from pathlib import Path

    from plumb import cli

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    for said in (readme, cli.build_parser().format_help()):
        assert "https://plumbspec.org" in said
        assert "plumb account open --email" in said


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


def test_a_service_that_cannot_be_reached_is_named_not_thrown(monkeypatch, capsys):
    """An address nobody answers at is a sentence and an exit code, never a traceback."""
    import urllib.error

    from plumb import cli

    def unreachable(request, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", unreachable)
    code = cli.main(["account", "open", "--email", "someone@example.org",
                     "--endpoint", "https://support.example.invalid/"])
    said = capsys.readouterr().err
    assert code == 2 and "unreachable" in said and "support.example.invalid" in said, said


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
