"""The wire as recorded: each file in ``wire_transcripts`` is one conversation, replayed against every registered worker.

The conformance tests say what a worker must do; these say what it must **say**, exactly. A line is ``{"send": message}``
or ``{"expect": message}``. A message names a worker's facts as ``"$name"`` (see ``Fixture.facts``), and ``"$handle"`` is
the mutant most recently named in an answer. An expected answer is exact in its keys and values, except that ``"*"``
accepts any value (a worker's own name, a message in words) and a key recorded as ``"?"`` may be absent. The same bytes
from a worker in every language is what makes "the same rules in every language" something a test can hold them to.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from wire_conformance import Wire, disagreement, resolve, snapshot
from wire_workers import WORKERS

RECORDED = sorted((Path(__file__).parent / "wire_transcripts").glob("*.jsonl"))


def _steps(path: Path) -> list:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_there_are_conversations_recorded():
    assert {path.stem for path in RECORDED} >= {"lifecycle", "unbuildable", "refusals", "cancel"}


@pytest.mark.parametrize("path", RECORDED, ids=lambda path: path.stem)
@pytest.mark.parametrize("worker", WORKERS, ids=lambda worker: worker.name)
def test_a_worker_says_what_was_recorded(worker, path, tmp_path):
    fixture = worker.fixture(tmp_path / "worker")
    before = snapshot(fixture)
    facts = fixture.facts()
    wire = Wire(worker.command(tmp_path / "worker"), tmp_path / "elsewhere", tmp_path / "stderr.log")
    try:
        for step in _steps(path):
            if "send" in step:
                wire.send(resolve(step["send"], facts))
                continue
            actual = wire.read()
            assert actual is not None, f"{path.stem}: the worker closed its output\n{wire.stderr()}"
            expected = resolve(step["expect"], facts)
            assert disagreement(expected, actual) is None, f"{path.stem}: {disagreement(expected, actual)}\nread {actual!r}"
            if "result" in actual and "mutant" in actual["result"]:
                facts["handle"] = actual["result"]["mutant"]
        assert wire.silent()
        assert wire.finish() == 0
    finally:
        wire.close()
    assert snapshot(fixture) == before


# ---- the matcher the recordings are held by: a loose one would pass every worker ------------------------------------------


@pytest.mark.parametrize("expected, actual", [
    ({"a": 1}, {"a": 1}), ({"a": "*"}, {"a": [1, 2]}), ({"a": 1, "b": "?"}, {"a": 1}), ({"a": 1, "b": "?"}, {"a": 1, "b": 9}),
    ({"a": 1}, {"a": 1, "_meta": {"x": 1}}), ([1, {"a": 2}], [1, {"a": 2}]), ("*", None), ({"a": {"b": "*"}}, {"a": {"b": 0}}),
])
def test_the_matcher_accepts_what_was_recorded_and_what_was_left_open(expected, actual):
    assert disagreement(expected, actual) is None


@pytest.mark.parametrize("expected, actual", [
    ({"a": 1}, {"a": 2}), ({"a": 1}, {}), ({"a": 1}, {"a": 1, "b": 2}), ({"a": 1}, [1]), ({"a": 1}, {"a": True}),
    ({"a": True}, {"a": 1}), ([1, 2], [1]), ([1], [1, 2]), ({"a": {"b": 1}}, {"a": {"b": 1, "c": 2}}), ({"a": "*"}, {}),
    ({"a": 1, "b": "?"}, {"a": 1, "b": 2, "c": 3}), ("x", "y"), ([], {}),
])
def test_the_matcher_refuses_everything_else(expected, actual):
    assert disagreement(expected, actual) is not None


def test_a_recorded_message_names_a_workers_facts():
    facts = {"scope": ["m"], "mutation": {"id": "x", "site": {"file": "f"}}}
    assert resolve({"a": ["$scope", "$mutation.site.file", "plain", 3]}, facts) == {"a": [["m"], "f", "plain", 3]}
