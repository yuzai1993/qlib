#!/usr/bin/env bash
# 导入当日 QMT 回执（工作日盘后由 crontab 调用）
# 用法：bash live_trading/run_import_cron.sh [config_id]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHON="${QLIB_LIVE_PYTHON:-/opt/anaconda3/envs/qlib/bin/python}"
CONFIG_ID="${1:-${LIVE_CONFIG_ID:-${QLIB_LIVE_CONFIG_ID:-alla_v2_top5d1f100_tb382_postclose_real_active}}}"

# cron 环境无交互 shell；密钥放 ~/.qlib_live_env（sh 语法，勿进 git）
# 注意不要 source ~/.zshrc——它是 zsh 专用（oh-my-zsh），bash 下会中途退出
# shellcheck disable=SC1090
[[ -f "$HOME/.qlib_live_env" ]] && source "$HOME/.qlib_live_env"

if [[ -f "${SCRIPT_DIR}/scripts/ensure_bridge_mount.sh" ]]; then
    bash "${SCRIPT_DIR}/scripts/ensure_bridge_mount.sh"
fi

mkdir -p "${SCRIPT_DIR}/logs"
LOG_FILE="${SCRIPT_DIR}/logs/${CONFIG_ID}_import_cron.log"
LOCK_ROOT="${SCRIPT_DIR}/.locks"
LOCK_DIR="${LOCK_ROOT}/${CONFIG_ID}_import.lock"
mkdir -p "$LOCK_ROOT"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    echo "another import job holds $LOCK_DIR" >&2
    exit 75
fi
finish_job() {
    job_status=$?
    trap - EXIT
    rmdir "$LOCK_DIR" 2>/dev/null || :
    echo "===== $(date '+%Y-%m-%d %H:%M:%S') exit status=${job_status} =====" \
        >>"$LOG_FILE" 2>&1 || :
    exit "$job_status"
}
trap finish_job EXIT

{
    echo "===== $(date '+%Y-%m-%d %H:%M:%S') import fills ====="
    cd "$PROJECT_ROOT"
    "$PYTHON" live_trading/scripts/with_strategy_lock.py --config "$CONFIG_ID" -- \
        "$PYTHON" live_trading/scripts/run_import_fills.py --config "$CONFIG_ID"
} >>"$LOG_FILE" 2>&1
