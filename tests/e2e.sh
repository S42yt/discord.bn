#!/bin/sh
# Runs tests/e2e/bot.bn natively against a fake Discord (tests/fake_discord.py) on localhost, over TLS with a
# certificate made for the run, and checks what the bot did. Needs python3 (or $PYTHON) and openssl.
set -eu
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1
work=$(mktemp -d)
if command -v cygpath >/dev/null 2>&1; then
    work=$(cygpath -m "$work")
fi
fake=
trap 'kill $fake 2>/dev/null || true; rm -rf "$work"' EXIT
quiet() {
    if ! "$@" > "$work/cmd.log" 2>&1; then
        echo "e2e: $1 failed:"
        cat "$work/cmd.log"
        exit 1
    fi
}
quiet openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=test ca" -keyout "$work/ca.key" -out "$work/ca.pem"
quiet openssl req -newkey rsa:2048 -nodes -subj "/CN=localhost" -keyout "$work/srv.key" -out "$work/srv.csr"
printf 'subjectAltName=DNS:localhost\n' > "$work/ext"
quiet openssl x509 -req -in "$work/srv.csr" -CA "$work/ca.pem" -CAkey "$work/ca.key" -CAcreateserial -days 1 -extfile "$work/ext" -out "$work/srv.pem"
quiet burn build tests/e2e/bot.bn -o "$work/bot"
port=${E2E_PORT:-8444}
check() {
    if ! grep -qF -- "$1" "$work/out"; then
        echo "e2e: missing \"$1\" in the bot's output:"
        cat "$work/out"
        exit 1
    fi
}
run() {
    "${PYTHON:-python3}" tests/fake_discord.py "$port" "$work/srv.pem" "$work/srv.key" "$work/log.json" "$1" &
    fake=$!
    sleep 1
    status=0
    SSL_CERT_FILE="$work/ca.pem" DISCORD_TOKEN=test-token DISCORD_API_BASE="https://localhost:$port/api/v10" \
        DISCORD_GATEWAY_URL="wss://localhost:$port/?v=10&encoding=json" "$work/bot" > "$work/out" 2>&1 &
    bot=$!
    (sleep 60 && kill $bot 2>/dev/null && echo "e2e: the bot did not stop within 60 seconds" >> "$work/out") > /dev/null 2>&1 &
    watchdog=$!
    wait $bot || status=$?
    kill $watchdog 2>/dev/null || true
    kill $fake 2>/dev/null || true
    wait $fake 2>/dev/null || true
}
run normal
[ "$status" = 0 ] || { echo "e2e: the bot exited with $status"; cat "$work/out"; exit 1; }
check "ready as burnbot in 1 servers"
check "guild Test Server with 1501 channels, general is 300"
check 'ping from Ada with ["hello", "world"]'
check "sent 600: Pong! hello world"
check "expected error 404 10003"
check "roll 20 by ada, admin true"
check "button vote:yes on 601"
check "no heartbeat answer, reconnecting"
check "stopped"
"${PYTHON:-python3}" - "$work/log.json" <<'PY'
import json, sys
log = json.load(open(sys.argv[1]))
assert log["errors"] == [], log["errors"]
calls = [(r["method"], r["path"]) for r in log["rest"]]
for want in [("PUT", "/api/v10/applications/100/guilds/200/commands"),
             ("PUT", "/api/v10/channels/300/messages/700/reactions/%F0%9F%91%8D/@me"),
             ("POST", "/api/v10/interactions/500/tok-roll/callback"),
             ("POST", "/api/v10/interactions/501/tok-vote/callback")]:
    assert want in calls, (want, calls)
assert calls.count(("POST", "/api/v10/channels/300/messages")) == 2, "the 429 was not retried once"
assert all(r["auth"] == "Bot test-token" for r in log["rest"])
resumes = [g for g in log["gateway"] if g.get("op") == 6]
assert [g["d"]["seq"] for g in resumes] == [3, 6], resumes
PY
run badtoken
[ "$status" = 1 ] || { echo "e2e: with a wrong token the bot exited with $status, not 1"; cat "$work/out"; exit 1; }
check "the token is not valid (close code 4004)"
echo "e2e: all checks passed"
