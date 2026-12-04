"""Preview-first, additive CSV migration endpoints."""
import json
from typing import Literal

import httpx

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import diary, game_playtime, models, steam
from ..import_formats import letterboxd_diary
from ..dependencies import get_current_user, get_db
from ..progress import lock_progress_owner
from ..import_formats import STRUCTURED_EXTENSIONS
from ..import_studio import (BOOK_DIARY_DATE_COLUMNS, MAX_IMPORT_BYTES, apply_classified, book_diary, classify_rows,
                             fingerprint, parse_csv, summarize)


router = APIRouter(prefix="/import-studio", tags=["import-studio"])


async def _read_upload(file: UploadFile) -> bytes:
    if not file.filename or not file.filename.lower().endswith((".csv", ".tsv", *STRUCTURED_EXTENSIONS)):
        raise HTTPException(status_code=400, detail="Choose a CSV, TSV, ZIP, XML, OPML or JSON export file.")
    content = await file.read(MAX_IMPORT_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="The selected file is empty.")
    return content


def _mapping_or_400(mapping_json: str) -> dict[str, str]:
    if not mapping_json:
        return {}
    try:
        value = json.loads(mapping_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Column mapping must be valid JSON.") from exc
    if not isinstance(value, dict) or not all(isinstance(key, str) and isinstance(item, str) for key, item in value.items()):
        raise HTTPException(status_code=400, detail="Column mapping must pair field names with CSV columns.")
    return value


def _parse_or_400(content: bytes, source: str, category: str | None, mapping: dict[str, str], filename: str):
    try:
        return parse_csv(content, source, category, mapping, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/preview/")
async def preview_import(
    request: Request = None,
    file: UploadFile = File(...),
    source: str = Form("auto"),
    category: str | None = Form(None),
    mapping_json: str = Form(""),
    status_filter: Literal["all", "ready", "duplicate", "invalid"] = Form("all"),
    offset: int = Form(0, ge=0),
    limit: int = Form(100, ge=1, le=100),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Parse a migration file and report every outcome without writing data."""
    content = await _read_upload(file)
    # Reading a ZIP or a 5 MB CSV and matching it against the library can take a couple of
    # seconds. A worker thread does it so other members' pages keep loading in the meantime.
    return await run_in_threadpool(_preview, db, current_user.id, content, source, category, mapping_json,
                                   status_filter, offset, limit, file.filename)


def _preview(db: Session, user_id: int, content: bytes, source: str, category: str | None, mapping_json: str,
             status_filter: str, offset: int, limit: int, filename: str) -> dict:
    mapping = _mapping_or_400(mapping_json)
    detected, rows = _parse_or_400(content, source, category, mapping, filename)
    digest = fingerprint(content, source, category or "", mapping_json, filename)
    classified = classify_rows(db, user_id, rows)
    summary = summarize(detected, digest, classified, status_filter, offset, limit)
    return {**summary, "diary_count": len(_diary_plan(db, user_id, detected, content, filename)),
            "playtime_refresh_count": game_playtime.refreshable(db, user_id, classified)}


def _diary_plan(db: Session, user_id: int, detected: str, content: bytes, filename: str) -> list[dict]:
    """Dated finishes not yet in the member's journal: Letterboxd diary visits and the
    read dates in Goodreads and StoryGraph files. Other sources have no dated visits."""
    if detected == "letterboxd":
        return diary.plan_letterboxd_import(db, user_id, letterboxd_diary(content, filename))
    if detected in BOOK_DIARY_DATE_COLUMNS:
        return diary.plan_dated_import(db, user_id, book_diary(content, detected, filename))
    return []


@router.post("/apply/")
async def apply_import(
    request: Request = None,
    file: UploadFile = File(...),
    fingerprint_confirmation: str = Form(...),
    source: str = Form("auto"),
    category: str | None = Form(None),
    mapping_json: str = Form(""),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Atomically create only the rows that a matching preview marked ready."""
    content = await _read_upload(file)
    return await run_in_threadpool(_apply, db, current_user.id, content, fingerprint_confirmation, source, category,
                                   mapping_json, file.filename)


def _apply(db: Session, user_id: int, content: bytes, fingerprint_confirmation: str, source: str,
           category: str | None, mapping_json: str, filename: str) -> dict:
    digest = fingerprint(content, source, category or "", mapping_json, filename)
    if digest != fingerprint_confirmation:
        raise HTTPException(status_code=409, detail="The file changed after preview. Preview it again before importing.")
    mapping = _mapping_or_400(mapping_json)
    detected, rows = _parse_or_400(content, source, category, mapping, filename)
    try:
        # Reserve SQLite's write transaction too; FOR UPDATE alone is ignored
        # there. Reclassify only after another same-owner import has committed.
        lock_progress_owner(db, user_id)
        classified = classify_rows(db, user_id, rows)
        result = apply_classified(db, user_id, classified)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Nothing was imported because the batch could not be saved.") from exc
    diary_created = 0
    try:
        # After the titles are saved, so each visit can link to its film in the library.
        diary_created = diary.save_dated_import(
            db, user_id, [{"category": "movies", **row} for row in _diary_plan(db, user_id, detected, content, filename)])
    except Exception:
        # The titles are already saved; a diary that can't be added never undoes them.
        db.rollback()
    return {**result, "detected_source": detected, "diary_created": diary_created}


@router.get("/template/{category}/")
async def download_template(
    category: str,
    current_user: models.User = Depends(get_current_user),
):
    """Download a safe generic CSV starter for one built-in media category."""
    normalized = category.strip().lower()
    if normalized not in {"movies", "tv-shows", "anime", "video-games", "music", "books", "manga", "podcasts", "audiobooks"}:
        raise HTTPException(status_code=404, detail="Unknown media category.")
    columns = {
        "movies": "title,director,year,rating,watched,review\n",
        "tv-shows": "title,year,seasons,episodes,rating,watched,review\n",
        "anime": "title,year,seasons,episodes,rating,watched,review\n",
        "video-games": "title,release_date,genre,rating,played,review\n",
        "music": "title,artist,year,genre,rating,listened,review\n",
        "books": "title,author,year,genre,rating,read,review\n",
        "manga": "title,author,year,genre,volumes,chapters,rating,read,review\n",
        "podcasts": "title,host,year,genre,episodes,rating,listened,review\n",
        "audiobooks": "title,author,narrator,year,genre,length_hours,rating,listened,review\n",
    }
    filename = f"omnitrackr-{normalized}-template.csv"
    return Response(
        content=columns[normalized],
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class SteamProfileRequest(BaseModel):
    profile: str = Field(..., min_length=1, max_length=200)


@router.get("/steam/")
async def steam_status(current_user: models.User = Depends(get_current_user)):
    """Whether Steam import is set up here, so the Import Studio can hide it when it isn't."""
    return {"enabled": steam.enabled()}


@router.post("/steam/library/")
async def steam_library(
    payload: SteamProfileRequest,
    request: Request = None,
    current_user: models.User = Depends(get_current_user),
):
    """Read the member's owned games from Steam. Nothing is saved; the browser previews the result."""
    if not steam.enabled():
        raise HTTPException(status_code=503, detail="Steam import isn't set up on this site yet.")
    client = getattr(request.app.state, "external_api_client", None) if request is not None else None
    try:
        if client is None:
            async with httpx.AsyncClient(follow_redirects=False) as fallback:
                return await steam.library(fallback, payload.profile)
        return await steam.library(client, payload.profile)
    except steam.SteamError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
