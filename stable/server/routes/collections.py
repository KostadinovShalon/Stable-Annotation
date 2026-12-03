"""Multi-video projects built from the existing single-video workspaces."""

from __future__ import annotations

import io
import os
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ...core.errors import StableError
from ..jobs import JobManager, get_job_manager
from ..storage import Workspace, get_workspace
from .export import TRACK_FORMATS, export_tracks
from .projects import _submit_proxy_job

router = APIRouter(prefix="/collections", tags=["multi-video projects"])

VIDEO_EXTENSIONS = frozenset({
    ".3gp", ".avi", ".flv", ".m2ts", ".m4v", ".mkv", ".mov", ".mp4",
    ".mpeg", ".mpg", ".mts", ".ogv", ".ts", ".webm", ".wmv",
})


class CollectionCreate(BaseModel):
    """Fields for a new multi-video project."""

    name: str
    description: str = ""


class CollectionUpdate(BaseModel):
    """Fields to update on a multi-video project."""

    name: str | None = None
    description: str | None = None


class LocalVideoPath(BaseModel):
    """An absolute path on the server's filesystem."""

    path: str


class LocalDirectoryScan(BaseModel):
    """A directory on the server and whether to include subdirectories."""

    path: str
    recursive: bool = False


def _detail(workspace: Workspace, collection: dict[str, Any]) -> dict[str, Any]:
    return {
        **collection,
        "videos": [workspace.load_meta(video_id).to_dict() for video_id in collection["video_ids"]],
    }


@router.get("")
def list_collections(workspace: Workspace = Depends(get_workspace)) -> list[dict[str, Any]]:
    """List multi-video projects and their videos."""
    return [_detail(workspace, item) for item in workspace.list_collections()]


@router.post("")
def create_collection(
    body: CollectionCreate, workspace: Workspace = Depends(get_workspace)
) -> dict[str, Any]:
    """Create an empty multi-video project."""
    return _detail(workspace, workspace.create_collection(body.name, body.description))


@router.get("/{collection_id}")
def get_collection(
    collection_id: str, workspace: Workspace = Depends(get_workspace)
) -> dict[str, Any]:
    """Return one multi-video project."""
    return _detail(workspace, workspace.get_collection(collection_id))


@router.patch("/{collection_id}")
def update_collection(
    collection_id: str, body: CollectionUpdate, workspace: Workspace = Depends(get_workspace)
) -> dict[str, Any]:
    """Rename or update the description of a multi-video project."""
    return _detail(workspace, workspace.update_collection(
        collection_id, name=body.name, description=body.description
    ))


@router.delete("/{collection_id}")
def delete_collection(
    collection_id: str,
    workspace: Workspace = Depends(get_workspace),
    jobs: JobManager = Depends(get_job_manager),
) -> dict[str, str]:
    """Delete the project and its videos once their jobs have finished."""
    collection = workspace.get_collection(collection_id)
    if any(
        job["status"] in ("queued", "running")
        for video_id in collection["video_ids"]
        for job in jobs.snapshot(video_id)
    ):
        raise HTTPException(status_code=409, detail="wait for video jobs to finish before deleting")
    workspace.delete_collection(collection_id)
    return {"status": "deleted"}


@router.post("/{collection_id}/videos")
async def upload_videos(
    collection_id: str,
    files: list[UploadFile] = File(...),
    workspace: Workspace = Depends(get_workspace),
    jobs: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    """Upload multiple videos, reporting each failure without hiding successes."""
    workspace.get_collection(collection_id)
    uploaded: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for file in files:
        filename = file.filename or "video.mp4"
        data = await file.read()
        if not data:
            errors.append({"file": filename, "error": "uploaded file is empty"})
            continue
        try:
            meta, _ = workspace.create_project(video_bytes=data, original_filename=filename)
        except StableError as exc:
            errors.append({"file": filename, "error": str(exc)})
            continue
        try:
            workspace.update_collection(collection_id, add_video=meta.id)
        except StableError as exc:
            errors.append({
                "file": filename,
                "error": f"{exc}; uploaded video remains standalone as {meta.id}",
            })
            continue
        job_id = _submit_proxy_job(workspace, jobs, meta.id)
        uploaded.append({**meta.to_dict(), "proxy_job_id": job_id})
    return {"uploaded": uploaded, "errors": errors}


@router.post("/{collection_id}/local-videos")
def add_local_video(
    collection_id: str,
    body: LocalVideoPath,
    workspace: Workspace = Depends(get_workspace),
    jobs: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    """Add an existing server-local video without copying its source."""
    workspace.get_collection(collection_id)
    meta, _ = workspace.create_project_from_path(Path(body.path))
    try:
        workspace.update_collection(collection_id, add_video=meta.id)
    except StableError as exc:
        raise HTTPException(
            status_code=400, detail=f"{exc}; video remains standalone as {meta.id}"
        ) from exc
    return {**meta.to_dict(), "proxy_job_id": _submit_proxy_job(workspace, jobs, meta.id)}


@router.post("/{collection_id}/scan-directory")
def scan_directory(
    collection_id: str,
    body: LocalDirectoryScan,
    workspace: Workspace = Depends(get_workspace),
) -> dict[str, list[str]]:
    """Find video candidates by extension without importing or decoding them."""
    workspace.get_collection(collection_id)
    directory = Path(body.path)
    if not directory.is_absolute():
        raise HTTPException(status_code=400, detail="directory path must be absolute")
    pending = [os.path.abspath(directory)]
    videos: list[str] = []
    try:
        while pending:
            current = pending.pop()
            with os.scandir(current) as entries:
                for entry in entries:
                    if body.recursive and entry.is_dir(follow_symlinks=False):
                        pending.append(entry.path)
                    elif Path(entry.name).suffix.lower() in VIDEO_EXTENSIONS and entry.is_file():
                        videos.append(entry.path)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"cannot scan directory: {exc}") from exc
    return {"paths": sorted(videos, key=lambda path: (path.casefold(), path))}


@router.get("/{collection_id}/export")
def export_collection(
    collection_id: str,
    format: str = "csv",
    workspace: Workspace = Depends(get_workspace),
) -> Response:
    """Export each video's tracks as a named file at the root of a ZIP."""
    if format not in TRACK_FORMATS:
        raise HTTPException(
            status_code=400, detail=f"format must be one of {', '.join(TRACK_FORMATS)}"
        )
    collection = workspace.get_collection(collection_id)
    buffer = io.BytesIO()
    extension = {"csv": "csv", "json": "json", "coco": "json", "ae": "txt"}[format]
    video_ids = collection["video_ids"]
    stems = []
    for video_id in video_ids:
        filename = workspace.load_meta(video_id).original_filename.replace("\\", "/")
        stem = Path(filename).stem
        stems.append(stem if stem not in ("", ".", "..") else "video")
    counts = Counter(stem.casefold() for stem in stems)
    taken = set(counts)
    next_index: dict[str, int] = {}
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for video_id, stem in zip(video_ids, stems, strict=True):
            name = stem
            key = stem.casefold()
            if counts[key] > 1:
                index = next_index.get(key, 1)
                name = f"{stem}_{index}"
                while name.casefold() in taken:
                    index += 1
                    name = f"{stem}_{index}"
                next_index[key] = index + 1
                taken.add(name.casefold())
            exported = export_tracks(video_id, format, workspace)
            archive.writestr(f"{name}.{extension}", exported.body)
    return Response(
        content=buffer.getvalue(), media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=project-tracks.zip"},
    )
