# UI URLs and Ports

This document lists commonly used service endpoints.

## Address Pattern

- Local-only default: `http://127.0.0.1:<port>`
- LAN access: `http://<BIND_IP>:<port>`

Set `BIND_IP` in `.env` and restart services to enable LAN access.

## Core UIs and APIs

| Service | Container Port | Host Port (private mode) | URL (localhost) | URL (`BIND_IP`) |
|---|---:|---:|---|---|
| Open WebUI | 8080 | 8080 | `http://127.0.0.1:8080` | `http://<BIND_IP>:8080` |
| n8n | 5678 | 5678 | `http://127.0.0.1:5678` | `http://<BIND_IP>:5678` |
| Flowise | 3001 | 3001 | `http://127.0.0.1:3001` | `http://<BIND_IP>:3001` |
| Fabric API | 8100 | 8100 | `http://127.0.0.1:8100` | `http://<BIND_IP>:8100` |
| Clarifier API | 8101 | 8101 | `http://127.0.0.1:8101` | `http://<BIND_IP>:8101` |
| Planner API | 8102 | 8102 | `http://127.0.0.1:8102` | `http://<BIND_IP>:8102` |
| Policy API | 8103 | 8103 | `http://127.0.0.1:8103` | `http://<BIND_IP>:8103` |
| Temporal UI/HTTP | 8233 | 8233 | `http://127.0.0.1:8233` | `http://<BIND_IP>:8233` |
| OPA API | 8181 | 8181 | `http://127.0.0.1:8181` | `http://<BIND_IP>:8181` |
| LiteLLM API | 4000 | 4001 | `http://127.0.0.1:4001` | `http://<BIND_IP>:4001` |
| OpenHands (optional) | 3000 | 3005 | `http://127.0.0.1:3005` | `http://<BIND_IP>:3005` |

## Data/Infra Ports

| Service | Host Port (private mode) |
|---|---:|
| Qdrant | 6333, 6334 |
| Neo4j | 7473, 7474, 7687 |
| Langfuse Web | 3000 |
| Langfuse Worker | 3030 |
| PostgreSQL (Langfuse stack) | 5433 |
| Valkey | 6379 |
| MinIO | 9010, 9011 |
| ClickHouse | 8123, 9000, 9009 |
| SearXNG | 8081 |
| Ollama | 11434 |

## Caddy

Caddy exposes host ports via `CADDY_HTTP_PORT` and `CADDY_HTTPS_PORT`:
- Base compose defaults: `80` (HTTP), `443` (HTTPS)
- Rootless Podman startup defaults (when unset): `18080` (HTTP), `18443` (HTTPS)

You can set explicit values in `.env` to override either behavior.
