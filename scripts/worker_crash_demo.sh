#!/usr/bin/env bash
# Lease recovery demo. Usage: scripts/worker_crash_demo.sh kill|pause
# kill  = the worker crashes; another worker must finish its job.
# pause = the worker freezes and wakes up late; its stale result must be ignored.
# Needs WORKER_DELAY_SECONDS=10 and LEASE_SECONDS=15.
MODE=${1:-kill}
DC="docker compose --profile cluster"
set -a; source .env; set +a

show() {
  echo "--- $(date +%T) $1"
  $DC exec -T yb1 bin/ysqlsh -h yb1 -U yugabyte -d yugabyte -c \
    "SELECT status,worker_id,attempts,lease_until::time(0),now()::time(0) AS db_now FROM backup_jobs WHERE file_id='$FID'"
}

FID=$(echo "worker $MODE test $RUN_ID $(date)" | curl -s -X POST "http://localhost:8000/files?owner_name=Assylzhan" \
  -H "X-Admin-Token: $ADMIN_TOKEN" -F "file=@-;filename=worker-$MODE.txt" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['file_id'])")
echo "=== $MODE experiment, file $FID"

for _ in $(seq 20); do
  W=$($DC exec -T yb1 bin/ysqlsh -h yb1 -U yugabyte -d yugabyte -Atc \
    "SELECT worker_id FROM backup_jobs WHERE file_id='$FID' AND status='RUNNING'")
  [ -n "$W" ] && break
  sleep 0.5
done
[ -n "$W" ] || { echo "No worker claimed the job"; exit 1; }

show "job claimed by $W"
$DC "$MODE" "backup-$W"
echo "$(date +%T) $MODE sent to $W"
for i in $(seq 8); do
  sleep 5
  show "waiting"
  [ "$MODE" = pause ] && [ "$i" = 4 ] && $DC unpause "backup-$W" && echo "$(date +%T) $W woke up"
done
[ "$MODE" = kill ] && $DC start "backup-$W"
echo "=== WORKER LOGS"
$DC logs --since 3m --no-color backup-worker-1 backup-worker-2 | grep "$FID\|ignored\|starting"
