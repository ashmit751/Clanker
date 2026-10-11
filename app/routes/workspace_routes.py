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

