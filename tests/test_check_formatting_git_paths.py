# Copyright (C) 2026 Maxime P. DEMENTYEV
# SPDX-License-Identifier: GPL-3.0-only
# Unusual Git path tests: quoting, undecodable bytes, subdirectories — check_formatting project
"""Tests for file names that Git quotes or that are not valid UTF-8.

Git's line-oriented output C-quotes some names (non-ASCII ones by default,
and control characters, quotes and backslashes always) and prints raw bytes
under ``core.quotePath=false``.  A name lost while reading that output is a
false pass: the file is never checked and the run still exits 0.

Everything here runs against a real ``tmp_path`` Git repository: Git's own
output format is exactly what is under test.
"""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from check_formatting import cli as check_formatting

if TYPE_CHECKING:
    from pathlib import Path

_LATIN1_NAME = os.fsdecode(b"caf\xe9.sh")
_UNUSUAL_NAMES = [
    pytest.param("café.sh", id="non-ascii"),
    pytest.param("with space.sh", id="space"),
    pytest.param('quote".sh', id="double-quote"),
    pytest.param("back\\slash.sh", id="backslash"),
    pytest.param("tab\there.sh", id="tab"),
    pytest.param("new\nline.sh", id="newline"),
    pytest.param(" padded .sh ", id="surrounding-spaces"),
    pytest.param(_LATIN1_NAME, id="latin-1-bytes"),
]


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _init_repo(root: Path, *, quote_path: bool = True) -> None:
    root.mkdir(exist_ok=True)
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "test@example.com", cwd=root)
    _git("config", "user.name", "Test", cwd=root)
    _git("config", "core.quotePath", str(quote_path).lower(), cwd=root)
    (root / "baseline.txt").write_text("baseline\n")


def _commit_all(root: Path) -> None:
    _git("add", "-A", cwd=root)
    _git("commit", "-q", "-m", "initial", cwd=root)


# ---------------------------------------------------------------------------
# _detect_changed_files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("quote_path", [True, False], ids=["quoted", "raw"])
@pytest.mark.parametrize("name", _UNUSUAL_NAMES)
def test_detect_changed_files_finds_untracked_unusual_name(tmp_path: Path, name: str, quote_path: bool) -> None:
    _init_repo(tmp_path, quote_path=quote_path)
    _commit_all(tmp_path)
    (tmp_path / name).write_text("new\n")

    assert check_formatting._detect_changed_files(tmp_path) == [(tmp_path / name).resolve()]


@pytest.mark.parametrize("quote_path", [True, False], ids=["quoted", "raw"])
@pytest.mark.parametrize("name", _UNUSUAL_NAMES)
def test_detect_changed_files_finds_modified_unusual_name(tmp_path: Path, name: str, quote_path: bool) -> None:
    _init_repo(tmp_path, quote_path=quote_path)
    (tmp_path / name).write_text("old\n")
    _commit_all(tmp_path)
    (tmp_path / name).write_text("new\n")

    assert check_formatting._detect_changed_files(tmp_path) == [(tmp_path / name).resolve()]


def test_detect_changed_files_in_a_project_below_the_repository_root(tmp_path: Path) -> None:
    """Paths must be read relative to the project, and changes outside it are not its own."""
    project = tmp_path / "project"
    _init_repo(tmp_path)
    project.mkdir()
    (project / "tracked.sh").write_text("old\n")
    _commit_all(tmp_path)
    (project / "tracked.sh").write_text("new\n")
    (project / "untracked.sh").write_text("new\n")
    (tmp_path / "baseline.txt").write_text("changed\n")
    (tmp_path / "outside.sh").write_text("new\n")

    assert check_formatting._detect_changed_files(project) == [
        (project / "tracked.sh").resolve(),
        (project / "untracked.sh").resolve(),
    ]


def test_detect_changed_files_still_honours_gitignore(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / ".gitignore").write_text("ignored.sh\n")
    _commit_all(tmp_path)
    (tmp_path / "ignored.sh").write_text("new\n")

    assert check_formatting._detect_changed_files(tmp_path) == []


def test_detect_changed_files_fails_outside_a_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        check_formatting._detect_changed_files(tmp_path)

    assert exc_info.value.code == 1
    assert "git diff failed" in capsys.readouterr().out
