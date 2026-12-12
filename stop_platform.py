"""停止服务：优先按 PID 文件结束，再兜底按端口清理"""
import os
import signal
import socket

ROOT = os.path.dirname(os.path.abspath(__file__))
PID_FILE = os.path.join(ROOT, ".server.pid")
PORT = 8100


def port_open() -> bool:
    sock = socket.socket()
    sock.settimeout(0.5)
    try:
        return sock.connect_ex(("127.0.0.1", PORT)) == 0
    finally:
        sock.close()


def kill_pid(pid: int) -> bool:
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except Exception:
        return False


def main() -> None:
    killed = []
    if os.path.exists(PID_FILE):
        try:
            pid = int(open(PID_FILE, encoding="utf-8").read().strip())
            if kill_pid(pid):
                killed.append(pid)
        except Exception:
            pass
        try:
            os.remove(PID_FILE)
        except OSError:
            pass

    if not port_open():
        print("服务已停止。")
        return

    # 兜底：PID 文件丢了，用 netstat 找占用端口的进程
    try:
        out = os.popen('netstat -ano | findstr ":%d" | findstr LISTENING' % PORT).read()
        for line in out.splitlines():
            parts = line.split()
            if parts:
                pid = int(parts[-1])
                if kill_pid(pid):
                    killed.append(pid)
    except Exception:
        pass

    print("已停止：%s" % (", ".join(str(p) for p in killed) or "未找到进程"))


if __name__ == "__main__":
    main()
