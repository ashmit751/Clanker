"""
Workspace and IDE API Routes.
Exposes secure project exploration, file read/write, and git status endpoints.
"""
import asyncio
import socket
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.services.workspace_service import workspace_service
from app.services.terminal_service import terminal_service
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


class MoveNodeRequest(BaseModel):
    source_path: str
    target_path: str
    overwrite: bool = False


class CopyNodeRequest(BaseModel):
    source_path: str
    target_path: str
    overwrite: bool = False


class FormatCodeRequest(BaseModel):
    file_path: str
    content: Optional[str] = None


@router.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db)):
    """List available project workspaces."""
    return workspace_service.list_workspaces(db)


class SetActiveWorkspaceRequest(BaseModel):
    folder_path: str
    navigate_terminals: bool = True


@router.post("/active")
@router.post("/set-active")
def set_active_workspace(req: SetActiveWorkspaceRequest, db: Session = Depends(get_db)):
    """Explicitly set the active workspace repository, synchronize terminals, and update Brain context."""
    p = Path(req.folder_path).resolve()
    if not p.exists() or not p.is_dir():
        raise HTTPException(status_code=400, detail=f"Directory '{req.folder_path}' does not exist.")
    from app.services.project_manager_service import project_manager_service
    from app.services.brain_lifecycle_service import brain_lifecycle_service
    proj, canonical = project_manager_service.set_active_workspace(str(p), db=db)
    brain_summary = brain_lifecycle_service.on_project_opened(str(canonical), db=db)
    nav_count = 0
    if req.navigate_terminals:
        nav_count = terminal_service.navigate_all_sessions(str(canonical))
    return {
        "success": True,
        "active_workspace": str(canonical),
        "project_name": proj.name if proj else canonical.name,
        "project_id": proj.id if proj else None,
        "terminals_navigated": nav_count,
        "brain_summary": brain_summary,
    }


@router.get("/tree")
def get_file_tree(
    folder_path: str = Query(...),
    depth: int = Query(3, ge=1, le=8),
    db: Session = Depends(get_db),
):
    """Get file explorer tree for a workspace path."""
    try:
        return workspace_service.get_file_tree(folder_path, db, max_depth=depth)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tree/children")
def get_directory_children(
    dir_path: str = Query(...),
    depth: int = Query(2, ge=1, le=5),
    db: Session = Depends(get_db),
):
    """Lazy-load children of an unexpanded directory in the workspace explorer."""
    try:
        return workspace_service.get_directory_children(dir_path, db, depth=depth)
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


@router.post("/node/move")
def move_node(req: MoveNodeRequest, db: Session = Depends(get_db)):
    """Safely move a file or folder within the workspace."""
    try:
        return workspace_service.move_node(req.source_path, req.target_path, req.overwrite, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/node/copy")
def copy_node(req: CopyNodeRequest, db: Session = Depends(get_db)):
    """Safely copy or duplicate a file or folder within the workspace."""
    try:
        return workspace_service.copy_node(req.source_path, req.target_path, req.overwrite, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/files/search-names")
def search_files_by_name(
    folder_path: str = Query(...),
    query: str = Query(...),
    max_results: int = Query(50),
    db: Session = Depends(get_db),
):
    """Search for files in workspace matching a name or path fragment."""
    try:
        results = workspace_service.search_files_by_name(folder_path, query, max_results, db)
        return {"query": query, "results": results, "count": len(results)}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/file/format")
def format_file_code(req: FormatCodeRequest, db: Session = Depends(get_db)):
    """Format source code using language formatter or fallback indentation."""
    try:
        return workspace_service.format_code(req.file_path, req.content, db)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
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


class CreateGitHubRepoRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    is_private: Optional[bool] = False
    token: Optional[str] = None


@router.post("/github/create-repo")
def create_github_repo(req: CreateGitHubRepoRequest, db: Session = Depends(get_db)):
    """Create a new repository on GitHub and initialize it as a local workspace repository."""
    try:
        return workspace_service.create_github_repository(
            name=req.name,
            description=req.description or "",
            is_private=bool(req.is_private),
            token=req.token,
            db=db,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create GitHub repository: {e}")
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
        return workspace_service.run_command(
            folder_path=req.folder_path,
            command=req.command,
            timeout=req.timeout,
            db=db,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/processes")
def list_processes():
    """List running background dev servers and hosted processes."""
    return workspace_service.list_background_processes()


class StopProcessRequest(BaseModel):
    pid: int


@router.post("/processes/stop")
def stop_process(req: StopProcessRequest):
    """Safely terminate a managed development server and its child process tree."""
    res = workspace_service.stop_background_process(req.pid)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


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


@router.post("/git/revert")
def git_revert(req: GitFileTargetRequest, db: Session = Depends(get_db)):
    """Revert uncommitted modifications in a specific file."""
    try:
        return workspace_service.git_revert_file(req.folder_path, req.file_path, db)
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


@router.get("/trust")
def get_project_trust(folder_path: str = Query("")):
    """Get trust status and permission mode for a workspace."""
    return workspace_service.get_project_trust(folder_path)


class SetTrustRequest(BaseModel):
    folder_path: str
    is_trusted: bool
    permission_mode: str = "TRUSTED"


@router.post("/trust")
def set_project_trust(req: SetTrustRequest):
    """Set trust status and permission mode for a workspace."""
    return workspace_service.set_project_trust(
        folder_path=req.folder_path,
        is_trusted=req.is_trusted,
        permission_mode=req.permission_mode,
    )


# ─── Native Interactive Terminal (ConPTY / WebSocket) ─────────────────────────

@router.get("/terminal/shells")
def get_terminal_shells():
    """List available shell profiles on the host workstation."""
    return terminal_service.get_available_shells()


@router.get("/terminal/sessions")
def list_terminal_sessions():
    """List all active interactive terminal sessions."""
    return terminal_service.list_sessions()


class CreateTerminalSessionRequest(BaseModel):
    folder_path: str = ""
    shell: str = "powershell"
    cols: int = 100
    rows: int = 28
    title: Optional[str] = None


@router.post("/terminal/session/create")
def create_terminal_session(req: CreateTerminalSessionRequest):
    """Spawn a genuine interactive Windows ConPTY terminal session."""
    try:
        return terminal_service.create_session(
            folder_path=req.folder_path,
            shell_type=req.shell,
            cols=req.cols,
            rows=req.rows,
            title=req.title,
        )
    except Exception as e:
        logger.error(f"Failed to spawn terminal session: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/terminal/session/{session_id}")
def close_terminal_session(session_id: str):
    """Terminate and close an interactive terminal session."""
    success = terminal_service.close_session(session_id)
    return {"success": success, "session_id": session_id}


class NavigateTerminalSessionRequest(BaseModel):
    folder_path: str


@router.post("/terminal/session/{session_id}/navigate")
def navigate_terminal_session(session_id: str, req: NavigateTerminalSessionRequest):
    """Navigate an individual interactive terminal session to match a workspace folder path."""
    success = terminal_service.navigate_session(session_id, req.folder_path)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to navigate terminal session.")
    return {"success": True, "session_id": session_id, "folder_path": req.folder_path}


@router.websocket("/terminal/session/{session_id}/ws")
async def terminal_websocket(websocket: WebSocket, session_id: str):
    """
    Bidirectional WebSocket streaming for interactive terminal emulator (xterm.js).
    Streams stdout/stderr in real-time and receives interactive keystroke input and resize events.
    """
    await websocket.accept()
    sess = terminal_service.get_session(session_id)
    if not sess:
        await websocket.send_json({"type": "error", "message": f"Terminal session '{session_id}' not found."})
        await websocket.close()
        return

    pty = sess.get("_pty")
    stop_event = asyncio.Event()

    async def pty_reader():
        loop = asyncio.get_running_loop()
        idle_streak = 0
        while not stop_event.is_set():
            if not pty or not pty.isalive():
                break
            try:
                def do_read():
                    try:
                        pty.fileobj.settimeout(0.04)
                        return pty.read(8192)
                    except (socket.timeout, TimeoutError):
                        return None
                    except (EOFError, OSError):
                        return False

                chunk = await loop.run_in_executor(None, do_read)
                if chunk is False:
                    break
                if chunk:
                    idle_streak = 0
                    await websocket.send_json({"type": "output", "data": chunk})
                else:
                    idle_streak = min(idle_streak + 1, 6)
                    await asyncio.sleep(0.005 * idle_streak)
            except asyncio.CancelledError:
                break
            except Exception:
                break
        try:
            await websocket.send_json({"type": "exit", "code": pty.exitstatus if pty else 0})
        except Exception:
            pass

    reader_task = asyncio.create_task(pty_reader())

    # Virtual output callback allowing backend tools to display text in xterm without feeding stdin
    loop = asyncio.get_event_loop()
    def on_virtual_output(data: str):
        try:
            asyncio.run_coroutine_threadsafe(
                websocket.send_json({"type": "output", "data": data}),
                loop,
            )
        except Exception:
            pass

    terminal_service.add_listener(session_id, on_virtual_output)

    try:
        while True:
            msg = await websocket.receive_json()
            mtype = msg.get("type")
            if mtype == "input":
                data = msg.get("data", "")
                if data:
                    terminal_service.write(session_id, data)
            elif mtype == "resize":
                cols = msg.get("cols", 80)
                rows = msg.get("rows", 24)
                terminal_service.resize(session_id, cols, rows)
            elif mtype == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.debug(f"Terminal WebSocket closed on {session_id}: {e}")
    finally:
        stop_event.set()
        reader_task.cancel()
        terminal_service.remove_listener(session_id, on_virtual_output)


# ─── Error Intelligence & Command Planning Routes ─────────────────────────────

class DiagnoseErrorRequest(BaseModel):
    command: str = ""
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 1
    shell_type: str = "powershell"
    cwd: str = ""


class PlanCommandRequest(BaseModel):
    command: str
    folder_path: str = ""
    shell_type: str = "powershell"


@router.post("/diagnostics/diagnose")
def diagnose_error_route(req: DiagnoseErrorRequest):
    """Analyze a failed terminal operation and return structured root-cause diagnosis."""
    from app.services.error_intelligence_service import error_intelligence_service
    diag = error_intelligence_service.diagnose_error(
        command=req.command,
        stdout=req.stdout,
        stderr=req.stderr,
        exit_code=req.exit_code,
        shell_type=req.shell_type,
        cwd=req.cwd,
    )
    return diag.model_dump()


@router.post("/command/plan")
def plan_command_route(req: PlanCommandRequest):
    """Deconstruct and validate a command string into structured execution steps."""
    from app.services.command_planner_service import command_planner_service
    target = req.folder_path or str(workspace_service.get_active_workspace())
    plan = command_planner_service.plan_command(
        raw_command=req.command,
        workspace_root=target,
        shell_type=req.shell_type,
    )
    return plan.model_dump()


@router.get("/diagnostics/kb")
def get_error_kb_route():
    """Retrieve verified error patterns and learned recovery rules."""
    from app.services.recovery_engine_service import recovery_engine_service
    return recovery_engine_service._kb_data


# ─── Universal Project Management & Adapters ─────────────────────────────────

@router.get("/templates")
def list_project_templates():
    """List all available project templates and check system prerequisites."""
    from app.services.project_adapter_service import project_adapter_service
    return project_adapter_service.list_templates()


class CreateProjectRequest(BaseModel):
    name: str
    location: str
    project_type: str


@router.post("/project/create")
def create_project_route(req: CreateProjectRequest):
    """Scaffold a new project from a selected template adapter."""
    from app.services.project_adapter_service import project_adapter_service
    try:
        return project_adapter_service.create_project(
            name=req.name,
            location=req.location,
            project_type=req.project_type,
        )
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create project: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class CloneProjectRequest(BaseModel):
    repo_url: str
    destination_dir: str
    name: Optional[str] = None


@router.post("/project/clone")
def clone_project_route(req: CloneProjectRequest):
    """Clone a Git repository into a dedicated workspace folder."""
    from app.services.project_adapter_service import project_adapter_service
    try:
        return project_adapter_service.clone_repository(
            repo_url=req.repo_url,
            destination_dir=req.destination_dir,
            project_name=req.name,
        )
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Git clone error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/recent-projects")
def get_recent_projects():
    """List recent workspaces with paths and existence check."""
    from app.services.project_adapter_service import project_adapter_service
    return project_adapter_service.load_recent_projects()


class RemoveRecentProjectRequest(BaseModel):
    path: str


@router.post("/recent-projects/remove")
def remove_recent_project_route(req: RemoveRecentProjectRequest):
    """Remove a project from the recent projects list without deleting disk contents."""
    from app.services.project_adapter_service import project_adapter_service
    success = project_adapter_service.remove_recent_project(req.path)
    return {"success": success, "path": req.path}


class HostProjectRequest(BaseModel):
    folder_path: str
    port: Optional[int] = None


@router.post("/host")
def host_project_route(req: HostProjectRequest, db: Session = Depends(get_db)):
    """Start local dev server or static host for project workspace."""
    from app.services.project_adapter_service import project_adapter_service
    try:
        return project_adapter_service.host_workspace(req.folder_path, port=req.port, db=db)
    except Exception as e:
        logger.error(f"Failed to host project: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class StopHostRequest(BaseModel):
    folder_path: Optional[str] = None
    pid: Optional[int] = None


@router.post("/stop-host")
def stop_host_route(req: StopHostRequest):
    """Stop active local dev server or static host."""
    from app.services.project_adapter_service import project_adapter_service
    try:
        return project_adapter_service.stop_workspace_host(folder_path=req.folder_path, pid=req.pid)
    except Exception as e:
        logger.error(f"Failed to stop host: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/preview/ping")
def preview_ping(port: int = Query(3000), host: str = Query("127.0.0.1")):
    """Verify whether a local development server port is active and responding."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            is_open = (s.connect_ex((host, port)) == 0)
        return {"live": is_open, "host": host, "port": port, "url": f"http://{host}:{port}"}
    except Exception as e:
        return {"live": False, "host": host, "port": port, "error": str(e)}



