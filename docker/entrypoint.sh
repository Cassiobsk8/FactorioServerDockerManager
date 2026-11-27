#!/bin/sh
# Runs as root only long enough to fix volume ownership, then drops to PUID:PGID.
# Volumes created by older (root) versions of the image keep working.
set -e

PUID="${PUID:-845}"
PGID="${PGID:-845}"

if [ "$(id -u)" = "0" ]; then
    for dir in /app/data /app/logs /app/factorio; do
        mkdir -p "$dir"
        if [ "$(stat -c '%u:%g' "$dir")" != "$PUID:$PGID" ]; then
            chown -R "$PUID:$PGID" "$dir"
        fi
    done
    # backend/server.pid lives here.
    chown "$PUID:$PGID" /app/backend
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
fi

exec "$@"
