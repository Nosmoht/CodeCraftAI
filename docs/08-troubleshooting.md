# Troubleshooting

## 1) `statfs /run/docker.sock: no such file or directory`

Cause:
- Runtime expects Docker socket but system uses rootless Podman.

Fix:
- Use `start_services.py` (it detects Podman and socket path).
- Ensure Podman user socket is active:
  ```bash
  systemctl --user start podman.socket
  ```

## 2) Services not reachable from LAN

Cause:
- `BIND_IP` not set or set to loopback.

Fix:
1. Set in `.env`:
   ```dotenv
   BIND_IP=<your-lan-ip>
   ```
2. Restart stack.
3. Confirm listener:
   ```bash
   ss -ltnp | rg ':8080|:5678|:8100'
   ```

## 3) Port bind errors (address already in use)

Cause:
- Host port already occupied by another process/container.

Fix:
- Identify occupant:
  ```bash
  ss -ltnp | rg ':4000|:4001|:8100|:8080'
  ```
- Stop conflicting process or change host mapping.

Note:
- LiteLLM host mapping is `4001 -> 4000` to reduce collisions.

## 4) OpenHands image tag not found

Cause:
- Upstream release exists, but the selected registry path may not publish that exact tag.

Fix:
- Validate tag directly with your runtime:
  ```bash
  podman manifest inspect ghcr.io/docker.all-hands.dev/all-hands-ai/openhands:<tag>
  ```
- Use a known pullable tag for this registry path.

## 5) Podman compose down leaves stale containers

Cause:
- Pod/network dependency order issues.

Fix:
- Repeat `down` once.
- If required, remove stale containers explicitly:
  ```bash
  podman rm -f <container>
  ```

## 6) Fabric API unhealthy

Checks:
```bash
podman logs --tail 200 fabric-api
podman logs --tail 200 fabric-worker
curl -s http://127.0.0.1:8100/health
```

Common causes:
- Missing env variables
- Temporal/OPA not running
- Dependency install failures in Python runtime containers

## 7) Models not available in Ollama

The stack includes an `ollama-pull-llama*` init step.

Check:
```bash
podman logs --tail 200 ollama-pull-llama
podman exec -it ollama ollama list
```

## 8) n8n workflow files got staged in git

`persistence/n8n/backup/` should remain ignored.

If staged accidentally:
```bash
git restore --staged persistence/n8n/backup
```

## Need More Context?

- [Operations Runbook](07-operations.md)
- [Environment Variables and Secret Generation](06-environment.md)
- [UI URLs and Ports](05-urls-and-ports.md)
