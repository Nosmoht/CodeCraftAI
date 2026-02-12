#!/usr/bin/env python3
"""
start_services.py

This script starts the Supabase stack first, waits for it to initialize, and then starts
the local AI stack. Both stacks use the same Docker Compose project name ("localai")
so they appear together in Docker Desktop.
"""

import os
import subprocess
import shutil
import time
import argparse
import platform
import sys
import stat
import secrets
import tempfile
import shlex

def run_command(cmd, cwd=None, extra_env=None, timeout=None):
    """Run a shell command and print it."""
    print("Running:", " ".join(cmd))
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    subprocess.run(cmd, cwd=cwd, check=True, env=env, timeout=timeout)


def command_works(cmd):
    """Return True if a command can be executed successfully."""
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def detect_runtime_and_compose():
    """
    Detect runtime and compose command.
    Priority:
      1) CONTAINER_RUNTIME=docker|podman
      2) podman compose
      3) docker compose
    """
    requested = os.getenv("CONTAINER_RUNTIME", "").strip().lower()
    if requested:
        if requested not in {"docker", "podman"}:
            raise RuntimeError("CONTAINER_RUNTIME must be either 'docker' or 'podman'")
        if not shutil.which(requested):
            raise RuntimeError(f"Requested runtime '{requested}' is not installed")
        return requested, [requested, "compose"]

    if shutil.which("podman"):
        return "podman", ["podman", "compose"]

    if shutil.which("docker"):
        return "docker", ["docker", "compose"]

    raise RuntimeError("Could not find a usable container runtime. Install podman or docker with compose support.")


def dotenv_get(path, key):
    """Read KEY from a dotenv file without loading external dependencies."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                current_key, value = line.split("=", 1)
                if current_key.strip() != key:
                    continue
                value = value.strip()
                if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
                    value = value[1:-1]
                return value
    except Exception:
        return None
    return None


def podman_rootless_default_env_overrides():
    """
    Return env overrides that make rootless Podman startup reliable.
    We avoid privileged host ports by default unless user explicitly set them.
    """
    overrides = {}
    env_path = ".env"

    caddy_http = os.getenv("CADDY_HTTP_PORT") or dotenv_get(env_path, "CADDY_HTTP_PORT")
    caddy_https = os.getenv("CADDY_HTTPS_PORT") or dotenv_get(env_path, "CADDY_HTTPS_PORT")

    if not caddy_http:
        overrides["CADDY_HTTP_PORT"] = "18080"
    if not caddy_https:
        overrides["CADDY_HTTPS_PORT"] = "18443"
    return overrides


def podman_nvidia_cdi_is_usable():
    """Best-effort preflight for Podman CDI GPU device wiring."""
    if not shutil.which("podman"):
        return False
    test_cmd = [
        "podman",
        "run",
        "--rm",
        "--pull=missing",
        "--device",
        "nvidia.com/gpu=all",
        "docker.io/library/alpine:3.20",
        "sh",
        "-lc",
        "test -c /dev/nvidiactl || test -c /dev/nvidia0",
    ]
    try:
        result = subprocess.run(test_cmd, check=False, capture_output=True, text=True, timeout=60)
        return result.returncode == 0
    except Exception:
        return False


def is_unix_socket(path):
    """Return True when path exists and is a Unix socket."""
    if not path:
        return False
    try:
        st = os.stat(path)
    except OSError:
        return False
    return stat.S_ISSOCK(st.st_mode)


def detect_socket_location(runtime):
    """
    Detect the host container socket path used by vector/log collector.
    For podman rootless, this usually lives at /run/user/<uid>/podman/podman.sock.
    """
    env_socket = os.getenv("DOCKER_SOCKET_LOCATION", "").strip()

    if runtime == "docker":
        candidates = [env_socket, "/var/run/docker.sock", "/run/docker.sock"]
    else:
        uid = os.getuid()
        candidates = [
            env_socket,
            f"/run/user/{uid}/podman/podman.sock",
            "/run/podman/podman.sock",
            "/var/run/podman/podman.sock",
            "/var/run/docker.sock",
            "/run/docker.sock",
        ]

    for candidate in candidates:
        if is_unix_socket(candidate):
            return candidate

    # Never return a non-existent socket path; callers should handle None explicitly.
    return None


def podman_info_socket_path():
    """Read Podman remote socket path from `podman info` if available."""
    if not shutil.which("podman"):
        return None
    try:
        result = subprocess.run(
            ["podman", "info", "--format", "{{.Host.RemoteSocket.Path}}"],
            check=True,
            capture_output=True,
            text=True,
        )
        path = result.stdout.strip()
        return path or None
    except Exception:
        return None


def ensure_podman_socket():
    """Best-effort: start the podman user socket if systemd user services are available."""
    if not shutil.which("systemctl"):
        return
    try:
        subprocess.run(
            ["systemctl", "--user", "start", "podman.socket"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        # Non-fatal: we keep fallback behavior and print warning later.
        pass


def set_env_value(path, key, value):
    """Set or append KEY=value in a dotenv file."""
    lines = []
    found = False
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith(f"{key}="):
                lines.append(f"{key}={value}\n")
                found = True
            else:
                lines.append(line)
    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = lines[-1] + "\n"
        lines.append(f"{key}={value}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(lines)

def clone_supabase_repo():
    """Clone the Supabase repository using sparse checkout if not already present."""
    if not os.path.exists("supabase"):
        print("Cloning the Supabase repository...")
        run_command([
            "git", "clone", "--filter=blob:none", "--no-checkout",
            "https://github.com/supabase/supabase.git"
        ])
        os.chdir("supabase")
        run_command(["git", "sparse-checkout", "init", "--cone"])
        run_command(["git", "sparse-checkout", "set", "docker"])
        run_command(["git", "checkout", "master"])
        os.chdir("..")
    else:
        print("Supabase repository already exists, updating...")
        os.chdir("supabase")
        try:
            run_command(["git", "pull"])
        except subprocess.CalledProcessError as e:
            print(f"Warning: Could not update Supabase repository ({e}). Continuing with local copy.")
        os.chdir("..")

def fix_windows_line_endings():
    """Fix CRLF line endings in Supabase config files on Windows."""
    if platform.system() != "Windows":
        return
    
    pooler_path = os.path.join("supabase", "docker", "volumes", "pooler", "pooler.exs")
    if not os.path.exists(pooler_path):
        return
    
    print("Fixing Windows line endings in pooler.exs...")
    try:
        with open(pooler_path, 'rb') as f:
            content = f.read()
        content = content.replace(b'\r\n', b'\n')
        with open(pooler_path, 'wb') as f:
            f.write(content)
        print("Fixed line endings in pooler.exs")
    except Exception as e:
        print(f"Warning: Could not fix line endings in pooler.exs: {e}")

def prepare_supabase_env(runtime):
    """Copy .env to .env in supabase/docker."""
    env_path = os.path.join("supabase", "docker", ".env")
    env_example_path = os.path.join(".env")
    print("Copying .env in root to .env in supabase/docker...")
    shutil.copyfile(env_example_path, env_path)

    env_socket = os.getenv("DOCKER_SOCKET_LOCATION", "").strip()
    socket_location = detect_socket_location(runtime)
    if runtime == "podman":
        ensure_podman_socket()
        socket_location = detect_socket_location(runtime)
        if not socket_location:
            info_path = podman_info_socket_path()
            if info_path and is_unix_socket(info_path):
                socket_location = info_path

    if socket_location:
        print(f"Using container socket location: {socket_location}")
        set_env_value(env_path, "DOCKER_SOCKET_LOCATION", socket_location)
    else:
        if runtime == "podman":
            uid = os.getuid()
            raise RuntimeError(
                "Could not detect a Podman socket path. "
                "Please start the user socket (e.g. `systemctl --user enable --now podman.socket`) "
                f"and ensure `/run/user/{uid}/podman/podman.sock` exists. "
                f"Current DOCKER_SOCKET_LOCATION='{env_socket or '<unset>'}'."
            )
        print("Warning: Could not detect a container socket path. Keeping DOCKER_SOCKET_LOCATION as-is.")
    return socket_location

def stop_existing_containers(compose_cmd, profile=None, compose_file="docker-compose.yml", extra_profiles=None, extra_env=None):
    print("Stopping and removing existing containers for the unified project 'localai'...")
    cmd = compose_cmd + ["-p", "localai"]
    if profile and profile != "none":
        cmd.extend(["--profile", profile])
    if extra_profiles:
        for extra_profile in extra_profiles:
            cmd.extend(["--profile", extra_profile])
    cmd.extend(["-f", compose_file, "down", "--remove-orphans"])
    try:
        run_command(cmd, extra_env=extra_env)
    except subprocess.CalledProcessError as e:
        print(f"Warning: Could not cleanly stop existing containers ({e}). Continuing...")

    # podman-compose can leave containers around when profile/service names change.
    # Force-clean by project label so profile transitions (cpu -> gpu-nvidia) recreate ollama correctly.
    if compose_cmd and compose_cmd[0] == "podman":
        try:
            leftover = subprocess.run(
                [
                    "podman",
                    "ps",
                    "-a",
                    "--filter",
                    "label=io.podman.compose.project=localai",
                    "--format",
                    "{{.ID}}",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            container_ids = [line.strip() for line in leftover.stdout.splitlines() if line.strip()]
            if container_ids:
                subprocess.run(
                    ["podman", "rm", "-f"] + container_ids,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except Exception as e:
            print(f"Warning: Could not remove leftover Podman containers ({e}).")

        subprocess.run(
            ["podman", "pod", "rm", "-f", "pod_localai"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["podman", "network", "rm", "localai_default"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

def start_supabase(compose_cmd, environment=None, socket_location=None):
    """Start the Supabase services (using its compose file)."""
    print("Starting Supabase services...")
    cmd_base = compose_cmd + ["-p", "localai", "-f", "supabase/docker/docker-compose.yml"]
    if environment and environment == "public":
        cmd_base.extend(["-f", "docker-compose.override.public.supabase.yml"])
    cmd_up = cmd_base + ["up", "-d"]
    cmd_down_reset = cmd_base + ["down", "-v", "--remove-orphans"]
    extra_env = {}
    if socket_location:
        extra_env["DOCKER_SOCKET_LOCATION"] = socket_location
    run_env = extra_env if extra_env else None

    def auth_mismatch_detected(container_cli):
        try:
            result = subprocess.run(
                [container_cli, "logs", "--tail", "200", "supabase-db"],
                check=False,
                capture_output=True,
                text=True,
            )
            output = (result.stdout or "") + (result.stderr or "")
            return (
                'password authentication failed for user "supabase_admin"' in output
                or "FATAL 28P01 (invalid_password)" in output
            )
        except Exception:
            return False

    def wipe_supabase_db_data():
        db_data_path = os.path.join("supabase", "docker", "volumes", "db", "data")
        abs_db_data_path = os.path.abspath(db_data_path)
        print(f"Resetting Supabase DB data directory: {db_data_path}")

        def is_empty(path):
            try:
                return len(os.listdir(path)) == 0
            except Exception:
                return False

        def delete_inside_shell(path):
            quoted = shlex.quote(path)
            return f"mkdir -p {quoted} && rm -rf {quoted}/* {quoted}/.[!.]* {quoted}/..?* 2>/dev/null || true"

        try:
            shutil.rmtree(abs_db_data_path)
            os.makedirs(abs_db_data_path, exist_ok=True)
        except Exception as e:
            print(f"Warning: direct filesystem reset failed ({e}). Trying container-runtime cleanup...")

        if is_empty(abs_db_data_path):
            return

        if container_cli == "podman":
            try:
                subprocess.run(
                    ["podman", "unshare", "sh", "-lc", delete_inside_shell(abs_db_data_path)],
                    check=True,
                )
                if is_empty(abs_db_data_path):
                    return
            except Exception as e:
                print(f"Warning: podman unshare cleanup failed ({e}). Trying ephemeral cleanup container...")

        try:
            subprocess.run(
                [
                    container_cli,
                    "run",
                    "--rm",
                    "-v",
                    f"{abs_db_data_path}:/target",
                    "docker.io/library/alpine:3.20",
                    "sh",
                    "-lc",
                    "rm -rf /target/* /target/.[!.]* /target/..?* 2>/dev/null || true",
                ],
                check=True,
            )
        except Exception as e:
            print(f"Warning: cleanup container failed ({e}).")

        if not is_empty(abs_db_data_path):
            raise RuntimeError(
                f"Could not reset Supabase DB data path '{db_data_path}'. "
                "Please remove it manually and retry."
            )

    def get_container_health_status(container_name):
        try:
            result = subprocess.run(
                [
                    container_cli,
                    "inspect",
                    "--format",
                    "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}",
                    container_name,
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                return "missing"
            return (result.stdout or "").strip() or "unknown"
        except Exception:
            return "unknown"

    def wait_for_supabase_health(timeout_seconds):
        tracked = ["supabase-vector", "supabase-db", "supabase-analytics"]
        deadline = time.time() + timeout_seconds
        last_statuses = {}
        while time.time() < deadline:
            statuses = {name: get_container_health_status(name) for name in tracked}
            if statuses != last_statuses:
                joined = ", ".join(f"{name}={state}" for name, state in statuses.items())
                print(f"Supabase health status: {joined}")
                last_statuses = statuses
            if auth_mismatch_detected(container_cli):
                return False, statuses, "auth_mismatch"
            if all(statuses.get(name) == "healthy" for name in tracked):
                return True, statuses, None
            time.sleep(3)
        return False, last_statuses, "timeout"

    def reset_supabase_state(reason):
        print(reason)
        print("Resetting Supabase volumes + DB data bind mount...")
        try:
            run_command(cmd_down_reset, extra_env=run_env, timeout=180)
        except Exception as reset_err:
            print(f"Warning: Could not fully reset Supabase before retry ({reset_err}).")
        force_remove_supabase_containers(container_cli)
        wipe_supabase_db_data()

    def force_remove_supabase_containers(container_cli):
        try:
            result = subprocess.run(
                [container_cli, "ps", "-a", "--format", "{{.Names}}"],
                check=False,
                capture_output=True,
                text=True,
            )
            names = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
        except Exception as e:
            print(f"Warning: Could not list existing containers for force cleanup ({e}).")
            return

        targets = [n for n in names if n.startswith("supabase-") or n == "realtime-dev.supabase-realtime"]
        for name in targets:
            subprocess.run([container_cli, "rm", "-f", name], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    reset_on_auth_error = os.getenv("SUPABASE_RESET_ON_AUTH_ERROR", "true").strip().lower() in {"1", "true", "yes", "on"}
    start_timeout_seconds = int(os.getenv("SUPABASE_START_TIMEOUT_SECONDS", "75"))
    health_timeout_seconds = int(os.getenv("SUPABASE_HEALTH_TIMEOUT_SECONDS", "150"))
    container_cli = compose_cmd[0] if compose_cmd else "podman"

    if reset_on_auth_error and auth_mismatch_detected(container_cli):
        reset_supabase_state("Detected existing Supabase DB auth mismatch before startup.")

    retried_after_reset = False
    while True:
        try:
            run_command(cmd_up, extra_env=run_env, timeout=start_timeout_seconds)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as start_error:
            if reset_on_auth_error and auth_mismatch_detected(container_cli) and not retried_after_reset:
                reset_supabase_state(
                    "Detected Supabase DB auth mismatch during startup (likely stale volume with changed secrets)."
                )
                retried_after_reset = True
                continue
            raise start_error

        healthy, statuses, issue = wait_for_supabase_health(health_timeout_seconds)
        if healthy:
            return

        if reset_on_auth_error and issue == "auth_mismatch" and not retried_after_reset:
            reset_supabase_state("Detected Supabase DB auth mismatch after startup. Retrying once...")
            retried_after_reset = True
            continue

        status_summary = ", ".join(f"{name}={state}" for name, state in statuses.items())
        raise RuntimeError(
            "Supabase services did not reach healthy state in time "
            f"(issue={issue}, statuses={status_summary})."
        )

def start_local_ai(compose_cmd, profile=None, environment=None, compose_file="docker-compose.yml", extra_profiles=None, extra_env=None):
    """Start the local AI services (using its compose file)."""
    print("Starting local AI services...")
    cmd = compose_cmd + ["-p", "localai"]
    if profile and profile != "none":
        cmd.extend(["--profile", profile])
    if extra_profiles:
        for extra_profile in extra_profiles:
            cmd.extend(["--profile", extra_profile])
    cmd.extend(["-f", compose_file])
    if environment and environment == "private":
        cmd.extend(["-f", "docker-compose.override.private.yml"])
    if environment and environment == "public":
        cmd.extend(["-f", "docker-compose.override.public.yml"])
    cmd.extend(["up", "-d"])
    run_command(cmd, extra_env=extra_env)


def compose_includes_supabase():
    """Return True when docker-compose.yml already includes Supabase compose file."""
    compose_path = "docker-compose.yml"
    if not os.path.exists(compose_path):
        return False
    try:
        with open(compose_path, "r", encoding="utf-8") as f:
            content = f.read()
        return "./supabase/docker/docker-compose.yml" in content
    except Exception:
        return False


def build_compose_without_include(source_path):
    """
    Create a temporary compose file without top-level `include:`.
    This avoids relative-path issues in podman-compose when included files are used.
    """
    with open(source_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("include:"):
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt.startswith(" ") or nxt.startswith("\t") or nxt.strip() == "":
                    i += 1
                    continue
                break
            continue
        out.append(line)
        i += 1

    fd, path = tempfile.mkstemp(prefix="localai-no-include-", suffix=".yml", dir=".")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(out)
    return path

def generate_searxng_secret_key():
    """Generate a secret key for SearXNG based on the current platform."""
    print("Checking SearXNG settings...")

    # Define paths for SearXNG settings files
    settings_dir = os.path.join("persistence", "searxng")
    settings_path = os.path.join(settings_dir, "settings.yml")
    settings_base_path = os.path.join(settings_dir, "settings-base.yml")
    repo_fallback_base = os.path.join("config", "searxng", "settings-base.yml")
    os.makedirs(settings_dir, exist_ok=True)

    # Check if settings-base.yml exists
    if not os.path.exists(settings_base_path):
        if os.path.exists(repo_fallback_base):
            print(f"SearXNG base settings not found in persistence, using {repo_fallback_base}...")
            try:
                shutil.copyfile(repo_fallback_base, settings_base_path)
                print(f"Copied {repo_fallback_base} to {settings_base_path}")
            except Exception as e:
                print(f"Warning: Could not copy fallback SearXNG base settings file: {e}")
                return
        else:
            print(f"Warning: SearXNG base settings file not found at {settings_base_path} or {repo_fallback_base}")
            return

    # Check if settings.yml exists, if not create it from settings-base.yml
    if not os.path.exists(settings_path):
        print(f"SearXNG settings.yml not found. Creating from {settings_base_path}...")
        try:
            shutil.copyfile(settings_base_path, settings_path)
            print(f"Created {settings_path} from {settings_base_path}")
        except Exception as e:
            print(f"Error creating settings.yml: {e}")
            return
    else:
        print(f"SearXNG settings.yml already exists at {settings_path}")

    print("Generating SearXNG secret key...")

    if not os.access(settings_path, os.W_OK):
        print(
            f"Warning: SearXNG settings file is not writable ({settings_path}). "
            "Skipping secret-key rotation."
        )
        return

    try:
        random_key = secrets.token_hex(32)
        with open(settings_path, "r", encoding="utf-8") as f:
            content = f.read()
        updated = content.replace("ultrasecretkey", random_key)
        with open(settings_path, "w", encoding="utf-8") as f:
            f.write(updated)
        print("SearXNG secret key generated successfully.")

    except Exception as e:
        print(f"Error generating SearXNG secret key: {e}")
        print("You may need to manually set the secret key in persistence/searxng/settings.yml.")

def check_and_fix_docker_compose_for_searxng(container_cli):
    """Check and modify docker-compose.yml for SearXNG first run."""
    docker_compose_path = "docker-compose.yml"
    if not os.path.exists(docker_compose_path):
        print(f"Warning: Docker Compose file not found at {docker_compose_path}")
        return

    try:
        # Read the docker-compose.yml file
        with open(docker_compose_path, 'r') as file:
            content = file.read()

        # Default to first run
        is_first_run = True

        # Check if runtime is running and if the SearXNG container exists
        try:
            # Check if the SearXNG container is running
            container_check = subprocess.run(
                [container_cli, "ps", "--filter", "name=searxng", "--format", "{{.Names}}"],
                capture_output=True, text=True, check=True
            )
            searxng_containers = container_check.stdout.strip().split('\n')

            # If SearXNG container is running, check inside for uwsgi.ini
            if any(container for container in searxng_containers if container):
                container_name = next(container for container in searxng_containers if container)
                print(f"Found running SearXNG container: {container_name}")

                # Check if uwsgi.ini exists inside the container
                container_check = subprocess.run(
                    [container_cli, "exec", container_name, "sh", "-c", "[ -f /etc/searxng/uwsgi.ini ] && echo 'found' || echo 'not_found'"],
                    capture_output=True, text=True, check=False
                )

                if "found" in container_check.stdout:
                    print("Found uwsgi.ini inside the SearXNG container - not first run")
                    is_first_run = False
                else:
                    print("uwsgi.ini not found inside the SearXNG container - first run")
                    is_first_run = True
            else:
                print("No running SearXNG container found - assuming first run")
        except Exception as e:
            print(f"Error checking Docker container: {e} - assuming first run")

        if is_first_run and "cap_drop: - ALL" in content:
            print("First run detected for SearXNG. Temporarily removing 'cap_drop: - ALL' directive...")
            # Temporarily comment out the cap_drop line
            modified_content = content.replace("cap_drop: - ALL", "# cap_drop: - ALL  # Temporarily commented out for first run")

            # Write the modified content back
            with open(docker_compose_path, 'w') as file:
                file.write(modified_content)

            print("Note: After the first run completes successfully, you should re-add 'cap_drop: - ALL' to docker-compose.yml for security reasons.")
        elif not is_first_run and "# cap_drop: - ALL  # Temporarily commented out for first run" in content:
            print("SearXNG has been initialized. Re-enabling 'cap_drop: - ALL' directive for security...")
            # Uncomment the cap_drop line
            modified_content = content.replace("# cap_drop: - ALL  # Temporarily commented out for first run", "cap_drop: - ALL")

            # Write the modified content back
            with open(docker_compose_path, 'w') as file:
                file.write(modified_content)

    except Exception as e:
        print(f"Error checking/modifying docker-compose.yml for SearXNG: {e}")

def main():
    parser = argparse.ArgumentParser(description='Start the local AI and Supabase services.')
    parser.add_argument('--profile', choices=['cpu', 'gpu-nvidia', 'gpu-amd', 'none'], default='cpu',
                      help='Profile to use for Docker Compose (default: cpu)')
    parser.add_argument('--environment', choices=['private', 'public'], default='private',
                      help='Environment to use for Docker Compose (default: private)')
    parser.add_argument('--with-openhands', action='store_true',
                      help='Also start OpenHands using compose profile "fabric-openhands"')
    args = parser.parse_args()
    extra_profiles = ["fabric-openhands"] if args.with_openhands else []

    runtime, compose_cmd = detect_runtime_and_compose()
    print(f"Using container runtime: {runtime}")
    effective_profile = args.profile
    local_ai_extra_env = {}

    if runtime == "podman" and os.geteuid() != 0:
        local_ai_extra_env.update(podman_rootless_default_env_overrides())
        if local_ai_extra_env:
            print(
                "Using rootless Podman port overrides: "
                + ", ".join(f"{k}={v}" for k, v in local_ai_extra_env.items())
            )

    if runtime == "podman" and args.profile == "gpu-nvidia":
        if not podman_nvidia_cdi_is_usable():
            raise RuntimeError(
                "Podman GPU CDI preflight failed for profile 'gpu-nvidia'. "
                "Failing fast because no CPU fallback is allowed for this profile."
            )

    local_ai_compose_file = "docker-compose.yml"
    if runtime == "podman" and compose_includes_supabase():
        local_ai_compose_file = build_compose_without_include("docker-compose.yml")
        print(f"Using podman-safe compose file: {local_ai_compose_file}")

    clone_supabase_repo()
    fix_windows_line_endings()
    socket_location = prepare_supabase_env(runtime)

    # Generate SearXNG secret key and check docker-compose.yml
    generate_searxng_secret_key()
    check_and_fix_docker_compose_for_searxng(runtime)

    stop_existing_containers(compose_cmd, effective_profile, local_ai_compose_file, extra_profiles, local_ai_extra_env)

    # Start Supabase first
    start_supabase(compose_cmd, args.environment, socket_location)

    # Give Supabase some time to initialize
    print("Waiting for Supabase to initialize...")
    time.sleep(10)

    # Then start the local AI services
    start_local_ai(compose_cmd, effective_profile, args.environment, local_ai_compose_file, extra_profiles, local_ai_extra_env)

if __name__ == "__main__":
    main()
