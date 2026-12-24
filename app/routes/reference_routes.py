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
            "repositories": [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "framework": r.get("framework"),
                    "language": r.get("language"),
                    "license": r.get("license_spdx"),
                    "indexed_files": r.get("indexed_files_count", 0),
                }
                for r in repos
            ],
        }
    except Exception as e:
        logger.error(f"Failed to fetch reference status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/repos")
def list_repositories() -> List[Dict[str, Any]]:
    """List all indexed engineering reference repositories."""
    try:
        return reference_library_service.list_repositories()
    except Exception as e:
        logger.error(f"Failed to list reference repos: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/repos/add")
def add_repository(req: AddRepoRequest) -> Dict[str, Any]:
    r"""Clone and index a public GitHub repository into the isolated reference library on E:\AI\references."""
    try:
        return reference_library_service.add_repository_by_url(
            url=req.git_url,
            custom_name=req.custom_name,
            category=req.category,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to clone repository {req.git_url}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Cloning failed: {e}")


@router.get("/search")
def search_references(
    q: str = Query(..., description="Keywords, UI patterns, or component names"),
    category: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
    framework: Optional[str] = Query(None),
    limit: int = Query(5, ge=1, le=20),
) -> List[Dict[str, Any]]:
    """Search code patterns, components, and architectural conventions in the reference library."""
    try:
        return reference_library_service.search_references(
            query=q,
            category=category,
            language=language,
            framework=framework,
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


@router.post("/repos/{repo_id}/refresh")
def refresh_repository(repo_id: str) -> Dict[str, Any]:
    """Re-index a reference repository to pick up newly added files or changes."""
    repo = reference_library_service.refresh_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail=f"Reference repository '{repo_id}' not found.")
    return repo


@router.delete("/repos/{repo_id}")
def delete_repository(
    repo_id: str,
    delete_files: bool = Query(True, description="Delete cloned files from disk"),
) -> Dict[str, Any]:
    """Remove a repository from the reference index and optionally delete disk files."""
    success = reference_library_service.delete_repository(repo_id, delete_files=delete_files)
    if not success:
        raise HTTPException(status_code=404, detail=f"Reference repository '{repo_id}' not found.")
    return {"success": True, "repo_id": repo_id, "deleted_files": delete_files}


@router.get("/search")
def search_references(
    q: str = Query(..., description="Keywords, code symbols, or architectural pattern"),
    framework: Optional[str] = Query(None, description="Filter by framework"),
    language: Optional[str] = Query(None, description="Filter by programming language"),
    category: Optional[str] = Query(None, description="Filter by snippet category"),
    limit: int = Query(6, ge=1, le=20, description="Max results"),
) -> List[Dict[str, Any]]:
    """Search code snippets and architectural patterns across reference repositories."""
    try:
        return reference_library_service.search_references(
            query=q,
            framework=framework,
            language=language,
            category=category,
            limit=limit,
        )
    except Exception as e:
        logger.error(f"Search failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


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

