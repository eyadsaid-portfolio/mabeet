#!/bin/sh
# Start Mabeet on port 8080 (override with PORT=...).
set -e
cd "$(dirname "$0")"
[ -f data/mabeet.sqlite3 ] || python3 seed.py
exec python3 app.py
