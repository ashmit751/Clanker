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
    overwrite: bool = False


class VaultNoteUpdate(BaseModel):
    note_path: str
    target_text: Optional[str] = ""
    replacement_text: Optional[str] = ""
    content: Optional[str] = None


class VaultMemoryAppend(BaseModel):
    relative_path: str
    content: str
    section: Optional[str] = None


@router.get("/status")
def get_vault_status():
    """Get the current operational status of the Obsidian Brain integration."""
    return obsidian_vault_service.get_status()


@router.get("/feed")
def get_vault_live_feed(limit: int = Query(default=20, ge=1, le=30)):
    """Lightweight live feed of indexed notes, recent updates, and wikilink graph edges."""
    return obsidian_vault_service.get_live_feed(limit=limit)


@router.get("/diagnostics")
def get_vault_diagnostics():
    """Retrieve observability diagnostics for the most recent Obsidian Brain retrieval."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")
    return obsidian_vault_service.get_last_diagnostic()


@router.get("/notes")
def list_vault_notes(category: Optional[str] = Query(None, description="Filter by folder/category")):
    """List all indexed notes in the vault with their summaries, tags, and read-only status."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")
    return obsidian_vault_service.list_notes(category=category)


@router.get("/notes/{relative_path:path}")
def get_vault_note(relative_path: str, section: Optional[str] = Query(None, description="Specific section to read")):
    """Retrieve full content and parsed metadata for a specific note."""
    if not obsidian_vault_service.is_available():
        raise HTTPException(status_code=503, detail="Obsidian vault is not available or unconfigured.")
    
    note_data = obsidian_vault_service.read_note(relative_path, section=section)
    if not note_data:
        raise HTTPException(status_code=404, detail=f"Note '{relative_path}' not found in vault.")

    return note_data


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
            "snippet": getattr(note, "snippet", "") or note.summary,
            "relevance_score": round(score, 2),
            "is_readonly": note.is_readonly,
        }
        for note, score in results
    ]


@router.post("/notes")
@router.post("/memory")
def save_vault_memory(req: VaultMemoryCreate):
    """Safely create or store a note in the vault."""
    try:
        res = obsidian_vault_service.create_note(
            title=req.title,
            content=req.content,
            folder=req.folder,
            tags=req.tags,
            summary=req.summary,
            overwrite=req.overwrite,
        )
        return res
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write memory note: {e}")


@router.patch("/notes")
@router.post("/update")
def update_vault_note(req: VaultNoteUpdate):
    """Safely update an existing note using targeted search-and-replace."""
    try:
        res = obsidian_vault_service.update_note(
            title_or_path=req.note_path,
            target_text=req.target_text or "",
            replacement_text=req.replacement_text or "",
            new_content=req.content,
        )
        return res
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update note: {e}")


@router.post("/append")
def append_vault_memory(req: VaultMemoryAppend):
    """Safely append updates to an existing permitted memory note."""
    try:
        res = obsidian_vault_service.append_note(
            title_or_path=req.relative_path,
            content=req.content,
            section_heading=req.section,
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
