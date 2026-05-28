import os
import signal
import socket
import subprocess
from typing import Optional
from .config import settings


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) != 0


async def allocate_port(db) -> int:
    used = set(await db.leases.distinct("external_port", {"status": "active"}))
    for port in range(settings.port_pool_start, settings.port_pool_end + 1):
        if port in used:
            continue
        if is_port_free(port):
            return port
    raise RuntimeError("No free external port available")


def start_proxy(external_port: int, target_host: str, target_port: int) -> int:
    if not is_port_free(external_port):
        raise RuntimeError(f"External port {external_port} is already in use")

    cmd = [
        "socat",
        f"TCP-LISTEN:{external_port},fork,reuseaddr,bind=0.0.0.0",
        f"TCP:{target_host}:{target_port}",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc.pid


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def stop_proxy(pid: Optional[int]) -> None:
    if not pid:
        return
    try:
        if _pid_exists(pid):
            os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


async def reconcile_active_proxies(db) -> None:
    """Restart missing proxies for active leases after API/container restart."""
    cursor = db.leases.find({"status": "active"})
    async for lease in cursor:
        port = lease.get("external_port")
        pid = lease.get("proxy_pid")
        target_host = lease.get("target_host")
        target_port = lease.get("target_port")
        if not port or not target_host or not target_port:
            continue
        if pid and _pid_exists(pid) and not is_port_free(port):
            continue
        if is_port_free(port):
            new_pid = start_proxy(port, target_host, target_port)
            await db.leases.update_one({"_id": lease["_id"]}, {"$set": {"proxy_pid": new_pid}})
