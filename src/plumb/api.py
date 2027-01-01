"""What the command and the agent's tools both ask (`dev00-1-7`): a board, kept as the last one, and one
story read back from it. Neither interface holds logic of its own about either.
"""
from __future__ import annotations

import json
from dataclasses import replace
from io import StringIO
from pathlib import Path

from plumb import boardtext, runs
from plumb.boarding import Ask, Boarded, CannotBoard, board
from plumb.config import Config, InvalidConfig


class PlumbError(Exception):
    """A question that cannot be answered: no folder, no config, no board."""


class StoryNotFound(PlumbError):
    """Story ID not found on the board."""


def board_and_keep(ask: Ask, **how) -> Boarded:
    """:func:`~plumb.boarding.board`, keeping what a run observed as the project's last board.

    A board derived from manifests ran nothing and is not kept. A run that cannot board leaves no
    older one to be read as the last.
    """
    if ask.manifests:
        return board(ask, **how)
    try:
        root = Config.find(ask.project or ".").root
    except InvalidConfig:
        return board(ask, **how)    # which says what is wrong in the board's own words
    began, kept = runs.kept_name(root), runs.kept_new(root)
    try:
        boarded = board(replace(ask, keep_at=str(kept)), **how)
    except CannotBoard:
        runs.unkeep_if_unchanged(root, began)
        raise
    if kept.is_file():
        runs.keep(root, kept)
    else:
        runs.unkeep_if_unchanged(root, began)
    return boarded


def run_board(*, project: str = ".", scope: str | None = None) -> str:
    """A board of ``project`` as text, for a caller with no streams of its own to give the run."""
    if not Path(project).is_dir():
        raise PlumbError(f"{project} is not a folder")
    said = StringIO()
    try:
        boarded = board_and_keep(Ask(project=project, scope=scope or None),
                                 say=lambda line: said.write(line + "\n"), chatter=said)
    except CannotBoard as bad:
        said.write(f"{bad}\n")
        tail = "\n".join(said.getvalue().strip().splitlines()[-30:])
        raise PlumbError(tail) from bad
    return boardtext.text(boarded.board).rstrip("\n")


def get_story(*, project: str = ".", story_id: str) -> str:
    """One story of the last board kept. Runs nothing."""
    if not Path(project).is_dir():
        raise PlumbError(f"{project} is not a folder")
    try:
        kept = runs.kept(Config.find(project).root)
    except InvalidConfig as bad:
        raise PlumbError(str(bad)) from bad
    if kept is None:
        raise PlumbError(f"no board has been run for {project} yet — call `board` first (from a "
                         "shell, `plumb board`); a story is read from the last board and runs nothing")
    try:
        boarded = board(Ask(project=project, manifests=(str(kept),)), say=lambda line: None)
    except CannotBoard as bad:
        raise PlumbError(str(bad)) from bad
    stories = boarded.board.as_dict()["stories"]
    if story_id not in stories:
        available = ", ".join(sorted(stories)) or "no stories"
        raise StoryNotFound(f"{story_id} is not on the last board. It carries: {available}")
    return _render_story(story_id, stories[story_id])


def _render_story(wanted: str, story: dict) -> str:
    """One story from the board's JSON, in the board's own words, a line per fact."""
    achieved = ", ".join(story.get("achieved") or []) or "none"
    lines = [f"{wanted} — {story.get('label') or story.get('status')} (reached: {achieved})"]
    for condition in story.get("conditions") or []:
        lines.append(f"  [{condition['code']}] {condition.get('what', '')}")
        if condition.get("next_step"):
            lines.append(f"      next · {condition['next_step']}")
    evidence = story.get("evidence") or []
    lines.append(f"evidence — {len(evidence)} citing test(s):")
    for cited in evidence:
        through = ", ".join(cited.get("entered_through") or []) or "-"
        lines.append(f"  {cited.get('result')} · {cited.get('depth')} · {cited.get('grounding')} · "
                     f"through {through} · {cited.get('test')}"
                     + (f" · case {cited['case']}" if cited.get("case") else ""))
    if story.get("mutation"):
        lines.append(f"mutation — {json.dumps(story['mutation'], ensure_ascii=False)}")
    return "\n".join(lines)
