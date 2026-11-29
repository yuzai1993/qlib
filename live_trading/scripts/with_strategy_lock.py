#!/usr/bin/env python3
"""Run a pipeline command while holding the configuration's strategy lock."""

import argparse
import os
from pathlib import Path
import re
import sys

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from live_trading.modules.strategy_lock import LOCK_FD_ENV, StrategyLockError, strategy_lock


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--verify", action="store_true", help="validate inherited ownership without executing")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.config):
        parser.error("invalid config identifier")
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not args.verify and not command:
        parser.error("a command after -- is required")
    try:
        with (args.project_root / "live_trading/configs" / (args.config + ".yaml")).open() as stream:
            config = yaml.safe_load(stream)
        strategy_id = config["live"]["strategy_id"]
        if args.verify and LOCK_FD_ENV not in os.environ:
            raise StrategyLockError("inherited strategy lock is required")
        with strategy_lock(strategy_id, args.project_root / "live_trading/.locks"):
            if args.verify:
                return 0
            os.execvpe(command[0], command, os.environ)
    except (StrategyLockError, OSError, KeyError, TypeError, yaml.YAMLError) as exc:
        print(f"strategy lock refused: {exc}", file=sys.stderr)
        return 75


if __name__ == "__main__":
    raise SystemExit(main())
