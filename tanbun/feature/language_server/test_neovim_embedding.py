"""Neovimがある環境で、実LSPと一覧の操作・適用・Undoを通して検証する."""

import os
import subprocess  # noqa: S404
import sys
from pathlib import Path
from shutil import which

import pytest


@pytest.mark.skipif(which("nvim") is None, reason="Neovim is not installed")
def test_neovim_review_selection_apply_cancel_undo_and_stale_guard(tmp_path):
    """設定・キャッシュは一時ディレクトリに隔離し、利用者の設定を読み込まない."""
    directory = Path(__file__).with_name("neovim")
    executable = which("nvim")
    assert executable
    result = subprocess.run(  # noqa: S603 -- fixed test script and trusted local executable
        [
            executable,
            "--headless",
            "-u",
            "NONE",
            "-i",
            "NONE",
            "-l",
            str(directory / "test_embedding.lua"),
        ],
        cwd=Path(__file__).resolve().parents[3],
        env={
            **os.environ,
            "TANBUN_REVIEW_MODULE": str(directory / "embedding.lua"),
            "TANBUN_REVIEW_TEST_DIR": str(tmp_path),
            "TANBUN_TEST_PYTHON": sys.executable,
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "NVIM_LOG_FILE": str(tmp_path / "nvim.log"),
        },
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Neovim embedding review passed" in result.stdout + result.stderr
