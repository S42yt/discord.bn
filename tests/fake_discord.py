#!/usr/bin/env python3
"""A fake Discord for the end-to-end test: the gateway (wss://) and the REST API (https://) on one local port.

It plays a fixed script and records what the bot sends in a JSON log, which tests/e2e.sh checks.
Usage: fake_discord.py <port> <cert.pem> <key.pem> <log.json> [mode]   (mode: normal | badtoken)
"""
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import threading
import time

PORT = int(sys.argv[1])
CERT, KEY, LOG = sys.argv[2], sys.argv[3], sys.argv[4]
MODE = sys.argv[5] if len(sys.argv) > 5 else "normal"
TOKEN = "test-token"
lock = threading.Lock()
log = {"gateway": [], "rest": [], "errors": []}
state = {"connections": 0, "posted": 0}


def save():
    with open(LOG + ".tmp", "w") as f:
        json.dump(log, f, indent=1)
    os.replace(LOG + ".tmp", LOG)


def record(kind, item):
    with lock:
        log[kind].append(item)
        save()


def read_head(conn, buf):
    while b"\r\n\r\n" not in buf:
        chunk = conn.recv(65536)
        if not chunk:
            return None, b""
        buf += chunk
    head, rest = buf.split(b"\r\n\r\n", 1)
    return head.decode(), rest


class WS:
    def __init__(self, conn, rest):
        self.conn, self.buf = conn, rest

    def send_frame(self, op, payload, fin=True):
        b0 = (0x80 if fin else 0) | op
        n = len(payload)
        if n < 126:
            head = struct.pack("!BB", b0, n)
        elif n < 65536:
            head = struct.pack("!BBH", b0, 126, n)
        else:
            head = struct.pack("!BBQ", b0, 127, n)
        self.conn.sendall(head + payload)

    def send(self, obj, fragments=1):
        data = json.dumps(obj).encode()
        if fragments == 1:
            self.send_frame(1, data)
            return
        size = len(data) // fragments + 1
        parts = [data[i:i + size] for i in range(0, len(data), size)]
        for i, p in enumerate(parts):
            self.send_frame(1 if i == 0 else 0, p, fin=(i == len(parts) - 1))

    def recv(self, timeout):
        self.conn.settimeout(timeout)
        try:
            while True:
                if len(self.buf) >= 2:
                    b0, b1 = self.buf[0], self.buf[1]
                    n, at = b1 & 0x7F, 2
                    if n == 126:
                        n, at = struct.unpack("!H", self.buf[2:4])[0], 4
                    elif n == 127:
                        n, at = struct.unpack("!Q", self.buf[2:10])[0], 10
                    masked = b1 & 0x80
                    if not masked:
                        record("errors", "client frame not masked")
                    if len(self.buf) >= at + 4 + n:
                        mask = self.buf[at:at + 4]
                        payload = bytes(c ^ mask[i % 4] for i, c in enumerate(self.buf[at + 4:at + 4 + n]))
                        self.buf = self.buf[at + 4 + n:]
                        op = b0 & 0x0F
                        if op == 8:
                            code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 1005
                            return ("close", code)
                        if op == 9:
                            self.send_frame(10, payload)
                            continue
                        if op == 1:
                            return ("text", json.loads(payload))
                        continue
                chunk = self.conn.recv(65536)
                if not chunk:
                    return ("eof", None)
                self.buf += chunk
        except socket.timeout:
            return None


def gateway(conn, head, rest):
    key = [l.split(":", 1)[1].strip() for l in head.split("\r\n") if l.lower().startswith("sec-websocket-key")][0]
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode())
    ws = WS(conn, rest)
    with lock:
        state["connections"] += 1
        n = state["connections"]
    path = head.split(" ")[1]
    record("gateway", {"connection": n, "path": path})
    ws.send({"op": 10, "d": {"heartbeat_interval": 400}})
    first = ws.recv(5)
    if not first or first[0] != "text":
        record("errors", "connection %d: no identify or resume" % n)
        return
    msg = first[1]
    record("gateway", {"connection": n, "op": msg["op"], "d": msg["d"]})
    if MODE == "badtoken":
        ws.send_frame(8, struct.pack("!H", 4004) + b"Authentication failed.")
        return
    beats = 0
    ack = True

    def wait_beats(count, answer=True):
        nonlocal beats
        got = 0
        deadline = time.time() + 10
        while got < count and time.time() < deadline:
            m = ws.recv(2)
            if m is None:
                continue
            if m[0] != "text":
                return m
            record("gateway", {"connection": n, "op": m[1]["op"], "d": m[1]["d"]})
            if m[1]["op"] == 1:
                got += 1
                beats += 1
                if answer:
                    ws.send({"op": 11})
        return None

    user = {"id": "111", "username": "burnbot", "discriminator": "0", "bot": True, "global_name": None}
    if n == 1:
        if msg["op"] != 2 or msg["d"]["token"] != TOKEN:
            record("errors", "connection 1 did not identify with the token")
        ws.send({"op": 0, "s": 1, "t": "READY", "d": {"v": 10, "user": user, "session_id": "sess-1",
                 "resume_gateway_url": "wss://localhost:%d" % PORT, "application": {"id": "100"},
                 "guilds": [{"id": "200", "unavailable": True}]}})
        channels = [{"id": "300", "name": "general", "type": 0}] + [
            {"id": str(10_000 + i), "name": "channel-%d" % i, "type": 0, "topic": "x" * 40} for i in range(1500)]
        ws.send({"op": 0, "s": 2, "t": "GUILD_CREATE", "d": {"id": "200", "name": "Test Server", "member_count": 3,
                 "channels": channels, "roles": [{"id": "200", "name": "@everyone"}]}}, fragments=3)
        ws.send({"op": 0, "s": 3, "t": "MESSAGE_CREATE", "d": {"id": "700", "channel_id": "300", "guild_id": "200",
                 "content": "!ping hello  world", "author": {"id": "400", "username": "ada"},
                 "member": {"roles": [], "nick": "Ada"}}})
        wait_beats(2)
        ws.send({"op": 7, "d": None})
        wait_beats(0)
        time.sleep(1)
    elif n == 2:
        if msg["op"] != 6 or msg["d"].get("session_id") != "sess-1" or msg["d"].get("seq") != 3:
            record("errors", "connection 2 did not resume session sess-1 at 3: %r" % msg)
        ws.send({"op": 0, "s": 4, "t": "RESUMED", "d": {}})
        ws.send({"op": 0, "s": 5, "t": "INTERACTION_CREATE", "d": {"id": "500", "token": "tok-roll", "type": 2,
                 "application_id": "100", "guild_id": "200", "channel_id": "300",
                 "member": {"user": {"id": "400", "username": "ada"}, "permissions": "8"},
                 "data": {"name": "roll", "type": 1, "options": [{"name": "sides", "type": 4, "value": 20}]}}})
        ws.send({"op": 0, "s": 6, "t": "INTERACTION_CREATE", "d": {"id": "501", "token": "tok-vote", "type": 3,
                 "application_id": "100", "channel_id": "300", "user": {"id": "400", "username": "ada"},
                 "message": {"id": "601", "channel_id": "300", "author": user, "content": "vote?"},
                 "data": {"custom_id": "vote:yes", "component_type": 2}}})
        wait_beats(2, answer=False)
        m = ws.recv(5)
        record("gateway", {"connection": n, "after_zombie": m[0] if m else "timeout", "code": m[1] if m else None})
    else:
        if msg["op"] != 6 or msg["d"].get("seq") != 6:
            record("errors", "connection %d did not resume at 6: %r" % (n, msg))
        ws.send({"op": 0, "s": 7, "t": "RESUMED", "d": {}})
        ws.send({"op": 0, "s": 8, "t": "MESSAGE_CREATE", "d": {"id": "701", "channel_id": "300", "guild_id": "200",
                 "content": "!quit", "author": {"id": "400", "username": "ada"}}})
        m = wait_beats(50)
        record("gateway", {"connection": n, "end": m[0] if m else "timeout", "code": m[1] if m else None})


def respond(conn, status, body, chunked=False, extra=""):
    data = b"" if body is None else json.dumps(body).encode()
    reason = {200: "OK", 204: "No Content", 404: "Not Found", 429: "Too Many Requests"}.get(status, "OK")
    head = "HTTP/1.1 %d %s\r\nContent-Type: application/json\r\n%s" % (status, reason, extra)
    if chunked and data:
        half = len(data) // 2
        payload = b"%x\r\n%s\r\n%x\r\n%s\r\n0\r\n\r\n" % (half, data[:half], len(data) - half, data[half:])
        conn.sendall((head + "Transfer-Encoding: chunked\r\n\r\n").encode() + payload)
    else:
        conn.sendall((head + "Content-Length: %d\r\n\r\n" % len(data)).encode() + data)


def api(conn, head, rest):
    while True:
        lines = head.split("\r\n")
        method, path = lines[0].split(" ")[:2]
        headers = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
        n = int(headers.get("content-length", "0"))
        while len(rest) < n:
            rest += conn.recv(65536)
        body, rest = rest[:n], rest[n:]
        item = {"method": method, "path": path, "auth": headers.get("authorization"),
                "body": json.loads(body) if body else None}
        record("rest", item)
        if not path.startswith("/api/v10/"):
            respond(conn, 404, {"message": "404: Not Found", "code": 0})
        elif method == "POST" and path == "/api/v10/channels/300/messages":
            with lock:
                state["posted"] += 1
                first = state["posted"] == 1
            if first:
                respond(conn, 429, {"message": "You are being rate limited.", "retry_after": 0.3, "global": False},
                        extra="Retry-After: 1\r\nX-RateLimit-Remaining: 0\r\nX-RateLimit-Reset-After: 0.3\r\n")
            else:
                respond(conn, 200, {"id": "600", "channel_id": "300", "content": item["body"]["content"],
                                    "author": {"id": "111", "username": "burnbot", "bot": True}}, chunked=True)
        elif method == "PUT" and "/commands" in path:
            respond(conn, 200, item["body"], chunked=True)
        elif path.endswith("/callback") or "/reactions/" in path:
            respond(conn, 204, None)
        elif path == "/api/v10/channels/999/messages":
            respond(conn, 404, {"message": "Unknown Channel", "code": 10003})
        else:
            respond(conn, 404, {"message": "not in the fake", "code": 0})
        head, rest = read_head(conn, rest)
        if head is None:
            return


def handle(raw):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT, KEY)
    try:
        conn = ctx.wrap_socket(raw, server_side=True)
    except Exception as e:
        record("errors", "tls: %s" % e)
        return
    try:
        head, rest = read_head(conn, b"")
        if head is None:
            return
        if "upgrade: websocket" in head.lower():
            gateway(conn, head, rest)
        else:
            api(conn, head, rest)
    except Exception as e:
        record("errors", "handler: %r" % e)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT))
    srv.listen(16)
    save()
    while True:
        raw, _ = srv.accept()
        threading.Thread(target=handle, args=(raw,), daemon=True).start()


main()
