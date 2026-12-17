"""Curated Git repository manager (`repos.yaml` CRUD + shallow git clone/update)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import yaml

from forge.config import ForgeConfig
from forge.models import RepoEntry


def _derive_repo_name(url: str) -> str:
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    if tail.endswith(".git"):
        tail = tail[:-4]
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", tail).strip("-")
    return clean or "repo"


def load_repos(cfg: ForgeConfig) -> list[RepoEntry]:
    """Load repository definitions from `repos.yaml` and enrich with manifest commit hashes."""
    yaml_path = cfg.resolve_path(cfg.ingest.repos_yaml)
    if not yaml_path.exists():
        return []

    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    entries = [RepoEntry(**item) for item in raw.get("repos", [])]

    manifest = load_manifest(cfg)
    for entry in entries:
        meta = manifest.get(entry.name)
        if meta:
            entry.commit_hash = meta.get("commit_hash")
            entry.updated_at = meta.get("updated_at")
    return entries


def save_repos(cfg: ForgeConfig, repos: list[RepoEntry]) -> None:
    """Persist repository definitions cleanly back to `repos.yaml`."""
    yaml_path = cfg.resolve_path(cfg.ingest.repos_yaml)
    yaml_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "repos": [
            {
                "name": r.name,
                "url": r.url,
                "license": r.license,
                "tags": r.tags,
                "include_paths": r.include_paths,
                "exclude_paths": r.exclude_paths,
            }
            for r in repos
        ]
    }
    yaml_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def load_manifest(cfg: ForgeConfig) -> dict[str, dict[str, str]]:
    manifest_path = cfg.resolve_path(cfg.ingest.manifest_file)
    if not manifest_path.exists():
        return {}
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_manifest(cfg: ForgeConfig, manifest: dict[str, dict[str, str]]) -> None:
    manifest_path = cfg.resolve_path(cfg.ingest.manifest_file)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")


def add_repo(
    cfg: ForgeConfig,
    url: str,
    name: Optional[str] = None,
    license_name: str = "MIT",
    tags: Optional[list[str]] = None,
    include_paths: Optional[list[str]] = None,
    exclude_paths: Optional[list[str]] = None,
) -> RepoEntry:
    """Add a new repository to `repos.yaml`."""
    repos = load_repos(cfg)
    repo_name = name or _derive_repo_name(url)
    if any(r.name == repo_name for r in repos):
        raise ValueError(f"Repository '{repo_name}' is already registered in repos.yaml.")

    entry = RepoEntry(
        name=repo_name,
        url=url,
        license=license_name,
        tags=tags or [],
        include_paths=include_paths or [],
        exclude_paths=exclude_paths or [],
    )
    repos.append(entry)
    save_repos(cfg, repos)
    return entry


def remove_repo(cfg: ForgeConfig, name: str, delete_clone: bool = True) -> bool:
    """Remove a repository from `repos.yaml` (and optionally its local clone)."""
    repos = load_repos(cfg)
    remaining = [r for r in repos if r.name != name]
    if len(remaining) == len(repos):
        return False

    save_repos(cfg, remaining)
    manifest = load_manifest(cfg)
    if name in manifest:
        manifest.pop(name, None)
        save_manifest(cfg, manifest)

    if delete_clone:
        repo_dir = cfg.resolve_path(cfg.ingest.repos_dir) / name
        if repo_dir.exists():
            shutil.rmtree(repo_dir, ignore_errors=True)
    return True


def _get_git_commit(repo_dir: Path) -> str:
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode == 0:
        return res.stdout.strip()
    return "unknown"


def update_repos(
    cfg: ForgeConfig,
    names: Optional[list[str]] = None,
    timeout_s: int = 120,
) -> list[dict[str, str]]:
    """Shallow-clone (`--depth 1`) or pull updates for configured repositories."""
    repos = load_repos(cfg)
    if names:
        wanted = set(names)
        repos = [r for r in repos if r.name in wanted]

    repos_root = cfg.resolve_path(cfg.ingest.repos_dir)
    repos_root.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(cfg)
    results: list[dict[str, str]] = []

    for repo in repos:
        target_dir = repos_root / repo.name
        try:
            if (target_dir / ".git").exists():
                fetch = subprocess.run(
                    ["git", "pull", "--ff-only", "--depth", "1"],
                    cwd=str(target_dir),
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
                if fetch.returncode != 0:
                    # Fallback hard fetch in shallow repo with rewritten history
                    subprocess.run(
                        ["git", "fetch", "--depth", "1", "origin"],
                        cwd=str(target_dir),
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                        check=True,
                    )
                    subprocess.run(
                        ["git", "reset", "--hard", "FETCH_HEAD"],
                        cwd=str(target_dir),
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=True,
                    )
                action = "updated"
            else:
                if target_dir.exists():
                    shutil.rmtree(target_dir, ignore_errors=True)
                if repo.include_paths:
                    sparse_ok = False
                    try:
                        subprocess.run(
                            [
                                "git", "clone", "--depth", "1", "--single-branch",
                                "--filter=blob:none", "--sparse", repo.url, str(target_dir),
                            ],
                            capture_output=True,
                            text=True,
                            timeout=timeout_s,
                            check=True,
                        )
                        subprocess.run(
                            ["git", "sparse-checkout", "set", "--no-cone", *repo.include_paths],
                            cwd=str(target_dir),
                            capture_output=True,
                            text=True,
                            timeout=timeout_s,
                            check=True,
                        )
                        sparse_ok = True
                    except Exception:
                        if target_dir.exists():
                            shutil.rmtree(target_dir, ignore_errors=True)
                    if not sparse_ok:
                        subprocess.run(
                            ["git", "clone", "--depth", "1", "--single-branch", repo.url, str(target_dir)],
                            capture_output=True,
                            text=True,
                            timeout=timeout_s,
                            check=True,
                        )
                else:
                    subprocess.run(
                        ["git", "clone", "--depth", "1", "--single-branch", repo.url, str(target_dir)],
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                        check=True,
                    )
                action = "cloned"

            commit_hash = _get_git_commit(target_dir)
            updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            manifest[repo.name] = {
                "url": repo.url,
                "license": repo.license,
                "commit_hash": commit_hash,
                "updated_at": updated_at,
            }
            save_manifest(cfg, manifest)
            results.append(
                {
                    "name": repo.name,
                    "status": action,
                    "commit_hash": commit_hash[:12],
                    "license": repo.license,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "name": repo.name,
                    "status": "error",
                    "commit_hash": manifest.get(repo.name, {}).get("commit_hash", "-")[:12],
                    "detail": str(exc),
                }
            )
    return results
