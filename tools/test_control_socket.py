"""The control socket over real connections: who gets in with and without SAVAGEWIND_CONTROL_TOKEN (make test-control-socket)."""
import os
import socket
import subprocess
import sys
import time

binary = sys.argv[1]
TOKEN = "0123456789abcdefTOKEN"
failures = 0


def check(name, condition, detail=""):
    global failures
    print(("ok   " if condition else "FAIL ") + name + (" " + detail if detail and not condition else ""))
    failures += not condition


def start(env):
    full = {k: v for k, v in os.environ.items() if not k.startswith("SAVAGEWIND_")}
    full.update(env)
    proc = subprocess.Popen([binary], env=full, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    line = proc.stdout.readline().strip()
    return proc, line


def talk(host, port, lines):
    with socket.create_connection((host, port), timeout=3) as conn:
        conn.sendall("".join(line + "\n" for line in lines).encode())
        conn.shutdown(socket.SHUT_WR)
        data = b""
        try:
            while chunk := conn.recv(4096):
                data += chunk
        except (ConnectionResetError, socket.timeout):
            pass
    return data.decode().splitlines()


def lan_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return probe.getsockname()[0]


lan = lan_address()

proc, line = start({"SAVAGEWIND_CONTROL": "7801"})
check("loopback without token opens", line == "endpoint=1", line)
check("loopback without token runs commands", talk("127.0.0.1", 7801, ["echo a b"]) == ['{"ok":true,"data":{"argc":3}}'])
try:
    talk(lan, 7801, ["echo"])
    check("loopback socket is not reachable on the LAN address", False)
except OSError:
    check("loopback socket is not reachable on the LAN address", True)
proc.kill()

proc, line = start({"SAVAGEWIND_CONTROL": "7802", "SAVAGEWIND_CONTROL_BIND": "0.0.0.0"})
check("LAN bind without token refuses to open", line == "endpoint=0", line)
proc.wait()

proc, line = start({"SAVAGEWIND_CONTROL": "7803", "SAVAGEWIND_CONTROL_BIND": "0.0.0.0", "SAVAGEWIND_CONTROL_TOKEN": "short"})
check("short token refuses to open", line == "endpoint=0", line)
proc.wait()

proc, line = start({"SAVAGEWIND_CONTROL": "7804", "SAVAGEWIND_CONTROL_BIND": "not-an-ip", "SAVAGEWIND_CONTROL_TOKEN": TOKEN})
check("invalid bind address refuses to open", line == "endpoint=0", line)
proc.wait()

proc, line = start({"SAVAGEWIND_CONTROL": "7805", "SAVAGEWIND_CONTROL_BIND": "0.0.0.0", "SAVAGEWIND_CONTROL_TOKEN": TOKEN})
check("LAN bind with token opens", line == "endpoint=1", line)
time.sleep(0.1)
check("no token: closed with no reply", talk(lan, 7805, ["echo a", "echo b"]) == [])
check("wrong token: closed with no reply", talk(lan, 7805, ["auth " + TOKEN[:-1] + "X", "echo"]) == [])
check("token prefix only: closed", talk(lan, 7805, ["auth " + TOKEN[:-1], "echo"]) == [])
check("token with suffix: closed", talk(lan, 7805, ["auth " + TOKEN + "x", "echo"]) == [])
check("oversized first line: closed", talk(lan, 7805, ["auth " + "A" * 5000, "echo"]) == [])
check("http request: closed", talk(lan, 7805, ["GET / HTTP/1.1"]) == [])
check("right token over LAN runs commands",
      talk(lan, 7805, ["auth " + TOKEN, "echo a b", "echo"]) ==
      ['{"ok":true,"data":{"authenticated":true}}', '{"ok":true,"data":{"argc":3}}', '{"ok":true,"data":{"argc":1}}'])
check("right token with CRLF", talk(lan, 7805, ["auth " + TOKEN + "\r", "echo"])[-1:] == ['{"ok":true,"data":{"argc":1}}'])
check("token is asked on loopback too", talk("127.0.0.1", 7805, ["echo"]) == [])
proc.kill()
stderr = proc.stderr.read()
check("token never logged", TOKEN not in stderr)

sys.exit(1 if failures else 0)
