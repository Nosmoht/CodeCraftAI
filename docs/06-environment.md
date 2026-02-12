# Environment Variables and Secret Generation

This project reads configuration from `.env` (copied from `.env.example`).

## Setup

```bash
cp .env.example .env
```

## Required Variables (Minimum)

### n8n
- `N8N_ENCRYPTION_KEY`
- `N8N_USER_MANAGEMENT_JWT_SECRET`

Generate:
```bash
openssl rand -hex 32
```

### Supabase self-hosted secrets
- `POSTGRES_PASSWORD`
- `JWT_SECRET`
- `ANON_KEY`
- `SERVICE_ROLE_KEY`
- `DASHBOARD_PASSWORD`
- `POOLER_TENANT_ID`
- `SECRET_KEY_BASE`
- `VAULT_ENC_KEY`
- `LOGFLARE_PUBLIC_ACCESS_TOKEN`
- `LOGFLARE_PRIVATE_ACCESS_TOKEN`

References:
- <https://supabase.com/docs/guides/self-hosting/docker>
- <https://supabase.com/docs/guides/self-hosting/docker#generate-api-keys>

### Neo4j
- `NEO4J_AUTH` (format: `username/password`)

Example:
```dotenv
NEO4J_AUTH=neo4j/<strong-password>
```

### Langfuse and storage stack
- `CLICKHOUSE_PASSWORD`
- `MINIO_ROOT_PASSWORD`
- `LANGFUSE_SALT`
- `NEXTAUTH_SECRET`
- `ENCRYPTION_KEY`

Generate secure values:
```bash
openssl rand -hex 32
```

### Fabric / model gateway
- `LITELLM_MASTER_KEY`

### Fabric model selection and auto-pull
- `OLLAMA_URL` (default: `http://ollama:11434`)
- `OLLAMA_AUTO_PULL` (default: `true`)
- `OLLAMA_PULL_TIMEOUT_SECONDS` (default: `1800`)
- `OLLAMA_PULL_MODELS` (default: `qwen2.5-coder:7b,deepseek-r1:7b,mirage335/NVIDIA-Nemotron-Nano-9B-v2-virtuoso:latest`)
- `LOCAL_CHAT_MODEL` (default: `qwen2.5:7b-instruct-q4_K_M`)
- `LOCAL_REASONING_MODEL` (default: `qwen2.5:7b-instruct-q4_K_M`)
- `LOCAL_EMBED_MODEL` (default: `nomic-embed-text`)
- `CLOUD_CHAT_MODEL` (default: `gpt-4.1-mini`)

`OLLAMA_PULL_MODELS` is used by the `ollama-pull-llama` init job at startup.
It accepts comma-separated Ollama model tags.
If a tag does not exist, startup logs a warning and skips that entry.

### Fabric VCS access (GitHub/GitLab)
- `GITHUB_TOKEN`
- `GITHUB_OWNER` (optional user/org for GitHub repo creation target)
- `GITLAB_TOKEN`
- `GITLAB_NAMESPACE` (optional)
- `GIT_DEFAULT_PROVIDER` (default: `github`)
- `GIT_DEFAULT_BASE_BRANCH` (default: `main`)
- `GIT_BRANCH_PREFIX` (default: `fabric`)
- `GIT_AUTHOR_NAME`
- `GIT_AUTHOR_EMAIL`
- `GIT_COMMIT_MESSAGE`

### E2E runner
- `E2E_TASK_PROMPT` (optional override for default mission prompt used by `make e2e-test`)
- `OPEN_WEBUI_URL` (optional, default: `http://<BIND_IP-or-127.0.0.1>:8080`)
- `OPEN_WEBUI_API_TOKEN` (preferred for chat mirroring)
- `OPEN_WEBUI_EMAIL` + `OPEN_WEBUI_PASSWORD` (used when API token is not set)
- `OPEN_WEBUI_MODEL` (optional model tag for mirrored chats; falls back to `LOCAL_CHAT_MODEL`)

## Recommended Variables

### Remote access
- `BIND_IP`

Examples:
```dotenv
# localhost-only
BIND_IP=127.0.0.1

# LAN access
BIND_IP=192.168.x.x
```

### Cost/risk guardrails
- `CLOUD_DAILY_BUDGET_USD`

### Startup resilience
- `SUPABASE_RESET_ON_AUTH_ERROR` (default: `true`)
- `SUPABASE_START_TIMEOUT_SECONDS` (default: `75`)
- `SUPABASE_HEALTH_TIMEOUT_SECONDS` (default: `150`)

### Optional runtime endpoints
- `TEMPORAL_ADDRESS`
- `TEMPORAL_NAMESPACE`
- `TEMPORAL_TASK_QUEUE`
- `OPA_URL`

## Generating Supabase JWT Keys (ANON_KEY, SERVICE_ROLE_KEY)

Use the official Supabase method from docs above.

If you need a quick local helper and have Python available:

```bash
python - <<'PY'
import base64, json, hmac, hashlib, time, os

jwt_secret = os.environ.get('JWT_SECRET')
if not jwt_secret:
    raise SystemExit('Set JWT_SECRET in your shell first')

def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()

def sign(payload):
    header = {"alg":"HS256","typ":"JWT"}
    h = b64url(json.dumps(header,separators=(',',':')).encode())
    p = b64url(json.dumps(payload,separators=(',',':')).encode())
    msg = f"{h}.{p}".encode()
    sig = hmac.new(jwt_secret.encode(), msg, hashlib.sha256).digest()
    return f"{h}.{p}.{b64url(sig)}"

exp = int(time.time()) + 60*60*24*365*5
print('ANON_KEY=' + sign({"role":"anon","iss":"supabase","exp":exp}))
print('SERVICE_ROLE_KEY=' + sign({"role":"service_role","iss":"supabase","exp":exp}))
PY
```

## Validation Checklist

After editing `.env`:
1. Start stack: `python start_services.py --profile gpu-nvidia --environment private`
2. Validate Fabric API: `curl -s http://127.0.0.1:8100/health`
3. Open `http://127.0.0.1:8080` and `http://127.0.0.1:5678`

## Security Notes

- Never commit `.env`.
- Use long random secrets.
- Rotate secrets before production exposure.
- Avoid unsafe special chars in `POSTGRES_PASSWORD` unless you handle URL encoding in DSNs.
