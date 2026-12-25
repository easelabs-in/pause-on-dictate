#!/usr/bin/env python3
"""Browser native messaging host for pause-on-dictate.

The browser starts this in two ways:

One message (chrome.runtime.sendNativeMessage):
    {"source": "meet", "on": true, "detail": "...", "action": "stop"?}
    Passed to the running service through its FIFO and saved for
    `pod doctor`. Replies {"ok": ...} and exits.

Connection (chrome.runtime.connectNative), first message {"type": "connect"}:
    Stays running while the browser is open and listens on a socket in
    BROWSERS_DIR named after the browser's process ID and its own (one per
    profile). The service sends a line, "pause", "resume" or "forget", to
    every socket there; it is passed to the extension, which pauses or
    resumes the tabs playing media, and the reply "ok COUNT" says how many
    media elements it touched. "mode pause|stop" sets what unmuting in Meet
    does; "mode ask" makes the extension report its own choice.
    Extensions that understand "mode" say {"modes": true} when connecting and
    get a socket ending in .mode.sock, so the top-bar icon can tell.

One message {"type": "mode", "mode": "pause"|"stop"}:
    The choice made in the popup, passed to the service to save and share.

The service runs this file too:
    native-host.py send CMD    send CMD to every connected browser and print
                               "PID COUNT" per browser that answered
"""
import json
import os
import re
import selectors
import socket
import struct
import sys
import time

RUNDIR = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/pause-on-dictate-{os.getuid()}"
BROWSERS_DIR = os.path.join(RUNDIR, "pause-on-dictate-browsers")
COMMANDS = ("pause", "resume", "forget", "mode pause", "mode stop", "mode ask")
TIMEOUT = 3  # seconds to wait for the extension to answer


def read_exact(n):
    # Unbuffered, so select() on stdin never misses data read ahead into a buffer.
    data = b""
    while len(data) < n:
        chunk = os.read(0, n - len(data))
        if not chunk:
            return None
        data += chunk
    return data


def read_message():
    raw = read_exact(4)
    if raw is None:
        return None
    (length,) = struct.unpack("=I", raw)
    body = read_exact(length) if length else b"{}"
    return None if body is None else json.loads(body)


def write_message(obj):
    data = json.dumps(obj).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


def save_status(msg):
    try:
        path = os.path.join(RUNDIR, "pause-on-dictate.extension-status")
        with open(path + ".tmp", "w") as f:
            json.dump({"time": time.time(), "on": msg["on"],
                       "detail": str(msg.get("detail", ""))[:100]}, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def one_message(msg):
    source, on = msg.get("source"), msg.get("on")
    if not (isinstance(source, str) and re.fullmatch(r"[a-z0-9_-]+", source)
            and isinstance(on, bool)):
        return write_message({"ok": False, "error": "bad message"})
    # "stop": pause and never resume (the extension's "Stop the music" mode).
    verb = "stop" if on and msg.get("action") == "stop" else ("on" if on else "off")
    if source != "doctor":
        save_status(msg)
    tell_service(f"{source} {verb}")


def tell_service(line):
    try:
        # O_NONBLOCK: fail at once (ENXIO) instead of hanging if the service is down.
        fd = os.open(os.path.join(RUNDIR, "pause-on-dictate.fifo"), os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, f"{line}\n".encode())
        os.close(fd)
        write_message({"ok": True})
    except OSError as e:
        write_message({"ok": False, "error": f"pause-on-dictate not running ({e.strerror})"})


def saved_mode():
    """The service's Meet mode, or None if it has none or is not running."""
    try:
        with open(os.path.join(RUNDIR, "pause-on-dictate.status")) as f:
            mode = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line).get("MEET_MODE")
    except OSError:
        return None
    return mode if mode in ("pause", "stop") else None


def ask_extension(cmd, next_id):
    """Send a command to the extension and wait for its answer."""
    write_message({"id": next_id, "cmd": cmd})
    deadline = time.monotonic() + TIMEOUT
    sel = selectors.DefaultSelector()
    sel.register(0, selectors.EVENT_READ)
    while (left := deadline - time.monotonic()) > 0:
        if not sel.select(left):
            break
        msg = read_message()
        if msg is None:
            sys.exit(0)  # browser closed
        if msg.get("id") == next_id:
            return int(msg.get("count", 0))
    return None


def stay_connected(modes):
    os.makedirs(BROWSERS_DIR, mode=0o700, exist_ok=True)
    # The browser starts this process, so the parent is the browser. Its PID
    # is also in the name of its media player (chromium.instancePID), which
    # lets the service leave that player to the extension.
    # One helper per browser profile, so the name also carries our own PID.
    path = os.path.join(BROWSERS_DIR, f"{os.getppid()}-{os.getpid()}{'.mode' if modes else ''}.sock")
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(4)
    write_message({"connected": True, "mode": saved_mode()})

    sel = selectors.DefaultSelector()
    sel.register(0, selectors.EVENT_READ, "browser")
    sel.register(server, selectors.EVENT_READ, "service")
    next_id = 0
    try:
        while True:
            for key, _ in sel.select():
                if key.data == "browser":
                    if read_message() is None:
                        return  # browser closed: stdin ended
                    continue  # nothing else is expected outside a request
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(1)
                    try:
                        cmd = conn.recv(64).decode().strip()
                    except OSError:
                        continue
                    if cmd not in COMMANDS:
                        conn.sendall(b"error unknown command\n")
                        continue
                    next_id += 1
                    count = ask_extension(cmd, next_id)
                    conn.sendall(b"error no answer\n" if count is None else f"ok {count}\n".encode())
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def send(cmd):
    """Service side: send cmd to every connected browser."""
    try:
        names = os.listdir(BROWSERS_DIR)
    except FileNotFoundError:
        return
    for name in names:
        if not name.endswith(".sock"):
            continue
        path = os.path.join(BROWSERS_DIR, name)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(TIMEOUT + 1)
                s.connect(path)
                s.sendall(f"{cmd}\n".encode())
                answer = s.recv(64).decode().split()
        except ConnectionRefusedError:
            os.unlink(path)  # left behind by a browser that crashed
            continue
        except OSError:
            continue
        if answer[:1] == ["ok"]:
            print(name.split("-")[0], answer[1])


def main():
    if sys.argv[1:2] == ["send"]:
        if len(sys.argv) == 3 and sys.argv[2] in COMMANDS:
            return send(sys.argv[2])
        sys.exit(f"usage: {sys.argv[0]} send {'|'.join(COMMANDS)}")
    msg = read_message()
    if msg is None:
        return
    if msg.get("type") == "connect":
        return stay_connected(msg.get("modes") is True)
    if msg.get("type") == "mode":
        if msg.get("mode") in ("pause", "stop"):
            return tell_service(f"set MEET_MODE {msg['mode']}")
        return write_message({"ok": False, "error": "bad message"})
    one_message(msg)


if __name__ == "__main__":
    main()
