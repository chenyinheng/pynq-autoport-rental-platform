# PYNQ Auto-Port Rental Platform

This is a clean FastAPI + MongoDB rental platform for PYNQ/FPGA boards.

Core behavior:

```text
User presses Rent
↓
Server picks the requested free board
↓
Server allocates an unused external port from 20100-20999
↓
Server starts socat:
  server_ip:external_port → pynqXX.local:jupyter_port
↓
User receives:
  http://server_ip:external_port
```

The administrator does not need to know the numeric PYNQ IP if mDNS works. The platform uses hostnames such as `pynq01.local`.

---

## 1. Prepare each PYNQ board

On PYNQ01:

```bash
sudo hostnamectl set-hostname pynq01
sudo apt update
sudo apt install -y avahi-daemon
sudo systemctl enable --now avahi-daemon
```

On PYNQ02:

```bash
sudo hostnamectl set-hostname pynq02
sudo apt update
sudo apt install -y avahi-daemon
sudo systemctl enable --now avahi-daemon
```

From the server, test:

```bash
ping pynq01.local
ssh xilinx@pynq01.local
curl -I http://pynq01.local:9090
```

If your PYNQ Jupyter uses port `8888`, set `jupyter_port` to `8888` in `boards.seed.json`.

---

## 2. Start the platform

```bash
cd /opt
sudo unzip pynq-autoport-rental-platform.zip
sudo chown -R $USER:$USER /opt/pynq-autoport-rental-platform
cd /opt/pynq-autoport-rental-platform

cp .env.example .env
nano .env
```

Set:

```env
PUBLIC_HOST=your_server_ip_or_domain
JWT_SECRET=replace-with-a-long-random-secret
```

Then start:

```bash
docker compose up -d --build
```

This project uses `network_mode: host` for the API service so that:

1. mDNS hostnames like `pynq01.local` work more reliably.
2. dynamically allocated ports like `20100` can be opened directly on the server.

---

## 3. Initialize database

```bash
docker compose exec api python scripts/create_indexes.py

docker compose exec api python scripts/create_admin.py \
  --username admin \
  --password admin123 \
  --email admin@example.com

docker compose exec api python scripts/seed_boards.py --file boards.seed.json
```

Open:

```text
http://your_server_ip:8000
```

Login:

```text
admin / admin123
```

---

## 4. Add boards

Edit:

```bash
nano boards.seed.json
```

Example:

```json
[
  {
    "board_id": "pynq01",
    "board_name": "PYNQ Board 01",
    "board_type": "PYNQ-Z2",
    "host": "pynq01.local",
    "ssh_port": 22,
    "ssh_username": "xilinx",
    "ssh_password": "xilinx",
    "jupyter_port": 9090,
    "status": "free",
    "health": "unknown",
    "mode": "embedded_jupyter"
  }
]
```

Then seed again:

```bash
docker compose exec api python scripts/seed_boards.py --file boards.seed.json
```

---

## 5. User flow

```text
1. User opens http://server_ip:8000
2. User logs in
3. User presses Rent on a free board
4. Server starts a dynamic socat proxy
5. User receives an access URL such as http://server_ip:20100
6. That port forwards to pynq01.local:9090
7. User enters PYNQ Jupyter
8. User presses Release when done
```

---

## 6. Important commands

Check active containers:

```bash
docker compose ps
```

View logs:

```bash
docker compose logs -f api
```

Check database:

```bash
docker compose exec mongo mongosh pynq_rental --eval 'db.boards.find().pretty()'
docker compose exec mongo mongosh pynq_rental --eval 'db.leases.find().pretty()'
```

Check what process owns a dynamic port:

```bash
sudo ss -ltnp | grep ':20100'
```

---

## 7. Notes

This is a board-rental platform, not a full Verilog compile/deploy platform.

The platform allocates a PYNQ/Jupyter access port. The actual FPGA control still happens inside PYNQ Jupyter using PYNQ APIs, for example:

```python
from pynq import Overlay
ol = Overlay("design.bit")
```
