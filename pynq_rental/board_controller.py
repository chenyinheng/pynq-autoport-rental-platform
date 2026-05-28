import socket
from datetime import datetime, timezone


def tcp_check(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


async def check_board_health(board: dict) -> dict:
    host = board["host"]
    ssh_ok = tcp_check(host, int(board.get("ssh_port", 22)))
    jupyter_ok = tcp_check(host, int(board.get("jupyter_port", 9090)))
    health = "online" if ssh_ok or jupyter_ok else "offline"
    return {
        "health": health,
        "ssh_ok": ssh_ok,
        "jupyter_ok": jupyter_ok,
        "last_seen": datetime.now(timezone.utc).isoformat() if health == "online" else board.get("last_seen"),
        "last_checked": datetime.now(timezone.utc).isoformat(),
    }
