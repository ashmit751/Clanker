"""
Workspace and IDE API Routes.
Exposes secure project exploration, file read/write, and git status endpoints.
"""
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.services.workspace_service import workspace_service
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


class SaveFileRequest(BaseModel):
    file_path: str
    content: str


class CreateNodeRequest(BaseModel):
    target_path: str
    is_dir: bool = False


class DeleteNodeRequest(BaseModel):
    target_path: str


class RenameNodeRequest(BaseModel):
    target_path: str
    new_name: str


@router.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db)):
    """List available project workspaces."""
    return workspace_service.list_workspaces(db)


@router.get("/tree")
def get_file_tree(folder_path: str = Query(...), db: Session = Depends(get_db)):
    """Get file explorer tree for a workspace path."""
    try:
        return workspace_service.get_file_tree(folder_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/file")
def read_file(file_path: str = Query(...), db: Session = Depends(get_db)):
    """Read a project text file."""
    try:
        return workspace_service.read_file(file_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/file")
def save_file(req: SaveFileRequest, db: Session = Depends(get_db)):
    """Save content to an approved project file."""
    try:
        return workspace_service.write_file(req.file_path, req.content, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/node/create")
def create_node(req: CreateNodeRequest, db: Session = Depends(get_db)):
    """Create a new file or directory inside the workspace."""
    try:
        return workspace_service.create_node(req.target_path, req.is_dir, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/node")
def delete_node(req: DeleteNodeRequest, db: Session = Depends(get_db)):
    """Delete a file or directory with validation."""
    try:
        return workspace_service.delete_node(req.target_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/node/rename")
def rename_node(req: RenameNodeRequest, db: Session = Depends(get_db)):
    """Safely rename a file or folder inside the workspace."""
    try:
        return workspace_service.rename_node(req.target_path, req.new_name, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/git/status")
def get_git_status(folder_path: str = Query(...), db: Session = Depends(get_db)):
    """Inspect Git branch and uncommitted changes for a workspace."""
    try:
        return workspace_service.get_git_status(folder_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class GitCommitRequest(BaseModel):
    folder_path: str
    message: str
    files: Optional[list[str]] = None


@router.post("/git/commit")
def git_commit(req: GitCommitRequest, db: Session = Depends(get_db)):
    """Stage files and commit in the workspace Git repo."""
    try:
        return workspace_service.git_commit(req.folder_path, req.message, req.files, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class GitPushRequest(BaseModel):
    folder_path: str
    remote: str = "origin"
    branch: Optional[str] = None


@router.post("/git/push")
def git_push(req: GitPushRequest, db: Session = Depends(get_db)):
    """Push commits to remote Git repository."""
    try:
        return workspace_service.git_push(req.folder_path, req.remote, req.branch, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class GitPullRequest(BaseModel):
    folder_path: str
    remote: str = "origin"
    branch: Optional[str] = None


@router.post("/git/pull")
def git_pull(req: GitPullRequest, db: Session = Depends(get_db)):
    """Pull latest commits from remote Git repository."""
    try:
        return workspace_service.git_pull(req.folder_path, req.remote, req.branch, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/git/diff")
def git_diff(
    folder_path: str = Query(...),
    file_path: Optional[str] = Query(None),
    staged: bool = Query(False),
    db: Session = Depends(get_db),
):
    """View git diff for working tree or specific file."""
    try:
        return workspace_service.git_diff(folder_path, file_path, staged, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class RunCommandRequest(BaseModel):
    folder_path: str
    command: str
    timeout: int = 60


@router.post("/terminal/run")
def run_command(req: RunCommandRequest, db: Session = Depends(get_db)):
    """Execute shell command in project workspace."""
    try:
        return workspace_service.run_command(req.folder_path, req.command, req.timeout, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class GitFileTargetRequest(BaseModel):
    folder_path: str
    file_path: str


@router.post("/git/stage")
def git_stage(req: GitFileTargetRequest, db: Session = Depends(get_db)):
    """Stage a specific file in the repository."""
    try:
        return workspace_service.git_stage(req.folder_path, req.file_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/git/unstage")
def git_unstage(req: GitFileTargetRequest, db: Session = Depends(get_db)):
    """Unstage a specific file in the repository."""
    try:
        return workspace_service.git_unstage(req.folder_path, req.file_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/git/log")
def git_log(
    folder_path: str = Query(...),
    max_count: int = Query(15),
    db: Session = Depends(get_db),
):
    """Retrieve recent commits for workspace repository."""
    try:
        return workspace_service.git_log(folder_path, max_count, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/project-info")
def get_project_info(folder_path: str = Query(...), db: Session = Depends(get_db)):
    """Detect project architecture, package manager, test commands, and instructions."""
    try:
        tech_info = workspace_service.detect_project_type(folder_path, db)
        instructions = workspace_service.get_project_instructions(folder_path, db)
        return {
            "tech": tech_info,
            "instructions": instructions,
        }
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class CreateCheckpointRequest(BaseModel):
    folder_path: str
    description: str = "Pre-task backup"


@router.post("/checkpoint")
def create_checkpoint(req: CreateCheckpointRequest, db: Session = Depends(get_db)):
    """Create a task-level rollback checkpoint."""
    try:
        return workspace_service.create_checkpoint(req.folder_path, req.description, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/checkpoints")
def list_checkpoints(folder_path: str = Query(...), db: Session = Depends(get_db)):
    """List stored checkpoints for a workspace."""
    try:
        return workspace_service.list_checkpoints(folder_path, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class RestoreCheckpointRequest(BaseModel):
    folder_path: str
    checkpoint_id: str


@router.post("/checkpoint/restore")
def restore_checkpoint(req: RestoreCheckpointRequest, db: Session = Depends(get_db)):
    """Restore workspace state from an earlier checkpoint."""
    try:
        return workspace_service.restore_checkpoint(req.folder_path, req.checkpoint_id, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/diagnostics")
def get_diagnostics(db: Session = Depends(get_db)):
    """Run health check across Ollama, Git, DB, and workspace."""
    try:
        return workspace_service.get_diagnostics(db)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/search")
def search_workspace(
    folder_path: str = Query(...),
    query: str = Query(...),
    extension: Optional[str] = Query(None),
    max_results: int = Query(40),
    db: Session = Depends(get_db),
):
    """Search code across files in workspace."""
    try:
        results = workspace_service.search_workspace(
            folder_path=folder_path,
            query=query,
            extension=extension.strip() if extension else None,
            max_results=max_results,
            db=db,
        )
        return {"query": query, "results": results, "count": len(results)}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



