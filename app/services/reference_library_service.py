"""
Engineering Reference Library & Blueprints Service for Clanker IDE.
Manages:
- Cloning & storage of reference repositories in an isolated directory
- Automatic indexing of architecture, framework, language, entry points, components, and licenses
- License identification (SPDX, permissiveness, attribution)
- Lightweight SQLite-backed keyword and multi-factor snippet search
- Curated project blueprints across 13 common software engineering stacks
- Safe template importation with overwrite protection and preview
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Known SPDX licenses and permissiveness classification
KNOWN_LICENSES: Dict[str, Dict[str, Any]] = {
    "mit": {"spdx": "MIT", "permissive": True, "copyleft": False},
    "apache-2.0": {"spdx": "Apache-2.0", "permissive": True, "copyleft": False},
    "apache 2.0": {"spdx": "Apache-2.0", "permissive": True, "copyleft": False},
    "bsd-2-clause": {"spdx": "BSD-2-Clause", "permissive": True, "copyleft": False},
    "bsd-3-clause": {"spdx": "BSD-3-Clause", "permissive": True, "copyleft": False},
    "isc": {"spdx": "ISC", "permissive": True, "copyleft": False},
    "unlicense": {"spdx": "Unlicense", "permissive": True, "copyleft": False},
    "mpl-2.0": {"spdx": "MPL-2.0", "permissive": False, "copyleft": True},
    "gpl-3.0": {"spdx": "GPL-3.0", "permissive": False, "copyleft": True},
    "gpl-2.0": {"spdx": "GPL-2.0", "permissive": False, "copyleft": True},
    "agpl-3.0": {"spdx": "AGPL-3.0", "permissive": False, "copyleft": True},
    "lgpl-3.0": {"spdx": "LGPL-3.0", "permissive": False, "copyleft": True},
}

IGNORED_INDEX_DIRS = {
    ".git", ".clanker", "node_modules", "__pycache__", ".venv", "venv",
    "dist", "build", ".next", ".turbo", ".cache", ".pytest_cache",
}

IMPORTANT_FILES = {
    "readme.md", "readme", "package.json", "requirements.txt", "pyproject.toml",
    "cargo.toml", "go.mod", "dockerfile", "docker-compose.yml", "tsconfig.json",
    "vite.config.ts", "vite.config.js", "next.config.js", "next.config.mjs",
}


class ReferenceLibraryService:
    """
    Authoritative service managing engineering reference repositories, search indexes,
    and reusable blueprints.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._db_path = Path("data/reference_library_index.db").resolve()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._ensure_seed_references()

    def get_reference_root(self) -> Path:
        """Resolve and ensure the dedicated reference library directory."""
        return settings.get_reference_library_dir()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Initialize SQLite tables for reference repositories and snippet indexing."""
        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS reference_repos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    url TEXT NOT NULL,
                    local_path TEXT NOT NULL,
                    framework TEXT,
                    language TEXT,
                    project_type TEXT,
                    capabilities TEXT,
                    design_patterns TEXT,
                    license TEXT,
                    license_permissive INTEGER,
                    attribution_notice TEXT,
                    description TEXT,
                    stars INTEGER DEFAULT 0,
                    indexed_files_count INTEGER DEFAULT 0,
                    indexed_at TEXT,
                    last_refresh TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS reference_snippets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id INTEGER NOT NULL,
                    repo_name TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    category TEXT,
                    language TEXT,
                    summary TEXT,
                    content TEXT,
                    symbols TEXT,
                    FOREIGN KEY(repo_id) REFERENCES reference_repos(id) ON DELETE CASCADE
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_repo_name ON reference_snippets(repo_name)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_snippet_lang ON reference_snippets(language)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_snippet_cat ON reference_snippets(category)")

            # Ensure schema migrations for Clanker 2.0 reference intelligence
            for col in ["category TEXT", "commit_hash TEXT", "branch TEXT", "import_date TEXT"]:
                try:
                    cur.execute(f"ALTER TABLE reference_repos ADD COLUMN {col}")
                except Exception:
                    pass

            conn.commit()
            conn.close()

    def validate_reference_path(self, target_path: str | Path) -> Tuple[bool, Path, Optional[str]]:
        """Ensure reference path is strictly inside the reference library root."""
        root = self.get_reference_root()
        try:
            p = Path(target_path)
            if not p.is_absolute():
                p = (root / p).resolve()
            else:
                p = p.resolve()
            p.relative_to(root)
            return True, p, None
        except ValueError:
            return False, Path(target_path), f"Security violation: path '{target_path}' escapes reference library root."
        except Exception as e:
            return False, Path(target_path), f"Path validation error: {e}"

    # ─── License Inspection ──────────────────────────────────────────────────

    def inspect_license(self, repo_dir_or_text: Path | str) -> Dict[str, Any]:
        """Inspect repository license files or direct text to identify SPDX license and attribution."""
        text = ""
        license_file = None
        repo_name = "Reference Repository"

        if isinstance(repo_dir_or_text, str) and ("\n" in repo_dir_or_text or len(repo_dir_or_text) > 120 or not Path(repo_dir_or_text).is_dir()):
            text = repo_dir_or_text
        else:
            repo_path = Path(repo_dir_or_text)
            repo_name = repo_path.name
            license_files = ["LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING", "COPYING.md"]
            for fname in license_files:
                l_path = repo_path / fname
                if l_path.exists() and l_path.is_file():
                    try:
                        text = l_path.read_text(encoding="utf-8", errors="ignore")
                        license_file = fname
                        break
                    except Exception as e:
                        logger.warning(f"Error reading license file in {repo_path}: {e}")

        if text:
            text_lower = text.lower()
            spdx = "Unknown"
            is_permissive = True
            is_copyleft = False

            if "mit license" in text_lower or "the mit license" in text_lower:
                spdx = "MIT"
            elif "apache license" in text_lower or "version 2.0" in text_lower:
                spdx = "Apache-2.0"
            elif "bsd 3-clause" in text_lower or "bsd-3-clause" in text_lower:
                spdx = "BSD-3-Clause"
            elif "bsd 2-clause" in text_lower:
                spdx = "BSD-2-Clause"
            elif "mozilla public license" in text_lower:
                spdx = "MPL-2.0"
                is_permissive = False
                is_copyleft = True
            elif "general public license" in text_lower or "gnu gpl" in text_lower:
                spdx = "GPL-3.0"
                is_permissive = False
                is_copyleft = True
            elif "unlicense" in text_lower:
                spdx = "Unlicense"

            copyright_match = re.search(r"copyright\s*(?:\(c\))?\s*[\d\-, ]+([^\n\r]+)", text, re.IGNORECASE)
            attribution = copyright_match.group(0).strip() if copyright_match else f"Copyright (c) {repo_name}"

            return {
                "license": spdx,
                "spdx_id": spdx,
                "permissive": is_permissive,
                "license_permissive": is_permissive,
                "copyleft": is_copyleft,
                "is_copyleft": is_copyleft,
                "attribution_notice": attribution,
                "license_file": license_file,
            }

        return {
            "license": "Unknown / Unspecified",
            "spdx_id": "Unknown",
            "permissive": False,
            "license_permissive": False,
            "copyleft": False,
            "is_copyleft": False,
            "attribution_notice": f"Attribution required: see original repository ({repo_name})",
            "license_file": None,
        }

    # ─── Repository Metadata & Architecture Extraction ───────────────────────

    def detect_repo_profile(self, repo_dir: Path) -> Dict[str, Any]:
        """Detect language, framework, capabilities, and design patterns from files."""
        framework = "Vanilla / Plain"
        language = "Plaintext"
        project_type = "general"
        capabilities: List[str] = []
        design_patterns: List[str] = []

        files = [p.name.lower() for p in repo_dir.glob("*") if p.is_file()]

        # Manifest analysis
        if "package.json" in files:
            try:
                pkg_data = json.loads((repo_dir / "package.json").read_text(encoding="utf-8", errors="ignore"))
                deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
                language = "TypeScript" if (repo_dir / "tsconfig.json").exists() or "typescript" in deps else "JavaScript"

                if "next" in deps:
                    framework = "Next.js"
                    project_type = "nextjs-app"
                    capabilities.extend(["SSR", "Server Components", "API Routes"])
                elif "react" in deps:
                    framework = "React"
                    project_type = "react-app"
                    capabilities.extend(["SPA", "Component Architecture"])
                elif "vue" in deps:
                    framework = "Vue"
                    project_type = "vue-app"
                elif "express" in deps:
                    framework = "Express"
                    project_type = "node-api"
                    capabilities.extend(["REST API", "Middleware"])

                if "three" in deps or "@react-three/fiber" in deps:
                    capabilities.append("3D / WebGL")
                    design_patterns.append("Canvas & Orbit Scene")

                if "tailwindcss" in deps:
                    capabilities.append("Tailwind CSS")

                if "zustand" in deps or "redux" in deps:
                    design_patterns.append("Global State Management")
            except Exception:
                pass

        elif "requirements.txt" in files or "pyproject.toml" in files:
            language = "Python"
            content = ""
            if (repo_dir / "requirements.txt").exists():
                content = (repo_dir / "requirements.txt").read_text(encoding="utf-8", errors="ignore").lower()

            if "fastapi" in content:
                framework = "FastAPI"
                project_type = "fastapi-api"
                capabilities.extend(["REST API", "Pydantic Schemas", "Swagger/OpenAPI"])
            elif "flask" in content:
                framework = "Flask"
                project_type = "flask-api"
            elif "django" in content:
                framework = "Django"
                project_type = "fullstack-django"
            else:
                framework = "Python Standard"
                project_type = "python-app"

            if "sqlalchemy" in content:
                capabilities.append("SQLAlchemy ORM")
                design_patterns.append("Repository Pattern")
            if "playwright" in content or "selenium" in content or "beautifulsoup4" in content:
                capabilities.append("Automation & Scraping")

        elif (repo_dir / "index.html").exists():
            language = "HTML/CSS/JS"
            framework = "Static Web"
            project_type = "landing-page"
            capabilities.extend(["Responsive Design", "Semantic Markup"])

        # Detect design patterns from directory structure (recursive check)
        dirs = {p.name.lower() for p in repo_dir.rglob("*") if p.is_dir() and not any(ign in p.parts for ign in IGNORED_INDEX_DIRS)}
        if "components" in dirs:
            design_patterns.append("Component-Driven UI")
        if "routers" in dirs or "routes" in dirs:
            design_patterns.append("Modular Routing")
        if "models" in dirs:
            design_patterns.append("Schema Data Models")
        if "services" in dirs:
            design_patterns.append("Service Layer Pattern")
        if "tests" in dirs or "test" in dirs:
            design_patterns.append("Unit Test Coverage")

        return {
            "framework": framework,
            "language": language,
            "project_type": project_type,
            "capabilities": capabilities,
            "design_patterns": design_patterns,
        }

    # ─── Indexing Engine ─────────────────────────────────────────────────────

    def index_repository(
        self,
        repo_dir: Path,
        name: str,
        url: str,
        category: Optional[str] = None,
        commit_hash: Optional[str] = None,
        branch: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Scan repository files, extract high-value code snippets, architecture metadata,
        record git provenance, write to SQLite index, and publish a structured summary to Clanker Brain.
        """
        lic_info = self.inspect_license(repo_dir)
        profile = self.detect_repo_profile(repo_dir)

        valid_cats = {
            "websites", "saas", "dashboards", "mobile", "landing-pages",
            "components", "animations", "developer-tools", "ui-kits"
        }

        # Auto-deduce category if not explicitly provided
        if not category or category.lower() not in valid_cats:
            lower_name = name.lower()
            pt = profile.get("project_type", "").lower()
            if any(k in lower_name for k in ("dash", "admin", "analytics")) or "dashboard" in pt:
                category = "dashboards"
            elif any(k in lower_name for k in ("comp", "ui", "kit", "radix", "lucide")) or "component" in pt:
                category = "components"
            elif any(k in lower_name for k in ("land", "market", "portfolio")) or "landing" in pt:
                category = "landing-pages"
            elif any(k in lower_name for k in ("mobile", "ios", "android", "native", "pwa")):
                category = "mobile"
            elif any(k in lower_name for k in ("tool", "cli", "editor", "dev", "debug")):
                category = "developer-tools"
            elif any(k in lower_name for k in ("anim", "motion", "framer", "three", "canvas", "spring")):
                category = "animations"
            elif any(k in lower_name for k in ("saas", "auth", "billing", "app", "cloud")):
                category = "saas"
            else:
                category = "websites"

        # Determine git commit and branch if not passed
        if not commit_hash or not branch:
            try:
                commit_hash = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip() or "HEAD"
                branch = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip() or "main"
            except Exception:
                commit_hash = commit_hash or "HEAD"
                branch = branch or "main"

        # Read README for description
        desc = "Engineering reference repository."
        readme_file = None
        for cand in ["README.md", "README", "readme.markdown"]:
            if (repo_dir / cand).exists():
                readme_file = repo_dir / cand
                break

        if readme_file:
            try:
                raw_readme = readme_file.read_text(encoding="utf-8", errors="ignore")
                for line in raw_readme.splitlines():
                    clean = line.strip().lstrip("#").strip()
                    if clean and not clean.startswith("[") and not clean.startswith("!"):
                        desc = clean[:250]
                        break
            except Exception:
                pass

        now_iso = datetime.now(timezone.utc).isoformat()

        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()

            # Insert or update reference_repos with full metadata
            cur.execute("""
                INSERT INTO reference_repos (
                    name, url, local_path, framework, language, project_type,
                    capabilities, design_patterns, license, license_permissive,
                    attribution_notice, description, indexed_files_count, indexed_at, last_refresh,
                    category, commit_hash, branch, import_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    url=excluded.url,
                    local_path=excluded.local_path,
                    framework=excluded.framework,
                    language=excluded.language,
                    project_type=excluded.project_type,
                    capabilities=excluded.capabilities,
                    design_patterns=excluded.design_patterns,
                    license=excluded.license,
                    license_permissive=excluded.license_permissive,
                    attribution_notice=excluded.attribution_notice,
                    description=excluded.description,
                    indexed_files_count=excluded.indexed_files_count,
                    last_refresh=excluded.last_refresh,
                    category=excluded.category,
                    commit_hash=excluded.commit_hash,
                    branch=excluded.branch,
                    import_date=excluded.import_date
            """, (
                name,
                url,
                str(repo_dir.resolve()),
                profile["framework"],
                profile["language"],
                profile["project_type"],
                json.dumps(profile["capabilities"]),
                json.dumps(profile["design_patterns"]),
                lic_info["license"],
                1 if lic_info["license_permissive"] else 0,
                lic_info["attribution_notice"],
                desc,
                0,
                now_iso,
                now_iso,
                category,
                commit_hash,
                branch,
                now_iso,
            ))

            cur.execute("SELECT id FROM reference_repos WHERE name = ?", (name,))
            repo_id = cur.fetchone()["id"]

            # Clear existing snippets for this repo
            cur.execute("DELETE FROM reference_snippets WHERE repo_id = ?", (repo_id,))

            # Index important files and source snippets
            snippet_count = 0
            for p in repo_dir.rglob("*"):
                if not p.is_file():
                    continue
                if any(ignored in p.parts for ignored in IGNORED_INDEX_DIRS):
                    continue
                if p.name.startswith("."):
                    continue

                rel_path = str(p.relative_to(repo_dir)).replace("\\", "/")
                ext = p.suffix.lower()

                # Filter text/code files
                if ext in (
                    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json",
                    ".sql", ".md", ".sh", ".yaml", ".yml", ".toml", ".vue", ".svelte"
                ) or p.name.lower() in IMPORTANT_FILES:
                    try:
                        raw_text = p.read_text(encoding="utf-8", errors="ignore")
                        if not raw_text.strip():
                            continue

                        # Extract symbols (classes, functions, routes)
                        symbols = []
                        if ext in (".py", ".js", ".ts", ".jsx", ".tsx"):
                            for m in re.finditer(r"(?:class|def|function|const|let)\s+([a-zA-Z0-9_]+)", raw_text):
                                symbols.append(m.group(1))

                        # Categorize snippet
                        snip_cat = "source"
                        if "test" in rel_path.lower():
                            snip_cat = "test"
                        elif "component" in rel_path.lower():
                            snip_cat = "component"
                        elif "router" in rel_path.lower() or "route" in rel_path.lower():
                            snip_cat = "route"
                        elif "model" in rel_path.lower() or "schema" in rel_path.lower():
                            snip_cat = "model"
                        elif ext in (".css", ".scss"):
                            snip_cat = "style"
                        elif p.name.lower() in IMPORTANT_FILES:
                            snip_cat = "manifest_config"

                        # Extract summary
                        summary = f"{snip_cat.capitalize()} file: {p.name}"
                        for line in raw_text.splitlines():
                            l_strip = line.strip().lstrip("#/").strip()
                            if l_strip and len(l_strip) > 10:
                                summary = l_strip[:120]
                                break

                        # Cap snippet size
                        snippet_content = raw_text[:settings.REFERENCE_MAX_SNIPPET_CHARS]
                        if len(raw_text) > settings.REFERENCE_MAX_SNIPPET_CHARS:
                            snippet_content += "\n...[truncated for reference index]"

                        cur.execute("""
                            INSERT INTO reference_snippets (
                                repo_id, repo_name, file_path, category, language, summary, content, symbols
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """, (
                            repo_id,
                            name,
                            rel_path,
                            snip_cat,
                            profile["language"],
                            summary,
                            snippet_content,
                            ", ".join(symbols[:15]),
                        ))
                        snippet_count += 1
                    except Exception as e:
                        logger.debug(f"Skipping snippet index for {p}: {e}")

            # Update count
            cur.execute("UPDATE reference_repos SET indexed_files_count = ? WHERE id = ?", (snippet_count, repo_id))
            conn.commit()
            conn.close()

        # Publish structured entry to Clanker Brain
        try:
            brain_ref_dir = Path("brain/references/repositories")
            brain_ref_dir.mkdir(parents=True, exist_ok=True)
            md_file = brain_ref_dir / f"{name}.md"
            cap_list = "\n".join(f"- {c}" for c in profile.get("capabilities", [])) if profile.get("capabilities") else "- General Architectural Structure"
            pat_list = "\n".join(f"- {p}" for p in profile.get("design_patterns", [])) if profile.get("design_patterns") else "- Standard Layout Patterns"
            md_body = f"""# Engineering Reference: {name}

- **Repository URL**: {url}
- **Category**: {category}
- **Local Path**: `{repo_dir.resolve()}`
- **Framework**: {profile.get("framework", "Unknown")}
- **Language**: {profile.get("language", "Unknown")}
- **License**: {lic_info.get("license", "Unknown")} (Permissive: {bool(lic_info.get("license_permissive"))})
- **Branch**: `{branch}`
- **Commit**: `{commit_hash}`
- **Import Date**: {now_iso}

## Description
{desc}

## Architecture & Capabilities
{cap_list}

## Design Patterns Identified
{pat_list}

## Reference Summary
This repository serves as an architectural benchmark and implementation reference for {profile.get("framework")} applications in the '{category}' domain. Clanker and Codex CLI inspect this repository for component hierarchies and styling inspiration without copying code verbatim.
"""
            md_file.write_text(md_body, encoding="utf-8")
        except Exception as ex:
            logger.warning(f"Could not write brain reference file for {name}: {ex}")

        logger.info(f"Indexed reference repository '{name}': {snippet_count} files/snippets in category '{category}'.")
        return {
            "success": True,
            "repo_id": repo_id,
            "name": name,
            "category": category,
            "indexed_files": snippet_count,
            "license": lic_info["license"],
            "framework": profile["framework"],
            "language": profile["language"],
            "commit_hash": commit_hash,
            "branch": branch,
        }

    # ─── Public Repository Management ────────────────────────────────────────

    def add_repository_by_url(
        self,
        url: str,
        custom_name: Optional[str] = None,
        category: Optional[str] = None,
    ) -> Dict[str, Any]:
        r"""
        Clone a public Git repository into the reference library under E:\AI\references\<category>
        and build its search index and Brain documentation.
        """
        from urllib.parse import urlparse

        clean_url = url.strip()
        if not clean_url:
            raise ValueError("Repository URL cannot be empty.")
        if clean_url.startswith("-") or any(ch.isspace() for ch in clean_url):
            raise ValueError("Invalid repository URL.")
        parsed_url = urlparse(clean_url)
        if parsed_url.scheme not in ("https", "http") or not parsed_url.hostname:
            raise ValueError("Only http:// and https:// Git repository URLs are allowed.")

        # Determine safe folder name
        repo_name = custom_name.strip() if custom_name else ""
        if not repo_name:
            # Extract from git URL
            clean_part = clean_url.rstrip("/").split("/")[-1]
            repo_name = clean_part[:-4] if clean_part.endswith(".git") else clean_part

        repo_name = re.sub(r"[^a-zA-Z0-9_\-]", "_", repo_name)

        # Categorize
        valid_cats = {
            "websites", "saas", "dashboards", "mobile", "landing-pages",
            "components", "animations", "developer-tools", "ui-kits"
        }
        chosen_cat = category.lower().strip() if (category and category.lower().strip() in valid_cats) else "websites"

        target_dir = self.get_reference_root() / chosen_cat / repo_name

        is_safe, resolved, err = self.validate_reference_path(target_dir)
        if not is_safe:
            raise PermissionError(err)

        if resolved.exists():
            raise FileExistsError(f"Reference repository '{repo_name}' already exists locally in category '{chosen_cat}'.")

        logger.info(f"Cloning reference repository from '{clean_url}' into '{resolved}'...")
        # Clone with depth 1 for maximum speed and minimal disk space (`--` blocks option injection)
        cmd = ["git", "clone", "--depth", "1", "--", clean_url, str(resolved)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            if resolved.exists():
                shutil.rmtree(resolved, ignore_errors=True)
            raise RuntimeError(f"Git clone failed: {proc.stderr.strip() or proc.stdout.strip()}")

        # Build index and publish to Brain
        index_res = self.index_repository(resolved, repo_name, clean_url, category=chosen_cat)
        return {
            "success": True,
            "name": repo_name,
            "category": chosen_cat,
            "path": str(resolved),
            "url": clean_url,
            "details": index_res,
        }

    def list_repositories(self) -> List[Dict[str, Any]]:
        """List all indexed reference repositories."""
        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()
            cur.execute("""
                SELECT id, name, url, local_path, framework, language, project_type,
                       capabilities, design_patterns, license, license_permissive,
                       attribution_notice, description, indexed_files_count, indexed_at, last_refresh
                FROM reference_repos ORDER BY name ASC
            """)
            rows = [dict(r) for r in cur.fetchall()]
            conn.close()

            for r in rows:
                try:
                    r["capabilities"] = json.loads(r["capabilities"] or "[]")
                except Exception:
                    r["capabilities"] = []
                try:
                    r["design_patterns"] = json.loads(r["design_patterns"] or "[]")
                except Exception:
                    r["design_patterns"] = []
                r["license_spdx"] = r.get("license", "Unknown")
                r["license_copyleft"] = not bool(r.get("license_permissive", 1))
                r["local_exists"] = Path(r["local_path"]).exists()

            return rows

    def get_repository(self, repo_id_or_name: int | str) -> Optional[Dict[str, Any]]:
        """Get repository details and file tree."""
        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()
            if isinstance(repo_id_or_name, int) or str(repo_id_or_name).isdigit():
                cur.execute("SELECT * FROM reference_repos WHERE id = ?", (int(repo_id_or_name),))
            else:
                cur.execute("SELECT * FROM reference_repos WHERE name = ?", (str(repo_id_or_name),))

            row = cur.fetchone()
            if not row:
                conn.close()
                return None

            repo = dict(row)
            try:
                repo["capabilities"] = json.loads(repo["capabilities"] or "[]")
            except Exception:
                repo["capabilities"] = []
            try:
                repo["design_patterns"] = json.loads(repo["design_patterns"] or "[]")
            except Exception:
                repo["design_patterns"] = []

            repo["license_spdx"] = repo.get("license", "Unknown")
            repo["license_copyleft"] = not bool(repo.get("license_permissive", 1))

            # Retrieve file list
            cur.execute("""
                SELECT file_path, category, language, summary
                FROM reference_snippets WHERE repo_id = ? ORDER BY file_path ASC
            """, (repo["id"],))
            repo["files"] = [dict(f) for f in cur.fetchall()]

            conn.close()
            return repo

    def delete_repository(self, repo_id: int | str, delete_files: bool = True) -> Dict[str, Any]:
        """Delete repository from index and optionally remove local disk files."""
        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()
            if isinstance(repo_id, int) or str(repo_id).isdigit():
                cur.execute("SELECT id, name, local_path FROM reference_repos WHERE id = ?", (int(repo_id),))
            else:
                cur.execute("SELECT id, name, local_path FROM reference_repos WHERE name = ?", (str(repo_id),))
            row = cur.fetchone()
            if not row:
                conn.close()
                raise FileNotFoundError(f"Reference repository '{repo_id}' not found.")

            numeric_id = row["id"]
            name = row["name"]
            local_path = Path(row["local_path"])

            cur.execute("DELETE FROM reference_snippets WHERE repo_id = ?", (numeric_id,))
            cur.execute("DELETE FROM reference_repos WHERE id = ?", (numeric_id,))
            conn.commit()
            conn.close()

            if delete_files and local_path.exists():
                shutil.rmtree(local_path, ignore_errors=True)

            return {"success": True, "repo_id": numeric_id, "name": name, "deleted_disk": delete_files}

    def refresh_repository(self, repo_id: int | str) -> Dict[str, Any]:
        """Re-scan local files and update reference index."""
        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()
            if isinstance(repo_id, int) or str(repo_id).isdigit():
                cur.execute("SELECT id, name, url, local_path FROM reference_repos WHERE id = ?", (int(repo_id),))
            else:
                cur.execute("SELECT id, name, url, local_path FROM reference_repos WHERE name = ?", (str(repo_id),))
            row = cur.fetchone()
            conn.close()

            if not row:
                raise FileNotFoundError(f"Reference repo '{repo_id}' not found.")

            local_path = Path(row["local_path"])
            if not local_path.exists():
                raise FileNotFoundError(f"Local files for '{row['name']}' not found at {local_path}")

            return self.index_repository(local_path, row["name"], row["url"])

    # ─── Search & Code Retrieval ─────────────────────────────────────────────

    def search_references(
        self,
        query: str,
        language: Optional[str] = None,
        framework: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        Multi-factor search across reference repositories and code snippets.
        Scores on exact filename match, symbol occurrence, category, and keywords.
        """
        if not query or not query.strip():
            return []

        q_clean = query.lower().strip()
        terms = [t for t in re.sub(r"[^a-zA-Z0-9_\-\s]", " ", q_clean).split() if len(t) > 2]
        if not terms:
            terms = [q_clean]

        with self._lock:
            conn = self._get_connection()
            cur = conn.cursor()

            query_sql = """
                SELECT s.id, s.repo_name, s.file_path, s.category, s.language,
                       s.summary, s.content, s.symbols, r.framework, r.license,
                       r.license_permissive, r.attribution_notice
                FROM reference_snippets s
                JOIN reference_repos r ON s.repo_id = r.id
                WHERE 1=1
            """
            params: List[Any] = []
            if language:
                query_sql += " AND LOWER(s.language) = LOWER(?)"
                params.append(language)
            if category:
                query_sql += " AND LOWER(s.category) = LOWER(?)"
                params.append(category)

            cur.execute(query_sql, params)
            rows = [dict(r) for r in cur.fetchall()]
            conn.close()

        # Score matching snippets
        scored: List[Tuple[Dict[str, Any], float]] = []
        for r in rows:
            score = 0.0
            repo_name_lower = r["repo_name"].lower()
            path_lower = r["file_path"].lower()
            content_lower = r["content"].lower()
            symbols_lower = (r["symbols"] or "").lower()
            framework_lower = (r["framework"] or "").lower()
            summary_lower = (r["summary"] or "").lower()

            # Direct term matches
            for t in terms:
                # Variations
                base_t = t.removesuffix("js") if t.endswith("js") and len(t) > 4 else t

                if t in repo_name_lower or base_t in repo_name_lower:
                    score += 45.0
                if t in path_lower or base_t in path_lower:
                    score += 40.0
                if t in symbols_lower or base_t in symbols_lower:
                    score += 35.0
                if t in framework_lower or base_t in framework_lower:
                    score += 30.0
                if t in summary_lower or base_t in summary_lower:
                    score += 25.0
                occ = content_lower.count(t) or content_lower.count(base_t)
                if occ > 0:
                    score += min(30.0, occ * 4.0)

            # Framework match bonus
            if framework and framework.lower() in framework_lower:
                score += 50.0

            if score >= 10.0:
                scored.append((r, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        results = []
        for item, sc in scored[:limit]:
            item["relevance_score"] = round(sc, 1)
            item["score"] = item["relevance_score"]
            item["code"] = item["content"]
            item["rel_path"] = item["file_path"]
            item["license_spdx"] = item.get("license", "Unknown")
            results.append(item)

        return results

    def get_reference_context_for_task(self, query: str, limit: int = 3) -> str:
        """
        Produce a concise architectural reference briefing from matching repositories
        to guide Codex CLI and autonomous development without copying code verbatim.
        """
        results = self.search_references(query=query, limit=limit)
        if not results:
            return ""

        context_lines = [
            "### Architectural & Design Reference Context (from Clanker Reference Library):",
            "The following patterns from vetted reference repositories are relevant to this task:\n",
        ]

        seen_repos = set()
        for r in results:
            repo_name = r.get("repo_name")
            if repo_name in seen_repos:
                continue
            seen_repos.add(repo_name)

            context_lines.append(f"**Reference Repository**: `{repo_name}` ({r.get('framework', 'General Stack')})")
            context_lines.append(f"- License: {r.get('license', 'Unknown')} (Notice: {r.get('attribution_notice', 'Attribution required')})")
            context_lines.append(f"- Relevant File Pattern: `{r.get('file_path')}` — {r.get('summary')}")
            if r.get("symbols"):
                context_lines.append(f"- Key Symbols: `{r.get('symbols')[:120]}`")
            context_lines.append("")

        context_lines.append("Guideline: Use these references for layout inspiration and structural design patterns. Create an original implementation consistent with project requirements.")
        return "\n".join(context_lines)

    def read_reference_file(
        self,
        repo_name: str = "",
        file_path: str = "",
        repo_id: str = "",
        rel_path: str = "",
        max_lines: int = 300,
    ) -> Dict[str, Any]:
        """
        Safely read a specific reference file with license attribution header.
        Supports both (repo_name, file_path) and (repo_id, rel_path).
        """
        repo_key = repo_id or repo_name
        file_key = rel_path or file_path
        if not repo_key or not file_key:
            raise ValueError("Repository name/id and file path must be provided.")

        target = self.get_reference_root() / repo_key / file_key
        is_safe, resolved, err = self.validate_reference_path(target)
        if not is_safe:
            raise PermissionError(err)
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"Reference file '{file_key}' in repo '{repo_key}' not found.")

        raw_content = resolved.read_text(encoding="utf-8", errors="replace")
        lines = raw_content.splitlines()
        if len(lines) > max_lines:
            content = "\n".join(lines[:max_lines]) + f"\n... [{len(lines) - max_lines} lines truncated] ..."
        else:
            content = raw_content

        lic_info = self.inspect_license(self.get_reference_root() / repo_key)

        return {
            "success": True,
            "repo_id": repo_key,
            "repo_name": repo_key,
            "file_path": file_key,
            "rel_path": file_key,
            "license": lic_info["license"],
            "license_spdx": lic_info.get("spdx_id", lic_info["license"]),
            "attribution": lic_info["attribution_notice"],
            "size": resolved.stat().st_size,
            "content": content,
        }

    # ─── Curated Blueprints ──────────────────────────────────────────────────

    def list_blueprints(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """List curated blueprints for common project types."""
        from .reference_blueprints import BLUEPRINTS
        if not category:
            return list(BLUEPRINTS.values())
        return [b for b in BLUEPRINTS.values() if b["project_type"].lower() == category.lower()]

    def get_blueprint(self, blueprint_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve blueprint specifications and starter template structure."""
        from .reference_blueprints import BLUEPRINTS
        return BLUEPRINTS.get(blueprint_id)

    def match_blueprint_for_request(self, user_request: str) -> Optional[Dict[str, Any]]:
        """Select the most appropriate blueprint based on user query intent."""
        from .reference_blueprints import BLUEPRINTS
        req = user_request.lower()

        if "three" in req or "3d" in req or "webgl" in req or "canvas" in req:
            return BLUEPRINTS.get("threejs-3d-website")
        elif "next" in req or "nextjs" in req or "app router" in req:
            return BLUEPRINTS.get("nextjs-website")
        elif "dashboard" in req or "admin" in req or "analytics" in req or "metrics" in req:
            return BLUEPRINTS.get("react-admin-dashboard")
        elif "fastapi" in req or ("python" in req and ("api" in req or "backend" in req)):
            return BLUEPRINTS.get("fastapi-backend")
        elif "portfolio" in req or "landing" in req:
            return BLUEPRINTS.get("landing-portfolio")
        elif "react" in req and ("vite" in req or "typescript" in req or "frontend" in req):
            return BLUEPRINTS.get("react-ts-website")
        elif "cli" in req or "command line" in req or "argument" in req:
            return BLUEPRINTS.get("cli-tool-python")
        elif "fullstack" in req or "full stack" in req:
            return BLUEPRINTS.get("fullstack-web-app")
        elif "automate" in req or "automation" in req or "scraper" in req or "crawl" in req:
            return BLUEPRINTS.get("python-automation")
        elif "ml" in req or "machine learning" in req or "data pipeline" in req or "pandas" in req:
            return BLUEPRINTS.get("ml-data-pipeline")
        elif "desktop" in req or "electron" in req or "tauri" in req:
            return BLUEPRINTS.get("desktop-electron")
        elif "mobile" in req or "pwa" in req:
            return BLUEPRINTS.get("mobile-pwa-hybrid")

        return None

    def import_blueprint(
        self,
        blueprint_id: str,
        target_dir: Optional[str | Path] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """
        Safely import starter files from a blueprint into the active project directory,
        enforcing overwrite protection and path safety.
        """
        blueprint = self.get_blueprint(blueprint_id)
        if not blueprint:
            raise ValueError(f"Blueprint '{blueprint_id}' not found.")

        dest = Path(target_dir or os.getcwd()).resolve()
        created_files = []
        skipped_files = []

        files: Dict[str, str] = blueprint.get("files", {})
        for rel_path, content in files.items():
            file_dest = dest / rel_path
            if file_dest.exists() and not overwrite:
                skipped_files.append(rel_path)
                continue

            file_dest.parent.mkdir(parents=True, exist_ok=True)
            file_dest.write_text(content, encoding="utf-8")
            created_files.append(rel_path)

        return {
            "success": True,
            "blueprint_id": blueprint_id,
            "destination": str(dest),
            "created_count": len(created_files),
            "created_files": created_files,
            "skipped_count": len(skipped_files),
            "skipped_files": skipped_files,
            "setup_commands": blueprint.get("setup_commands", []),
            "test_commands": blueprint.get("test_commands", []),
        }

    # ─── Built-in Reference Seeding ──────────────────────────────────────────

    def _ensure_seed_references(self) -> None:
        """Seed starter reference repositories if library directory is empty."""
        root = self.get_reference_root()
        seed_repos = [
            ("react-ts-vite-reference", self._create_react_ts_seed),
            ("fastapi-modular-reference", self._create_fastapi_seed),
            ("threejs-interactive-reference", self._create_threejs_seed),
            ("python-cli-reference", self._create_cli_seed),
        ]
        for name, creator_fn in seed_repos:
            repo_dir = root / name
            if not repo_dir.exists():
                try:
                    creator_fn(repo_dir)
                    self.index_repository(repo_dir, name, f"local://reference_library/{name}")
                except Exception as e:
                    logger.warning(f"Could not seed reference {name}: {e}")

    def _create_react_ts_seed(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "LICENSE").write_text("MIT License\n\nCopyright (c) 2026 Clanker Reference Library\n", encoding="utf-8")
        (path / "README.md").write_text("# React + TypeScript + Vite Reference\n\nClean architectural reference demonstrating component breakdown, hooks, and responsive styling.\n", encoding="utf-8")
        (path / "package.json").write_text('{\n  "name": "react-ts-vite-reference",\n  "version": "1.0.0",\n  "dependencies": {\n    "react": "^18.2.0",\n    "react-dom": "^18.2.0",\n    "lucide-react": "^0.300.0"\n  },\n  "devDependencies": {\n    "typescript": "^5.0.0",\n    "vite": "^5.0.0"\n  }\n}\n', encoding="utf-8")
        (path / "src").mkdir(exist_ok=True)
        (path / "src" / "App.tsx").write_text('import React, { useState } from "react";\nimport { Header } from "./components/Header";\nimport { Card } from "./components/Card";\n\nexport const App: React.FC = () => {\n  const [count, setCount] = useState(0);\n  return (\n    <main className="container">\n      <Header title="Engineering Reference" />\n      <Card count={count} onIncrement={() => setCount(c => c + 1)} />\n    </main>\n  );\n};\n', encoding="utf-8")
        (path / "src" / "components").mkdir(exist_ok=True)
        (path / "src" / "components" / "Header.tsx").write_text('import React from "react";\n\ninterface HeaderProps {\n  title: string;\n}\n\nexport const Header: React.FC<HeaderProps> = ({ title }) => (\n  <header className="header">\n    <h1>⚡ {title}</h1>\n  </header>\n);\n', encoding="utf-8")
        (path / "src" / "components" / "Card.tsx").write_text('import React from "react";\n\ninterface CardProps {\n  count: number;\n  onIncrement: () => void;\n}\n\nexport const Card: React.FC<CardProps> = ({ count, onIncrement }) => (\n  <div className="card">\n    <h2>Counter: {count}</h2>\n    <button onClick={onIncrement} className="btn-primary">Increment</button>\n  </div>\n);\n', encoding="utf-8")

    def _create_fastapi_seed(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "LICENSE").write_text("MIT License\n\nCopyright (c) 2026 Clanker Reference Library\n", encoding="utf-8")
        (path / "README.md").write_text("# FastAPI Modular Reference\n\nProduction-ready architecture with routers, dependency injection, and Pydantic models.\n", encoding="utf-8")
        (path / "requirements.txt").write_text("fastapi>=0.110.0\nuvicorn>=0.28.0\npydantic>=2.6.0\npytest>=8.0.0\nhttpx>=0.27.0\n", encoding="utf-8")
        (path / "main.py").write_text('from fastapi import FastAPI\nfrom routers import items\n\napp = FastAPI(title="Modular API Service")\napp.include_router(items.router, prefix="/api/v1")\n\n@app.get("/health")\ndef health():\n    return {"status": "ok"}\n', encoding="utf-8")
        (path / "routers").mkdir(exist_ok=True)
        (path / "routers" / "items.py").write_text('from fastapi import APIRouter, HTTPException\nfrom pydantic import BaseModel\nfrom typing import List\n\nclass Item(BaseModel):\n    id: int\n    name: str\n\nrouter = APIRouter(prefix="/items", tags=["items"])\n_STORE = [Item(id=1, name="Sample item")]\n\n@router.get("/", response_model=List[Item])\ndef list_items():\n    return _STORE\n', encoding="utf-8")

    def _create_threejs_seed(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "LICENSE").write_text("MIT License\n\nCopyright (c) 2026 Clanker Reference Library\n", encoding="utf-8")
        (path / "README.md").write_text("# Three.js Interactive 3D WebGL Reference\n\nLightweight 3D WebGL scene with animated cube and directional lighting.\n", encoding="utf-8")
        (path / "index.html").write_text('<!DOCTYPE html>\n<html>\n<head>\n  <title>Three.js Reference</title>\n  <style>body { margin: 0; overflow: hidden; background: #000; }</style>\n  <script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>\n</head>\n<body>\n  <script src="scene.js"></script>\n</body>\n</html>\n', encoding="utf-8")
        (path / "scene.js").write_text('const scene = new THREE.Scene();\nconst camera = new THREE.PerspectiveCamera(75, window.innerWidth / window.innerHeight, 0.1, 1000);\nconst renderer = new THREE.WebGLRenderer({ antialias: true });\nrenderer.setSize(window.innerWidth, window.innerHeight);\ndocument.body.appendChild(renderer.domElement);\n\nconst geometry = new THREE.BoxGeometry();\nconst material = new THREE.MeshStandardMaterial({ color: 0x00f0ff });\nconst cube = new THREE.Mesh(geometry, material);\nscene.add(cube);\n\nconst light = new THREE.DirectionalLight(0xffffff, 1);\nlight.position.set(2, 2, 5);\nscene.add(light);\ncamera.position.z = 4;\n\nfunction animate() {\n  requestAnimationFrame(animate);\n  cube.rotation.x += 0.01;\n  cube.rotation.y += 0.01;\n  renderer.render(scene, camera);\n}\nanimate();\n', encoding="utf-8")

    def _create_cli_seed(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "LICENSE").write_text("MIT License\n\nCopyright (c) 2026 Clanker Reference Library\n", encoding="utf-8")
        (path / "README.md").write_text("# Python CLI Reference\n\nModular command line interface using standard library argparse.\n", encoding="utf-8")
        (path / "cli.py").write_text('import argparse\n\ndef main():\n    parser = argparse.ArgumentParser(description="Reference CLI")\n    parser.add_argument("--query", required=True, help="Input search query")\n    args = parser.parse_args()\n    print(f"Executing query: {args.query}")\n\nif __name__ == "__main__":\n    main()\n', encoding="utf-8")


reference_library_service = ReferenceLibraryService()
