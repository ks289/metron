#!/bin/sh
set -eu

cd -- "$(dirname -- "$0")"
export METRON_DATA_DIR="${METRON_DATA_DIR:-$HOME/metron-data}"

if [ -z "${METRON_GARMIN_API_KEY_FILE:-}" ] && [ -r "$HOME/garmin-personal-api-key" ]; then
    export METRON_GARMIN_API_KEY_FILE="$HOME/garmin-personal-api-key"
fi

exec uv run --locked metron start "$@"
