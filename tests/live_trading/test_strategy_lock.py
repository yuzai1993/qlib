"""Different config names must serialize writes to the same strategy ledger."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from live_trading.modules.strategy_lock import StrategyLockError, strategy_lock


ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "live_trading/scripts/with_strategy_lock.py"


def _child(lock_root, *, pass_fds=(), env=None):
    return subprocess.run(
        [sys.executable, "-c",
         "import sys; from live_trading.modules.strategy_lock import strategy_lock, StrategyLockError; "
         "\ntry:\n with strategy_lock('same', sys.argv[1]): print('locked')"
         "\nexcept StrategyLockError as exc: print(str(exc)); sys.exit(75)", str(lock_root)],
        cwd=ROOT, env=env, pass_fds=pass_fds, capture_output=True, text=True, check=False,
    )


def test_strategy_lock_blocks_independent_process_and_releases(tmp_path, monkeypatch):
    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    with strategy_lock("same", tmp_path):
        # Environment alone cannot inherit a closed/non-inherited descriptor.
        env = dict(os.environ)
        env.pop("QLIB_STRATEGY_LOCK_FD", None)
        blocked = _child(tmp_path, env=env)
        assert blocked.returncode == 75
        assert "strategy_same.lock" in blocked.stdout
    assert _child(tmp_path).returncode == 0


def test_strategy_lock_nested_context_preserves_outer_lock(tmp_path, monkeypatch):
    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    with strategy_lock("same", tmp_path) as fd:
        with strategy_lock("same", tmp_path):
            assert os.fstat(fd).st_ino == (tmp_path / "strategy_same.lock").stat().st_ino
        env = dict(os.environ)
        env.pop("QLIB_STRATEGY_LOCK_FD", None)
        assert _child(tmp_path, env=env).returncode == 75
    assert "QLIB_STRATEGY_LOCK_FD" not in os.environ


def test_strategy_lock_inherited_fd_allows_child_without_releasing_parent(tmp_path, monkeypatch):
    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    with strategy_lock("same", tmp_path) as fd:
        assert _child(tmp_path, pass_fds=(fd,)).returncode == 0
        env = dict(os.environ)
        env.pop("QLIB_STRATEGY_LOCK_FD", None)
        assert _child(tmp_path, env=env).returncode == 75


def test_forged_inheritance_does_not_bypass_an_existing_lock(tmp_path, monkeypatch):
    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    with strategy_lock("same", tmp_path):
        with (tmp_path / "strategy_same.lock").open("r+") as fake:
            env = dict(os.environ, QLIB_STRATEGY_LOCK_FD=str(fake.fileno()))
            assert _child(tmp_path, pass_fds=(fake.fileno(),), env=env).returncode == 75


def test_wrong_inherited_file_or_strategy_is_rejected(tmp_path, monkeypatch):
    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    with strategy_lock("other", tmp_path) as fd:
        result = _child(tmp_path, pass_fds=(fd,))
        assert result.returncode == 75
        assert "inherited" in result.stdout


@pytest.mark.parametrize("value", ["../escape", "", "s/a"])
def test_strategy_lock_rejects_unsafe_identifier(tmp_path, value):
    with pytest.raises(StrategyLockError):
        with strategy_lock(value, tmp_path):
            pass
    assert not list(tmp_path.iterdir())


def test_helper_serializes_different_configs_of_same_strategy(tmp_path, monkeypatch):
    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    root = tmp_path / "repo"
    configs = root / "live_trading/configs"
    configs.mkdir(parents=True)
    for name in ("old", "new"):
        (configs / (name + ".yaml")).write_text("live:\n  strategy_id: same\n")
    ready = tmp_path / "ready"
    first = subprocess.Popen(
        [sys.executable, str(HELPER), "--project-root", str(root), "--config", "old", "--",
         sys.executable, "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('ready'); input()", str(ready)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        import time
        deadline = time.monotonic() + 5
        while not ready.exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), first.communicate(timeout=1)
        result = subprocess.run(
            [sys.executable, str(HELPER), "--project-root", str(root), "--config", "new", "--",
             sys.executable, "-c", "print('should not run')"], capture_output=True, text=True,
        )
        assert result.returncode == 75
        assert "should not run" not in result.stdout
    finally:
        first.communicate("\n", timeout=5)


def test_import_cli_refuses_lock_before_opening_ledger(tmp_path, monkeypatch):
    from live_trading.scripts import run_import_fills as cli

    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    config = {"live": {"strategy_id": "same", "bridge_root": str(tmp_path / "bridge")},
              "storage": {"db_path": str(tmp_path / "should-not-exist.db")}}
    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(cli, "load_live_config", lambda *a: config)
    monkeypatch.setattr(sys, "argv", ["run_import_fills.py", "--config", "different"])
    with strategy_lock("same", tmp_path / "live_trading/.locks"):
        os.environ.pop("QLIB_STRATEGY_LOCK_FD")
        with pytest.raises(SystemExit) as error:
            cli.main()
        assert error.value.code == 75
    assert not (tmp_path / "should-not-exist.db").exists()


def test_postclose_holds_strategy_lock_across_nested_import_and_later_stages(tmp_path, monkeypatch):
    import shutil
    import time

    monkeypatch.delenv("QLIB_STRATEGY_LOCK_FD", raising=False)
    root = tmp_path / "repo"
    live = root / "live_trading"
    (live / "scripts").mkdir(parents=True)
    (live / "modules").mkdir()
    (live / "configs").mkdir()
    for path in ("modules/strategy_lock.py", "scripts/with_strategy_lock.py", "run_postclose_cron.sh",
                 "run_import_cron.sh", "run_publish_cron.sh"):
        shutil.copy2(ROOT / "live_trading" / path, live / path)
    for name in ("old", "new"):
        (live / "configs" / (name + ".yaml")).write_text("live:\n  strategy_id: same\n")
    (live / "scripts/run_import_fills.py").write_text(
        "import os,sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).resolve().parents[2])); "
        "from live_trading.modules.strategy_lock import strategy_lock; "
        "\nwith strategy_lock('same', Path('live_trading/.locks')): Path('imported').touch()\n")
    (live / "scripts/run_publish_signals.py").write_text("from pathlib import Path; Path('published').touch()\n")
    (live / "scripts/refresh_stock_names.py").write_text("pass\n")
    (live / "scripts/append_exposure_research.py").write_text("pass\n")
    stage = live / "run_monitor_cron.sh"
    stage.write_text("#!/usr/bin/env bash\nif [[ $1 == postmarket ]]; then touch ready; read -r release; fi\n")
    stage.chmod(0o755)
    update = root / "scripts/data_collector/tushare/run_update_to_bin.sh"
    update.parent.mkdir(parents=True)
    update.write_text("#!/usr/bin/env bash\nexit 0\n")
    update.chmod(0o755)
    binary = tmp_path / "bin"
    binary.mkdir()
    caffeinate = binary / "caffeinate"
    caffeinate.write_text('#!/usr/bin/env bash\nshift\nexec "$@"\n')
    caffeinate.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path / "empty-home"), QLIB_LIVE_PYTHON=sys.executable,
               PATH=str(binary) + os.pathsep + os.environ["PATH"])
    first = subprocess.Popen(["bash", str(live / "run_postclose_cron.sh"), "old"], cwd=root, env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 5
        while not (root / "ready").exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert (root / "ready").exists(), first.communicate(timeout=1)
        assert (root / "imported").exists()
        result = subprocess.run(["bash", str(live / "run_publish_cron.sh"), "new", "2026-11-30"],
                                cwd=root, env=env, capture_output=True, text=True)
        assert result.returncode == 75
        assert not (root / "published").exists()
        assert (live / ".locks/old_postclose.lock").exists()
    finally:
        first.communicate("\n", timeout=5)
    assert first.returncode == 0
    assert not (live / ".locks/old_postclose.lock").exists()
