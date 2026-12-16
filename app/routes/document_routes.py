"""
Document Intelligence API Routes.
Provides REST endpoints for:
- Uploading single or multiple documents (PDF, DOCX, TXT, MD, CSV, XLSX, PPTX, Images)
- Background indexing status & progress polling
- Listing & searching the Document Library
- Viewing extracted page-by-page content & serving original files for inline preview at #page=N
- Hybrid semantic + FTS5 search with page citations
- Re-indexing & full deletion cleanup
"""
import json
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.logging import get_logger
from app.models.document import Document
from app.services.document_parser_service import DocumentValidationError
from app.services.document_retrieval_service import document_retrieval_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _doc_to_dict(doc: Document) -> dict:
    summary = {}
    if doc.summary_cache:
        try:
            summary = json.loads(doc.summary_cache)
        except Exception:
            summary = {}
    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_ext": doc.file_ext,
        "mime_type": doc.mime_type,
        "file_size": doc.file_size,
        "sha256_hash": doc.sha256_hash,
        "status": doc.status,
        "status_message": doc.status_message,
        "progress_pct": doc.progress_pct,
        "error_message": doc.error_message,
        "page_count": doc.page_count,
        "chunk_count": doc.chunk_count,
        "has_tables": bool(doc.has_tables),
        "has_images": bool(doc.has_images),
        "ocr_used": bool(doc.ocr_used),
        "visual_limitations": doc.visual_limitations,
        "summary_cache": summary,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
        "indexed_at": doc.indexed_at.isoformat() if doc.indexed_at else None,
    }


class DocumentSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    document_ids: Optional[List[int]] = None
    conversation_id: Optional[int] = None
    top_k: int = Field(default=6, ge=1, le=20)


class LinkDocumentRequest(BaseModel):
    conversation_id: int


@router.post("/upload")
async def upload_documents(
    files: List[UploadFile] = File(...),
    conversation_id: Optional[int] = Form(None),
    sync: bool = Form(False),
    db: Session = Depends(get_db),
):
    """
    Upload one or more documents for extraction, OCR (if scanned), and local vector indexing.
    Processes asynchronously in background by default unless sync=true is requested.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    results = []
    errors = []

    for f in files:
        fname = f.filename or "uploaded_file"
        try:
            content = await f.read()
            doc, reused = document_retrieval_service.ingest_bytes(
                db=db,
                content=content,
                original_filename=fname,
                mime_type=f.content_type or "application/octet-stream",
                conversation_id=conversation_id,
                background=not sync,
            )
            item = _doc_to_dict(doc)
            item["duplicate_reused"] = reused
            results.append(item)
        except DocumentValidationError as e:
            errors.append({"filename": fname, "error": str(e)})
        except Exception as e:
            logger.error(f"Upload error for '{fname}': {e}", exc_info=True)
            errors.append({"filename": fname, "error": f"Upload processing failed: {e}"})
        finally:
            await f.close()

    if not results and errors:
        raise HTTPException(status_code=400, detail=errors[0]["error"])

    return {
        "documents": results,
        "errors": errors,
        "uploaded_count": len(results),
    }


@router.get("")
def list_documents(
    q: str = Query("", description="Filter by filename"),
    conversation_id: Optional[int] = Query(None, description="Filter by linked conversation"),
    db: Session = Depends(get_db),
):
    """List uploaded documents in the Document Library."""
    docs = document_retrieval_service.list_documents(db, query=q, conversation_id=conversation_id)
    return [_doc_to_dict(d) for d in docs]


@router.post("/search")
def search_documents(req: DocumentSearchRequest, db: Session = Depends(get_db)):
    """Search across indexed document chunks using local hybrid vector + FTS5 retrieval."""
    chunks = document_retrieval_service.search_chunks(
        db=db,
        query=req.query,
        document_ids=req.document_ids,
        conversation_id=req.conversation_id,
        top_k=req.top_k,
    )
    return {"query": req.query, "results": chunks, "count": len(chunks)}


@router.get("/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    """Get full metadata and structured concept summary for a document."""
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return _doc_to_dict(doc)


@router.get("/{doc_id}/status")
def get_document_status(doc_id: int, db: Session = Depends(get_db)):
    """Poll background indexing progress & status."""
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "id": doc.id,
        "filename": doc.filename,
        "status": doc.status,
        "progress_pct": doc.progress_pct,
        "status_message": doc.status_message,
        "error_message": doc.error_message,
        "page_count": doc.page_count,
        "chunk_count": doc.chunk_count,
        "ocr_used": bool(doc.ocr_used),
        "visual_limitations": doc.visual_limitations,
    }


@router.get("/{doc_id}/pages")
def get_document_pages(
    doc_id: int,
    page: Optional[int] = Query(None, ge=1, description="Fetch single page number"),
    start: Optional[int] = Query(None, ge=1),
    end: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
):
    """Retrieve extracted page-by-page text, headings, tables, and visual notes."""
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    p_start = page if page is not None else start
    p_end = page if page is not None else end
    pages = document_retrieval_service.get_document_pages(db, doc_id, page_start=p_start, page_end=p_end)
    return {
        "document": _doc_to_dict(doc),
        "pages": [
            {
                "page_number": p.page_number,
                "page_label": p.page_label,
                "text_content": p.text_content,
                "headings": json.loads(p.headings_json or "[]"),
                "tables": json.loads(p.tables_json or "[]"),
                "ocr_applied": bool(p.ocr_applied),
                "image_count": p.image_count,
                "visual_notes": p.visual_notes or "",
            }
            for p in pages
        ],
    }


@router.get("/{doc_id}/file")
def preview_document_file(doc_id: int, db: Session = Depends(get_db)):
    """Serve the original uploaded document inline (supports browser PDF preview #page=N)."""
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    originals_dir = (document_retrieval_service.get_base_dir() / "originals").resolve()
    file_path = Path(doc.stored_path).resolve()
    try:
        file_path.relative_to(originals_dir)
    except ValueError:
        raise HTTPException(status_code=403, detail="Access denied: invalid storage path.")

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Original file not found on disk.")

    media = doc.mime_type or "application/octet-stream"
    if doc.file_ext == ".pdf":
        media = "application/pdf"
    elif doc.file_ext in (".txt", ".md", ".markdown", ".csv"):
        media = "text/plain; charset=utf-8"

    return FileResponse(
        path=str(file_path),
        media_type=media,
        headers={"Content-Disposition": f'inline; filename="{doc.filename}"'},
    )


@router.post("/{doc_id}/reindex")
def reindex_document(doc_id: int, sync: bool = Query(True), db: Session = Depends(get_db)):
    """Re-extract and rebuild chunks/vectors for an existing document."""
    try:
        doc = document_retrieval_service.reindex_document(db, doc_id, background=not sync)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        return _doc_to_dict(doc)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{doc_id}/link")
def link_document_to_conversation(doc_id: int, req: LinkDocumentRequest, db: Session = Depends(get_db)):
    """Attach an indexed library document to a conversation."""
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    document_retrieval_service.link_to_conversation(db, req.conversation_id, doc_id)
    return {"linked": True, "document_id": doc_id, "conversation_id": req.conversation_id}


@router.delete("/{doc_id}/link")
def unlink_document_from_conversation(
    doc_id: int,
    conversation_id: int = Query(...),
    db: Session = Depends(get_db),
):
    """Detach a document from a conversation without deleting it from the Document Library."""
    unlinked = document_retrieval_service.unlink_from_conversation(db, conversation_id, doc_id)
    return {"unlinked": unlinked, "document_id": doc_id, "conversation_id": conversation_id}


@router.delete("/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    """Delete a document along with its extracted cache, chunks, vectors, and FTS5 index."""
    deleted = document_retrieval_service.delete_document(db, doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"deleted": True, "document_id": doc_id}
