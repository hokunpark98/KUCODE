#!/usr/bin/env bash
# 1~6단계를 순서대로 실행한다. 로그는 data/logs/에 남는다.
# 사용: nohup ./run_all.sh [step5 worker 수] > /dev/null 2>&1 &
set -euo pipefail
cd "$(dirname "$0")"
WORKERS="${1:-12}"
LOG_DIR=data/logs
mkdir -p "$LOG_DIR"
export GIT_TERMINAL_PROMPT=0 PYTHONUNBUFFERED=1

run() {
  local name=$1; shift
  echo "[$(date '+%F %T')] start $name" | tee -a "$LOG_DIR/run_all.log"
  .venv/bin/python "$@" > "$LOG_DIR/$name.log" 2>&1
  echo "[$(date '+%F %T')] done  $name" | tee -a "$LOG_DIR/run_all.log"
}

run step1 step1_export_targets.py
run step2 step2_clone.py
run step3 step3_extract_units.py
run step4 step4_select_units.py
run step5 step5_generate_specs.py --workers "$WORKERS"
run step6 step6_export.py
