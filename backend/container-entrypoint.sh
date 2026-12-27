#!/bin/sh
set -eu

# Compose bind mounts replace the image's /app/data permissions.
mkdir -p /app/data
chown -R --no-dereference appuser:appuser /app/data
exec gosu appuser "$@"
