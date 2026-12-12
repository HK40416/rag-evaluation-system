"""一键启动：已在跑就只开浏览器，没跑就先拉起 uvicorn（无控制台窗口）再开浏览器"""
import os
import socket
import subprocess
import sys
import time
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = 8100
URL = "http://127.0.0.1:%d/" % PORT
PID_FILE = os.path.join(ROOT, ".server.pid")
LOG_FILE = os.path.join(ROOT, "server.out.log")


def is_up() -> bool:
    sock = socket.socket()
    sock.settimeout(0.6)
    try:
        return sock.connect_ex(("127.0.0.1", PORT)) == 0
    finally:
        sock.close()


def main() -> int:
    if not is_up():
        python = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
        if not os.path.exists(python):
            return 2
        log = open(LOG_FILE, "ab", buffering=0)
        proc = subprocess.Popen(
            [python, "-m", "uvicorn", "backend.main:app",
             "--port", str(PORT), "--host", "127.0.0.1"],
            cwd=ROOT, stdout=log, stderr=log,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        with open(PID_FILE, "w", encoding="utf-8") as fh:
            fh.write(str(proc.pid))

        for _ in range(80):           # 最多等 40 秒
            if is_up():
                break
            if proc.poll() is not None:   # 进程已退出，启动失败
                return 3
            time.sleep(0.5)

    webbrowser.open(URL)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        import traceback
        with open(os.path.join(ROOT, "start_platform.err.log"), "a", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)
        code = 1
    sys.exit(code)
