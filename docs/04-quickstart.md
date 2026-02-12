# Quickstart

## Prerequisites

- Linux/macOS (Windows via WSL recommended)
- Python 3.10+
- One container runtime with Compose support:
  - Podman (`podman compose`) or
  - Docker (`docker compose`)

## 1) Configure Environment

```bash
cp .env.example .env
```

Then update required values in `.env`.
Use [Environment Variables and Secret Generation](06-environment.md).

## 2) Start Services

### CPU profile
```bash
python start_services.py --profile cpu --environment private
```

### NVIDIA GPU profile
```bash
python start_services.py --profile gpu-nvidia --environment private
```

### Include OpenHands profile
```bash
python start_services.py --profile gpu-nvidia --environment private --with-openhands
```

## 3) Verify Health

```bash
curl -s http://127.0.0.1:8100/health
```

Expected:
```json
{"status":"ok"}
```

## 4) Open Main UIs

- Open WebUI: `http://127.0.0.1:8080`
- n8n: `http://127.0.0.1:5678`
- Fabric API: `http://127.0.0.1:8100`

For full list, see [UI URLs and Ports](05-urls-and-ports.md).

## 5) Run a Fabric Task (CLI smoke test)

```bash
printf 'Desktop\n' | python fabric_chat.py --local-only 'Build a calculator with tests'
```

## Remote Access via LAN

Set in `.env`:
```dotenv
BIND_IP=192.168.x.x
```

Restart the stack. Then use `http://<BIND_IP>:<PORT>` URLs.

## Notes

- `start_services.py` supports both Podman and Docker.
- You can force runtime with `CONTAINER_RUNTIME=podman` or `CONTAINER_RUNTIME=docker`.
- Optional OpenHands runs only when `--with-openhands` is used.
