"""
Obsidian Vault API routes.
Provides REST endpoints for:
- Querying vault status and indexing statistics
- Browsing notes and folder hierarchies
- Reading note content, frontmatter, tags, and wikilinks
- Multi-factor searching across the vault
- Storing and appending durable memories with security validation
- Triggering index refresh
"""
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.obsidian_vault_service import obsidian_vault_service

router = APIRouter(prefix="/api/vault", tags=["vault"])


class VaultSearchRequest(BaseModel):
    query: str
    category: Optional[str] = None
    limit: int = Field(default=4, ge=1, le=20)


class VaultMemoryCreate(BaseModel):
    title: str
    content: str
    folder: str = "03 - Memory"
    tags: Optional[List[str]] = None
    summary: str = ""


class VaultMemoryAppend(BaseModel):
    relative_path: str
    content: str


@router.get("/status")
def get_vault_status():
    """Get the current operational status of the Obsidian Brain integration."""
    return obsidian_vault_service.get_status()


@router.get("/notes")
def list_vault_notes(category: Optional[str] = Query(None, description="Filter by folder/category")):
    """List all indexed notes in the vault with their summaries, tags, and read-only status."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")
    return obsidian_vault_service.list_notes(category=category)


@router.get("/notes/{relative_path:path}")
def get_vault_note(relative_path: str):
    """Retrieve full content and parsed metadata for a specific note."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")
    
    note = obsidian_vault_service.get_note(relative_path)
    if not note:
        raise HTTPException(status_code=404, detail=f"Note '{relative_path}' not found in vault.")

    return {
        "title": note.title,
        "relative_path": note.relative_path,
        "category": note.category,
        "frontmatter": note.frontmatter,
        "tags": note.tags,
        "wikilinks": note.wikilinks,
        "summary": note.summary,
        "content": note.content,
        "is_readonly": note.is_readonly,
        "mtime": note.mtime,
    }


@router.post("/search")
def search_vault_notes(req: VaultSearchRequest):
    """Perform multi-factor relevance search across the Obsidian Brain."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")

    results = obsidian_vault_service.search_notes(
        query=req.query,
        limit=req.limit,
        category=req.category,
    )

    return [
        {
            "title": note.title,
            "relative_path": note.relative_path,
            "category": note.category,
            "tags": note.tags,
            "summary": note.summary,
            "relevance_score": round(score, 2),
            "is_readonly": note.is_readonly,
        }
        for note, score in results
    ]


@router.post("/memory")
def save_vault_memory(req: VaultMemoryCreate):
    """Safely store a new memory or knowledge note in the vault."""
    try:
        res = obsidian_vault_service.write_memory_note(
            title=req.title,
            content=req.content,
            folder=req.folder,
            tags=req.tags,
            summary=req.summary,
        )
        return res
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write memory note: {e}")


@router.post("/append")
def append_vault_memory(req: VaultMemoryAppend):
    """Safely append updates to an existing permitted memory note."""
    try:
        res = obsidian_vault_service.append_memory_note(
            relative_path=req.relative_path,
            addition=req.content,
        )
        return res
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to append note: {e}")


@router.post("/refresh")
def refresh_vault_index():
    """Force an immediate re-index of all Markdown notes in the vault."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")
    count = obsidian_vault_service.refresh_index(force=True)
    return {"refreshed": True, "note_count": count}
