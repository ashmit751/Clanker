"""
Engineering Reference Library API Routes.
Exposes endpoints to manage external reference repositories, search patterns,
inspect licenses, browse architectural blueprints, and safely import starter templates.
"""
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from app.services.reference_library_service import reference_library_service
from app.services.workspace_service import workspace_service
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/references", tags=["references"])


class AddRepoRequest(BaseModel):
    git_url: str
    custom_name: Optional[str] = None
    category: Optional[str] = None
    branch: Optional[str] = None
    description: Optional[str] = None
    confirm_overwrite: bool = False
    async_index: bool = False


class RenameRepoRequest(BaseModel):
    display_name: str
    purpose: Optional[str] = None


class ImportBlueprintRequest(BaseModel):
    blueprint_id: str
    target_dir: Optional[str] = None
    overwrite: bool = False


@router.get("/status")
def get_library_status() -> Dict[str, Any]:
    """Get overall status of the engineering reference library."""
    try:
        repos = reference_library_service.list_repositories()
        blueprints = reference_library_service.list_blueprints()
        return {
            "root_directory": str(reference_library_service.get_reference_root()),
            "repository_count": len(repos),
            "blueprint_count": len(blueprints),
            "github_token_configured": reference_library_service.is_github_token_configured(),
            "repositories": [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "display_name": r.get("display_name") or r["name"],
                    "framework": r.get("framework"),
                    "language": r.get("language"),
                    "license": r.get("license_spdx"),
                    "indexed_files": r.get("indexed_files_count", 0),
                    "index_status": r.get("index_status", "ready"),
                    "index_progress": r.get("index_progress", 100),
                }
                for r in repos
            ],
        }
    except Exception as e:
        logger.error(f"Failed to fetch reference status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/repos")
def list_repositories(
    search: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
) -> List[Dict[str, Any]]:
    """List all indexed engineering reference / captured GitHub repositories."""
    try:
        return reference_library_service.list_repositories(search=search, language=language, category=category)
    except Exception as e:
        logger.error(f"Failed to list reference repos: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/repos/add")
def add_repository(req: AddRepoRequest) -> Dict[str, Any]:
    r"""Capture and index a GitHub repository into E:\AI\references (supports branch/tag, overwrite guard, async indexing)."""
    try:
        return reference_library_service.add_repository_by_url(
            url=req.git_url,
            custom_name=req.custom_name,
            category=req.category,
            branch=req.branch,
            description=req.description,
            confirm_overwrite=req.confirm_overwrite,
            async_index=req.async_index,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to capture repository {req.git_url}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Capture failed: {e}")


@router.get("/search")
def search_references(
    q: str = Query(..., description="Keywords, UI patterns, symbols, or semantic query"),
    repo: Optional[str] = Query(None, description="Optional repo ID or name filter"),
    category: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
    framework: Optional[str] = Query(None),
    search_mode: str = Query("hybrid", description="hybrid | semantic | symbol | exact"),
    limit: int = Query(6, ge=1, le=20),
) -> List[Dict[str, Any]]:
    """Hybrid search across captured repositories (FTS5 BM25 + symbol/path + offline semantic vector)."""
    try:
        return reference_library_service.search_references(
            query=q,
            repo=repo,
            category=category,
            language=language,
            framework=framework,
            search_mode=search_mode,
            limit=limit,
        )
    except Exception as e:
        logger.error(f"Failed to search references: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/context")
def get_reference_context(query: str = Query(...)) -> Dict[str, Any]:
    """Generate architectural and design reference context for coding tasks."""
    try:
        context = reference_library_service.get_reference_context_for_task(query)
        return {"query": query, "context": context}
    except Exception as e:
        logger.error(f"Failed to generate reference context: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/repos/{repo_id}")
def get_repository(repo_id: str) -> Dict[str, Any]:
    """Get detailed metadata, architecture summary, and file tree of a reference repository."""
    repo = reference_library_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail=f"Reference repository '{repo_id}' not found.")
    return repo


@router.patch("/repos/{repo_id}")
def rename_repository(repo_id: str, req: RenameRepoRequest) -> Dict[str, Any]:
    """Rename a captured repository's local display name and optional purpose."""
    try:
        return reference_library_service.rename_repository(
            repo_id=repo_id,
            display_name=req.display_name,
            purpose=req.purpose,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/repos/{repo_id}/refresh")
def refresh_repository(
    repo_id: str,
    force_reindex: bool = Query(False, description="Force re-indexing even if commit hash is unchanged"),
) -> Dict[str, Any]:
    """Fetch updates from GitHub if commit changed, and incrementally re-index."""
    try:
        return reference_library_service.refresh_repository(repo_id, force_reindex=force_reindex)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to refresh repo {repo_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/repos/{repo_id}/reindex")
def reindex_repository(repo_id: str) -> Dict[str, Any]:
    """Force full local re-indexing and intelligence regeneration without re-downloading."""
    try:
        return reference_library_service.refresh_repository(repo_id, force_reindex=True)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to re-index repo {repo_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/repos/{repo_id}")
def delete_repository(
    repo_id: str,
    delete_files: bool = Query(True, description="Delete cloned files from disk"),
    confirm: bool = Query(True, description="Explicit confirmation for destructive removal"),
) -> Dict[str, Any]:
    """Remove a repository from the reference index and optionally delete disk files."""
    try:
        return reference_library_service.delete_repository(repo_id, delete_files=delete_files, confirm=confirm)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/file")
def read_reference_file(
    repo_id: str = Query(..., description="Repository ID"),
    rel_path: str = Query(..., description="Relative file path"),
    max_lines: int = Query(250, ge=1, le=1000, description="Max lines to read"),
) -> Dict[str, Any]:
    """Safely read a file from a reference repository with license & attribution headers."""
    try:
        return reference_library_service.read_reference_file(
            repo_id=repo_id,
            rel_path=rel_path,
            max_lines=max_lines,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to read reference file {repo_id}/{rel_path}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/blueprints")
def list_blueprints(
    category: Optional[str] = Query(None, description="Filter by project type"),
) -> List[Dict[str, Any]]:
    """List curated engineering blueprints."""
    try:
        return reference_library_service.list_blueprints(category=category)
    except Exception as e:
        logger.error(f"Failed to list blueprints: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/blueprints/{blueprint_id}")
def get_blueprint(blueprint_id: str) -> Dict[str, Any]:
    """Retrieve full blueprint specification and file manifests."""
    bp = reference_library_service.get_blueprint(blueprint_id)
    if not bp:
        raise HTTPException(status_code=404, detail=f"Blueprint '{blueprint_id}' not found.")
    return bp


@router.post("/blueprints/import")
def import_blueprint(req: ImportBlueprintRequest) -> Dict[str, Any]:
    """
    Safely import blueprint starter files into the active workspace or target directory.
    Enforces path safety and non-destructive overwrite guards.
    """
    try:
        # If target_dir is not explicitly given, use the active workspace
        target = req.target_dir
        if not target:
            target = workspace_service.get_active_workspace()

        return reference_library_service.import_blueprint(
            blueprint_id=req.blueprint_id,
            target_dir=target,
            overwrite=req.overwrite,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Blueprint import failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

