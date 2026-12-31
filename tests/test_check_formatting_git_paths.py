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

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from check_formatting import cli as check_formatting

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


# ---------------------------------------------------------------------------
# _batched_git_diff_hunk_ranges
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("quote_path", [True, False], ids=["quoted", "raw"])
@pytest.mark.parametrize("name", _UNUSUAL_NAMES)
def test_hunk_ranges_are_found_for_an_unusual_name(tmp_path: Path, name: str, quote_path: bool) -> None:
    _init_repo(tmp_path, quote_path=quote_path)
    target = tmp_path / name
    target.write_text("one\ntwo\nthree\n")
    _commit_all(tmp_path)
    target.write_text("one\ntwo\nTHREE\n")

    assert check_formatting._batched_git_diff_hunk_ranges(tmp_path, [target]) == {target: [(3, 3)]}


def test_hunk_ranges_of_a_quoted_name_are_not_credited_to_the_previous_file(tmp_path: Path) -> None:
    """Otherwise a git-scoped --fix rewrites lines of the first file that never changed."""
    _init_repo(tmp_path)
    plain, quoted = tmp_path / "a.sh", tmp_path / "café.sh"
    for path in (plain, quoted):
        path.write_text("one\ntwo\nthree\n")
    _commit_all(tmp_path)
    plain.write_text("ONE\ntwo\nthree\n")
    quoted.write_text("one\ntwo\nTHREE\n")

    ranges = check_formatting._batched_git_diff_hunk_ranges(tmp_path, [plain, quoted])

    assert ranges == {plain: [(1, 1)], quoted: [(3, 3)]}


def test_hunk_ranges_survive_changed_content_that_is_not_utf8(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    target = tmp_path / "latin1.sh"
    target.write_bytes(b"one\ntwo\n")
    _commit_all(tmp_path)
    target.write_bytes(b"one\ncaf\xe9\n")

    assert check_formatting._batched_git_diff_hunk_ranges(tmp_path, [target]) == {target: [(2, 2)]}


# ---------------------------------------------------------------------------
# Backend output naming a file whose name is not valid UTF-8
# ---------------------------------------------------------------------------

_FAKE_SHELLCHECK = """\
#!/bin/sh
if [ "$1" = --version ]; then echo "version: 0.12.0"; exit 0; fi
for file; do printf '%s: a finding\\n' "$file"; done
exit 1
"""


def _run_cli_over_latin1_name(tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "shellcheck"
    fake.write_text(_FAKE_SHELLCHECK)
    fake.chmod(0o755)
    project = tmp_path / "project"
    _init_repo(project)
    (project / ".check_formatting.toml").write_text('checks = ["shell"]\n\n[shell]\nglobs = ["*.sh"]\n')
    _commit_all(project)
    (project / _LATIN1_NAME).write_text("echo\n")
    return subprocess.run(
        [sys.executable, "-m", "check_formatting", *arguments],
        cwd=project,
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(Path(check_formatting.__file__).parents[2]),
            "PYTHONIOENCODING": "utf-8:strict",
        },
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize("arguments", [(), ("--all",)], ids=["git-scoped", "all"])
def test_undecodable_name_in_backend_output_reaches_the_terminal(tmp_path: Path, arguments: tuple[str, ...]) -> None:
    result = _run_cli_over_latin1_name(tmp_path, *arguments)

    assert result.returncode == 1
    assert b"/caf\xe9.sh: a finding\n" in result.stdout
    assert b"1 checker(s) run, 0 passed, 1 failed" in result.stdout
    assert result.stderr == b""


def test_undecodable_name_in_backend_output_reaches_the_json_payload(tmp_path: Path) -> None:
    result = _run_cli_over_latin1_name(tmp_path, "--json")

    assert result.returncode == 1
    assert result.stderr == b""
    output = json.loads(result.stdout)["results"]["shell"]["output"]
    assert os.fsencode(output).endswith(b"/caf\xe9.sh: a finding\n")


_PRINT_LATIN1 = [sys.executable, "-c", r"import sys; sys.stdout.buffer.write(b'caf\xe9')"]


def test_captured_backend_output_keeps_undecodable_bytes(tmp_path: Path) -> None:
    assert check_formatting._fmt_stdout(_PRINT_LATIN1, tmp_path) == (0, os.fsdecode(b"caf\xe9"))
    assert check_formatting._run_capture_merged(_PRINT_LATIN1, tmp_path).stdout == os.fsdecode(b"caf\xe9")
