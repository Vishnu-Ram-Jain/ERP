#!/usr/bin/env bash
# Runs an installation command with a time limit, and tries again when a download fails or hangs:
#   install.sh <seconds> <command…>
# For installing dependencies and browsers only. Never use it for tests: a test is never run again
# to make it pass.
set -u
limit=$1; shift
for attempt in 1 2 3; do
  timeout --kill-after=10 "$limit" "$@" && exit 0
  echo "::warning::Installation attempt $attempt failed or took longer than $limit seconds: $*"
  sleep $((attempt * 5))
done
echo "::error::Installation failed three times: $*"
exit 1
