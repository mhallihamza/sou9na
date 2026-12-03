#!/usr/bin/env bash
set -euo pipefail

release=$(pwd -P)
root=$(cd ../.. && pwd -P)
exec 9>"$root/deploy.lock"
flock -w 120 9

for env_file in compose backend regisseur; do
  test -r "$root/config/$env_file.env"
done

compose() {
  local directory=$1
  shift
  (
    cd "$directory"
    timeout --kill-after=15s 5m podman compose --env-file "$root/config/compose.env" -p sou9na -f compose.yml "$@" 9>&-
  )
}

healthy() {
  for ((attempt=1; attempt<=24; attempt++)); do
    if curl -fsS --max-time 4 http://127.0.0.1:8000/health >/dev/null &&
       curl -fsS --max-time 4 http://127.0.0.1:3000/ >/dev/null &&
       listeners_ready; then
      return 0
    fi
    sleep 5
  done
  return 1
}

listeners_ready() {
  local port
  for port in 8100 8101 8102 8103 8104 8201 8202 8203 8204 8299; do
    timeout 2 bash -c 'exec 3<>"/dev/tcp/127.0.0.1/$1"' bash "$port" 2>/dev/null || return 1
  done
}

previous=$(readlink -f "$root/current" || true)
compose "$release" config --quiet
compose "$release" pull
# Apply the additive queue migration before starting the new worker.
compose "$release" run -T --rm --no-deps api python -c '
from contextlib import closing
from pathlib import Path
import db_cps
with closing(db_cps.connect()) as connection, connection.transaction():
    connection.execute("SELECT set_config(%s, %s, true)", ("lock_timeout", "5s"))
    connection.execute("SELECT pg_advisory_xact_lock(610071307)")
    connection.execute(Path("/app/02-backend/migrations/037_manual_pipeline.sql").read_text(encoding="utf-8"))
'
if compose "$release" up -d --force-recreate && healthy; then
  ln -sfn "$release" "$root/current.new"
  mv -Tf "$root/current.new" "$root/current"
else
  echo 'Sou9na failed its API or frontend health check.' >&2
  if [[ -n "$previous" && -f "$previous/compose.yml" ]]; then
    compose "$previous" up -d --force-recreate
    healthy
  else
    compose "$release" down
  fi
  exit 1
fi
