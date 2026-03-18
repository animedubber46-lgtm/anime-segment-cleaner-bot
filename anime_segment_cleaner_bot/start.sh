#!/usr/bin/env bash
set -e

# Ensure MongoDB data directory exists
mkdir -p /tmp/mongodb_data

# Start MongoDB if not already running
if ! mongod --version > /dev/null 2>&1 || ! pgrep -x mongod > /dev/null; then
    echo "[start.sh] Starting MongoDB..."
    mongod --dbpath /tmp/mongodb_data \
           --bind_ip 127.0.0.1 \
           --port 27017 \
           --logpath /tmp/mongodb.log \
           --logappend \
           --fork
    sleep 2
    echo "[start.sh] MongoDB started."
else
    echo "[start.sh] MongoDB already running."
fi

# Run the bot
cd "$(dirname "$0")"
echo "[start.sh] Starting bot..."
exec python main.py
