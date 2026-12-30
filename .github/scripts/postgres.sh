#!/usr/bin/env bash
# The PostgreSQL of one test group on a throw-away GitHub machine:
#   postgres.sh <image>
# 1. It need not survive a power cut, so it does not wait for the disk. Nothing else is different: the row locks and rules are the real ones.
# 2. pg_dump and pg_restore of exactly this version, from the same image (the machine has older ones), for the tests of the backup tool.
set -euo pipefail
image=$1
container=$(docker ps -q --filter "ancestor=$image")
docker exec "$container" psql -qXU silvix_ci -d silvix_test -c "ALTER SYSTEM SET fsync = off" -c "ALTER SYSTEM SET full_page_writes = off" \
  -c "ALTER SYSTEM SET synchronous_commit = off" -c "SELECT pg_reload_conf()" >/dev/null
bin="$RUNNER_TEMP/postgres-bin"; mkdir -p "$bin"
for program in pg_dump pg_restore; do
  printf '#!/bin/sh\nexec docker run --rm -i --network host --user "$(id -u):$(id -g)" -v /tmp:/tmp -v "$RUNNER_TEMP:$RUNNER_TEMP" -e PGHOST -e PGPORT -e PGUSER -e PGDATABASE -e PGPASSWORD --entrypoint %s %s "$@"\n' \
    "$program" "$image" > "$bin/$program"
  chmod 755 "$bin/$program"
  "$bin/$program" --version
done
echo "PG_BIN=$bin" >> "$GITHUB_ENV"
