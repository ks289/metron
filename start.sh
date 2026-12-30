#!/bin/sh
set -eu

cd -- "$(dirname -- "$0")"
export METRON_DATA_DIR="${METRON_DATA_DIR:-$HOME/metron-data}"

sync_required=true
for argument do
    case "$argument" in
        --offline|-h|--help) sync_required=false ;;
    esac
done

if [ "$sync_required" = true ]; then
    export METRON_GARMIN_API_KEY_FILE="${METRON_GARMIN_API_KEY_FILE:-$HOME/garmin-personal-api-key}"
    if [ ! -f "$METRON_GARMIN_API_KEY_FILE" ] || [ ! -r "$METRON_GARMIN_API_KEY_FILE" ]; then
        printf '%s\n' 'Garmin key file is unavailable. Set METRON_GARMIN_API_KEY_FILE or use ./start.sh --offline.' >&2
        exit 1
    fi
fi

exec uv run --locked metron start "$@"
