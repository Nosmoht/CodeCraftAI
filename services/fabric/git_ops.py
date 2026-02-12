from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus, urlparse

import httpx

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
GITHUB_OWNER = os.getenv("GITHUB_OWNER", "").strip()
GITLAB_TOKEN = os.getenv("GITLAB_TOKEN", "").strip()
GITLAB_NAMESPACE = os.getenv("GITLAB_NAMESPACE", "").strip()
GIT_DEFAULT_PROVIDER = os.getenv("GIT_DEFAULT_PROVIDER", "github").strip().lower()
GIT_DEFAULT_BASE_BRANCH = os.getenv("GIT_DEFAULT_BASE_BRANCH", "main").strip() or "main"
GIT_BRANCH_PREFIX = os.getenv("GIT_BRANCH_PREFIX", "fabric").strip().strip("/")

GIT_AUTHOR_NAME = os.getenv("GIT_AUTHOR_NAME", "Autonomous Fabric").strip()
GIT_AUTHOR_EMAIL = os.getenv("GIT_AUTHOR_EMAIL", "fabric@local").strip()
GIT_COMMIT_MESSAGE = os.getenv("GIT_COMMIT_MESSAGE", "chore: autonomous fabric update").strip()


def _run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=False)


def infer_provider(spec: dict[str, Any]) -> str:
    provider = str(spec.get("repo_provider") or "").strip().lower()
    if provider in {"github", "gitlab"}:
        return provider

    clone_url = str(spec.get("repo_clone_url") or spec.get("repo_remote_url") or "").lower()
    if "gitlab.com" in clone_url:
        return "gitlab"
    if "github.com" in clone_url:
        return "github"
    return GIT_DEFAULT_PROVIDER if GIT_DEFAULT_PROVIDER in {"github", "gitlab"} else "github"


def _token_for_provider(provider: str) -> str:
    if provider == "github":
        return GITHUB_TOKEN
    if provider == "gitlab":
        return GITLAB_TOKEN
    return ""


def with_auth(remote_url: str, provider: str) -> str:
    token = _token_for_provider(provider)
    if not token or not remote_url.startswith("https://"):
        return remote_url

    safe = quote(token, safe="")
    if provider == "github":
        return remote_url.replace("https://", f"https://x-access-token:{safe}@", 1)
    if provider == "gitlab":
        return remote_url.replace("https://", f"https://oauth2:{safe}@", 1)
    return remote_url


def _branch_name(spec: dict[str, Any]) -> str:
    branch = str(spec.get("repo_branch") or "").strip()
    if branch:
        return branch
    prefix = GIT_BRANCH_PREFIX or "fabric"
    return f"{prefix}/autonomous-update"


def _base_branch(spec: dict[str, Any]) -> str:
    branch = str(spec.get("repo_base_branch") or "").strip()
    return branch or GIT_DEFAULT_BASE_BRANCH


def _parse_owner_repo(remote_url: str) -> tuple[str, str]:
    url = remote_url.strip()
    if not url:
        raise RuntimeError("missing repository URL")

    if url.startswith("git@"):
        # git@github.com:owner/repo(.git)
        if ":" not in url:
            raise RuntimeError(f"unsupported git SSH remote format: {url}")
        path = url.split(":", 1)[1].strip("/")
    else:
        parsed = urlparse(url)
        path = parsed.path.strip("/")

    if path.endswith(".git"):
        path = path[:-4]

    parts = path.split("/")
    if len(parts) < 2:
        raise RuntimeError(f"could not parse owner/repo from remote URL: {url}")
    owner = "/".join(parts[:-1])
    repo = parts[-1]
    return owner, repo


def _ensure_git_repo(target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    if (target_dir / ".git").exists():
        return
    init = _run(["git", "init"], cwd=target_dir)
    if init.returncode != 0:
        raise RuntimeError(f"git init failed: {init.stderr.strip()[:240]}")


def _configure_author(target_dir: Path) -> None:
    _run(["git", "config", "user.name", GIT_AUTHOR_NAME], cwd=target_dir)
    _run(["git", "config", "user.email", GIT_AUTHOR_EMAIL], cwd=target_dir)


def _set_remote_origin(target_dir: Path, remote_url: str, provider: str) -> None:
    auth_url = with_auth(remote_url, provider)
    has_origin = _run(["git", "remote", "get-url", "origin"], cwd=target_dir)
    if has_origin.returncode == 0:
        set_remote = _run(["git", "remote", "set-url", "origin", auth_url], cwd=target_dir)
        if set_remote.returncode != 0:
            raise RuntimeError(f"git remote set-url failed: {set_remote.stderr.strip()[:240]}")
        return
    add_remote = _run(["git", "remote", "add", "origin", auth_url], cwd=target_dir)
    if add_remote.returncode != 0:
        raise RuntimeError(f"git remote add failed: {add_remote.stderr.strip()[:240]}")


def _checkout_branch(target_dir: Path, branch: str) -> None:
    checkout = _run(["git", "checkout", "-B", branch], cwd=target_dir)
    if checkout.returncode != 0:
        raise RuntimeError(f"git checkout -B failed: {(checkout.stderr or checkout.stdout).strip()[:300]}")


def _head_sha(target_dir: Path) -> str | None:
    head = _run(["git", "rev-parse", "HEAD"], cwd=target_dir)
    if head.returncode != 0:
        return None
    return (head.stdout or "").strip() or None


async def create_repo(spec: dict[str, Any]) -> dict[str, str]:
    provider = infer_provider(spec)
    repo_name = str(spec.get("repo_name") or "").strip()
    visibility = str(spec.get("repo_visibility") or "private").strip().lower()
    private = visibility != "public"
    if not repo_name:
        raise RuntimeError("repo_name is required for repo_create")

    if provider == "github":
        if not GITHUB_TOKEN:
            raise RuntimeError("GITHUB_TOKEN is required for GitHub repo_create")
        headers = {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
        payload: dict[str, Any] = {"name": repo_name, "private": private, "auto_init": False}
        endpoint = "https://api.github.com/user/repos"
        if GITHUB_OWNER:
            endpoint = f"https://api.github.com/orgs/{GITHUB_OWNER}/repos"
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
            if response.status_code >= 300:
                raise RuntimeError(f"github create failed: {response.status_code} {response.text[:240]}")
            data = response.json()
        return {
            "provider": "github",
            "name": repo_name,
            "remote_url": data.get("clone_url") or f"https://github.com/{data['full_name']}.git",
        }

    if provider == "gitlab":
        if not GITLAB_TOKEN:
            raise RuntimeError("GITLAB_TOKEN is required for GitLab repo_create")
        headers = {"PRIVATE-TOKEN": GITLAB_TOKEN}
        payload = {"name": repo_name, "visibility": visibility if visibility in {"private", "internal", "public"} else "private"}
        if GITLAB_NAMESPACE:
            payload["namespace_id"] = GITLAB_NAMESPACE
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post("https://gitlab.com/api/v4/projects", headers=headers, data=payload)
            if response.status_code >= 300:
                raise RuntimeError(f"gitlab create failed: {response.status_code} {response.text[:240]}")
            data = response.json()
        return {"provider": "gitlab", "name": repo_name, "remote_url": data["http_url_to_repo"]}

    raise RuntimeError(f"unsupported repo provider: {provider}")


def clone_repo(spec: dict[str, Any], target_dir: Path) -> dict[str, str]:
    provider = infer_provider(spec)
    clone_url = str(spec.get("repo_clone_url") or spec.get("repo_remote_url") or "").strip()
    if not clone_url:
        raise RuntimeError("repo_clone_url (or repo_remote_url) is required for repo_clone")

    if target_dir.exists() and any(target_dir.iterdir()):
        return {"provider": provider, "remote_url": clone_url, "status": "already_present"}

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    auth_url = with_auth(clone_url, provider)
    res = _run(["git", "clone", auth_url, str(target_dir)])
    if res.returncode != 0:
        raise RuntimeError(f"git clone failed: {res.stderr.strip()[:300]}")
    return {"provider": provider, "remote_url": clone_url, "status": "cloned"}


def create_branch(spec: dict[str, Any], target_dir: Path) -> dict[str, str]:
    branch = _branch_name(spec)
    _ensure_git_repo(target_dir)
    _configure_author(target_dir)
    _checkout_branch(target_dir, branch)
    return {"status": "ready", "branch": branch}


def push_repo(spec: dict[str, Any], target_dir: Path) -> dict[str, Any]:
    provider = infer_provider(spec)
    remote_url = str(spec.get("repo_remote_url") or spec.get("repo_clone_url") or "").strip()
    if not remote_url:
        raise RuntimeError("repo_remote_url (or repo_clone_url) is required for repo_push")

    branch = _branch_name(spec)

    _ensure_git_repo(target_dir)
    _configure_author(target_dir)
    _set_remote_origin(target_dir, remote_url, provider)
    _checkout_branch(target_dir, branch)

    _run(["git", "add", "-A"], cwd=target_dir)

    commit_message = str(spec.get("repo_commit_message") or GIT_COMMIT_MESSAGE).strip() or GIT_COMMIT_MESSAGE
    commit = _run(["git", "commit", "-m", commit_message], cwd=target_dir)
    nothing_to_commit = "nothing to commit" in (commit.stderr + commit.stdout).lower()
    if commit.returncode != 0 and not nothing_to_commit:
        raise RuntimeError(f"git commit failed: {(commit.stderr or commit.stdout).strip()[:240]}")

    push = _run(["git", "push", "-u", "origin", branch], cwd=target_dir)
    if push.returncode != 0:
        raise RuntimeError(f"git push failed: {push.stderr.strip()[:300]}")

    return {
        "provider": provider,
        "remote_url": remote_url,
        "status": "pushed",
        "branch": branch,
        "base_branch": _base_branch(spec),
        "commit_sha": _head_sha(target_dir),
        "commit_created": not nothing_to_commit,
    }


async def create_pull_request(spec: dict[str, Any]) -> dict[str, Any]:
    provider = infer_provider(spec)
    remote_url = str(spec.get("repo_remote_url") or spec.get("repo_clone_url") or "").strip()
    if not remote_url:
        raise RuntimeError("repo_remote_url (or repo_clone_url) is required for repo_pr_create")

    head_branch = _branch_name(spec)
    base_branch = _base_branch(spec)
    pr_title = str(spec.get("repo_pr_title") or f"chore: autonomous update for {head_branch}").strip()
    pr_body = str(spec.get("repo_pr_body") or "Automated changes generated by Autonomous Software Fabric.").strip()

    owner, repo = _parse_owner_repo(remote_url)

    if provider == "github":
        if not GITHUB_TOKEN:
            raise RuntimeError("GITHUB_TOKEN is required for GitHub repo_pr_create")
        headers = {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
        payload = {"title": pr_title, "head": head_branch, "base": base_branch, "body": pr_body}
        endpoint = f"https://api.github.com/repos/{owner}/{repo}/pulls"
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
            if response.status_code == 422:
                query = f"{endpoint}?state=open&head={owner}:{head_branch}&base={base_branch}"
                existing = await client.get(query, headers=headers)
                if existing.status_code < 300:
                    items = existing.json() if isinstance(existing.json(), list) else []
                    if items:
                        item = items[0]
                        return {
                            "provider": "github",
                            "status": "already_exists",
                            "pr_url": item.get("html_url"),
                            "pr_number": item.get("number"),
                            "branch": head_branch,
                            "base_branch": base_branch,
                        }
            if response.status_code >= 300:
                raise RuntimeError(f"github pr create failed: {response.status_code} {response.text[:240]}")
            data = response.json()
        return {
            "provider": "github",
            "status": "opened",
            "pr_url": data.get("html_url"),
            "pr_number": data.get("number"),
            "branch": head_branch,
            "base_branch": base_branch,
        }

    if provider == "gitlab":
        if not GITLAB_TOKEN:
            raise RuntimeError("GITLAB_TOKEN is required for GitLab repo_pr_create")
        headers = {"PRIVATE-TOKEN": GITLAB_TOKEN}
        project_id = quote_plus(f"{owner}/{repo}")
        endpoint = f"https://gitlab.com/api/v4/projects/{project_id}/merge_requests"
        payload = {
            "source_branch": head_branch,
            "target_branch": base_branch,
            "title": pr_title,
            "description": pr_body,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(endpoint, headers=headers, data=payload)
            if response.status_code in {409, 422}:
                existing = await client.get(
                    endpoint,
                    headers=headers,
                    params={"state": "opened", "source_branch": head_branch, "target_branch": base_branch},
                )
                if existing.status_code < 300:
                    items = existing.json() if isinstance(existing.json(), list) else []
                    if items:
                        item = items[0]
                        return {
                            "provider": "gitlab",
                            "status": "already_exists",
                            "pr_url": item.get("web_url"),
                            "pr_number": item.get("iid"),
                            "branch": head_branch,
                            "base_branch": base_branch,
                        }
            if response.status_code >= 300:
                raise RuntimeError(f"gitlab mr create failed: {response.status_code} {response.text[:240]}")
            data = response.json()
        return {
            "provider": "gitlab",
            "status": "opened",
            "pr_url": data.get("web_url"),
            "pr_number": data.get("iid"),
            "branch": head_branch,
            "base_branch": base_branch,
        }

    raise RuntimeError(f"unsupported repo provider for repo_pr_create: {provider}")
