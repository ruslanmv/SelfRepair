"""Fixers' diffs have to be ones git can apply."""
from __future__ import annotations

import subprocess

import pytest

from selfrepair.fixers._diff import make_unified_diff
from selfrepair.worker.saved_fix import apply_diff


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (None, "one\ntwo\n"),  # new file
        ("", "one\n"),  # existing but empty
        ("one\n", "one\ntwo\n"),
        ("one", "one\ntwo"),  # no newline at the end
        ("one\ntwo\n", "one\n"),
    ],
)
def test_git_applies_the_diff(tmp_path, before, after):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    target = tmp_path / "pkg" / "a.txt"
    if before is not None:
        target.parent.mkdir()
        target.write_text(before)
    diff = make_unified_diff(file_path="pkg/a.txt", before=before or "", after=after)
    assert apply_diff(tmp_path, diff) is None
    assert target.read_text() == after


def test_no_change_is_no_diff():
    assert make_unified_diff(file_path="a", before="x", after="x") == ""
