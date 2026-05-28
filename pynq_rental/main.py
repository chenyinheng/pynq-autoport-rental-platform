from datetime import datetime, timedelta, timezone
from uuid import uuid4
from typing import Optional

from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .config import settings
from .db import get_db, create_indexes
from .security import verify_password, create_access_token, decode_access_token
from .proxy_manager import allocate_port, start_proxy, stop_proxy, reconcile_active_proxies
from .board_controller import check_board_health
from bson import ObjectId
from datetime import datetime

def mongo_safe(obj):
    if isinstance(obj, ObjectId):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, list):
        return [mongo_safe(x) for x in obj]
    if isinstance(obj, dict):
        return {k: mongo_safe(v) for k, v in obj.items()}
    return obj

app = FastAPI(title="PYNQ Auto-Port Rental Platform")


class LoginRequest(BaseModel):
    username: str
    password: str


async def current_user(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    token = authorization.split(" ", 1)[1]
    username = decode_access_token(token)
    if not username:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await get_db().users.find_one({"username": username, "active": True}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


@app.on_event("startup")
async def startup():
    await create_indexes()
    await reconcile_active_proxies(get_db())


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(INDEX_HTML)


@app.post("/api/auth/login")
async def login(req: LoginRequest):
    user = await get_db().users.find_one({"username": req.username, "active": True})
    if not user or not verify_password(req.password, user.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return {"access_token": create_access_token(req.username), "token_type": "bearer"}


@app.get("/api/me")
async def me(user=Depends(current_user)):
    return user


@app.get("/api/boards")
async def list_boards(user=Depends(current_user)):
    boards = []
    cursor = get_db().boards.find({}, {"_id": 0, "ssh_password": 0})
    async for board in cursor:
        boards.append(board)
    return boards


@app.post("/api/boards/{board_id}/health")
async def refresh_board_health(board_id: str, user=Depends(current_user)):
    board = await get_db().boards.find_one({"board_id": board_id})
    if not board:
        raise HTTPException(status_code=404, detail="Board not found")
    health = await check_board_health(board)
    await get_db().boards.update_one({"board_id": board_id}, {"$set": health})
    updated = await get_db().boards.find_one({"board_id": board_id}, {"_id": 0, "ssh_password": 0})
    return updated


@app.post("/api/boards/{board_id}/rent")
async def rent_board(board_id: str, user=Depends(current_user)):
    db = get_db()
    board = await db.boards.find_one({"board_id": board_id})
    if not board:
        raise HTTPException(status_code=404, detail="Board not found")
    if board.get("status") != "free":
        raise HTTPException(status_code=409, detail="Board is not free")

    health = await check_board_health(board)
    await db.boards.update_one({"board_id": board_id}, {"$set": health})
    if health["health"] == "offline":
        raise HTTPException(status_code=503, detail="Board is offline")

    # Atomic reservation: only succeeds if board is still free.
    reserved = await db.boards.find_one_and_update(
        {"board_id": board_id, "status": "free"},
        {"$set": {"status": "rented", "rented_by": user["username"]}},
        return_document=True,
    )
    if not reserved:
        raise HTTPException(status_code=409, detail="Board was just rented by another user")

    try:
        external_port = await allocate_port(db)
        proxy_pid = start_proxy(external_port, board["host"], int(board.get("jupyter_port", 9090)))
    except Exception as exc:
        await db.boards.update_one({"board_id": board_id}, {"$set": {"status": "free"}, "$unset": {"rented_by": ""}})
        raise HTTPException(status_code=500, detail=f"Failed to start proxy: {exc}")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.default_lease_minutes)
    lease_id = str(uuid4())
    access_url = f"http://{settings.public_host}:{external_port}"

    lease = {
        "lease_id": lease_id,
        "username": user["username"],
        "board_id": board_id,
        "status": "active",
        "created_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "external_port": external_port,
        "access_url": access_url,
        "target_host": board["host"],
        "target_port": int(board.get("jupyter_port", 9090)),
        "proxy_pid": proxy_pid,
    }
    await db.leases.insert_one(lease)
    return mongo_safe({k: v for k, v in lease.items() if k != "proxy_pid"})


@app.get("/api/leases/active")
async def active_leases(user=Depends(current_user)):
    q = {"status": "active"}
    if user.get("role") != "admin":
        q["username"] = user["username"]
    leases = []
    async for lease in get_db().leases.find(q, {"_id": 0, "proxy_pid": 0}):
        leases.append(lease)
    return leases


@app.post("/api/leases/{lease_id}/release")
async def release_lease(lease_id: str, user=Depends(current_user)):
    db = get_db()
    q = {"lease_id": lease_id, "status": "active"}
    if user.get("role") != "admin":
        q["username"] = user["username"]
    lease = await db.leases.find_one(q)
    if not lease:
        raise HTTPException(status_code=404, detail="Active lease not found")

    stop_proxy(lease.get("proxy_pid"))
    now = datetime.now(timezone.utc).isoformat()
    await db.leases.update_one({"lease_id": lease_id}, {"$set": {"status": "released", "released_at": now}})
    await db.boards.update_one(
        {"board_id": lease["board_id"]},
        {"$set": {"status": "free"}, "$unset": {"rented_by": ""}},
    )
    return {"ok": True, "released": lease_id}


INDEX_HTML = r"""
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>PYNQ Auto-Port Rental Platform</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 980px; margin: 32px auto; padding: 0 16px; }
    input, button { padding: 8px; margin: 4px; }
    button { cursor: pointer; }
    .card { border: 1px solid #ddd; border-radius: 10px; padding: 14px; margin: 12px 0; }
    .row { display: flex; justify-content: space-between; gap: 16px; align-items: center; }
    .muted { color: #666; }
    .ok { color: #067a2b; }
    .bad { color: #b00020; }
    code { background: #f5f5f5; padding: 2px 5px; border-radius: 4px; }
  </style>
</head>
<body>
  <h1>PYNQ Auto-Port Rental Platform</h1>

  <section id="loginBox" class="card">
    <h2>Login</h2>
    <input id="username" placeholder="username" value="admin" />
    <input id="password" placeholder="password" type="password" value="admin123" />
    <button onclick="login()">Login</button>
    <div id="loginMsg" class="muted"></div>
  </section>

  <section id="appBox" style="display:none">
    <div class="row">
      <h2>Boards</h2>
      <div>
        <button onclick="loadAll()">Refresh</button>
        <button onclick="logout()">Logout</button>
      </div>
    </div>
    <div id="me" class="muted"></div>
    <div id="boards"></div>

    <h2>Active Leases</h2>
    <div id="leases"></div>
  </section>

<script>
let token = localStorage.getItem('token') || '';

function authHeaders() {
  return { 'Authorization': 'Bearer ' + token };
}

async function login() {
  const username = document.getElementById('username').value;
  const password = document.getElementById('password').value;
  const r = await fetch('/api/auth/login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({username, password})
  });
  if (!r.ok) {
    document.getElementById('loginMsg').innerText = await r.text();
    return;
  }
  const data = await r.json();
  token = data.access_token;
  localStorage.setItem('token', token);
  await loadAll();
}

function logout() {
  localStorage.removeItem('token');
  token = '';
  document.getElementById('loginBox').style.display = 'block';
  document.getElementById('appBox').style.display = 'none';
}

async function loadAll() {
  if (!token) return;
  const meR = await fetch('/api/me', {headers: authHeaders()});
  if (!meR.ok) { logout(); return; }
  const me = await meR.json();
  document.getElementById('loginBox').style.display = 'none';
  document.getElementById('appBox').style.display = 'block';
  document.getElementById('me').innerText = `Logged in as ${me.username} (${me.role})`;
  await loadBoards();
  await loadLeases();
}

async function loadBoards() {
  const r = await fetch('/api/boards', {headers: authHeaders()});
  const boards = await r.json();
  const box = document.getElementById('boards');
  box.innerHTML = '';
  boards.forEach(b => {
    const div = document.createElement('div');
    div.className = 'card';
    div.innerHTML = `
      <div class="row">
        <div>
          <b>${b.board_name || b.board_id}</b><br>
          <span class="muted">${b.board_type || ''} | host: <code>${b.host}</code> | Jupyter: <code>${b.jupyter_port}</code></span><br>
          <span>Status: <b>${b.status}</b>, health: <b>${b.health || 'unknown'}</b></span>
        </div>
        <div>
          <button onclick="checkHealth('${b.board_id}')">Health</button>
          <button onclick="rent('${b.board_id}')" ${b.status !== 'free' ? 'disabled' : ''}>Rent</button>
        </div>
      </div>`;
    box.appendChild(div);
  });
}

async function checkHealth(boardId) {
  const r = await fetch(`/api/boards/${boardId}/health`, {method: 'POST', headers: authHeaders()});
  if (!r.ok) alert(await r.text());
  await loadBoards();
}

async function rent(boardId) {
  const r = await fetch(`/api/boards/${boardId}/rent`, {method: 'POST', headers: authHeaders()});
  if (!r.ok) { alert(await r.text()); return; }
  const lease = await r.json();
  alert(`Lease created. Access URL: ${lease.access_url}`);
  await loadAll();
}

async function loadLeases() {
  const r = await fetch('/api/leases/active', {headers: authHeaders()});
  const leases = await r.json();
  const box = document.getElementById('leases');
  box.innerHTML = '';
  if (leases.length === 0) { box.innerHTML = '<p class="muted">No active leases.</p>'; return; }
  leases.forEach(l => {
    const div = document.createElement('div');
    div.className = 'card';
    div.innerHTML = `
      <b>${l.board_id}</b> leased by ${l.username}<br>
      Access: <a href="${l.access_url}" target="_blank">${l.access_url}</a><br>
      External port: <code>${l.external_port}</code>, target: <code>${l.target_host}:${l.target_port}</code><br>
      Expires: ${l.expires_at}<br>
      <button onclick="releaseLease('${l.lease_id}')">Release</button>`;
    box.appendChild(div);
  });
}

async function releaseLease(leaseId) {
  const r = await fetch(`/api/leases/${leaseId}/release`, {method: 'POST', headers: authHeaders()});
  if (!r.ok) alert(await r.text());
  await loadAll();
}

loadAll();
</script>
</body>
</html>
"""
