"""Project CRUD, upload, and proxy-frame serving."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from fastapi.testclient import TestClient

from stable.core.project import Project
from stable.core.types import PointTrack

from ._helpers import seed_tracks, upload_clip, wait_job


def test_create_project_generates_proxy(client: TestClient, tiny_clip) -> None:
    path, source = tiny_clip
    detail = upload_clip(client, path)

    assert detail["video"]["frames"] == source.frame_count
    assert detail["video"]["w"] == source.width
    assert detail["video"]["h"] == source.height
    assert detail["points"] == []
    assert detail["proxy"]["half"] == {"ready": False}

    job = wait_job(client, detail["id"], detail["proxy_job_id"])
    assert job["status"] == "done", job
    assert job["result"]["count"] == source.frame_count

    refreshed = client.get(f"/api/projects/{detail['id']}").json()
    assert refreshed["proxy"]["half"]["ready"] is True
    assert refreshed["proxy"]["half"]["count"] == source.frame_count


def test_create_project_rejects_empty_upload(client: TestClient) -> None:
    response = client.post("/api/projects", files={"file": ("empty.mp4", b"", "video/mp4")})
    assert response.status_code == 400


def test_create_project_rejects_garbage_bytes(client: TestClient) -> None:
    response = client.post(
        "/api/projects", files={"file": ("not-a-video.mp4", b"this is not a video", "video/mp4")}
    )
    assert response.status_code == 400


def test_list_and_delete_project(client: TestClient, tiny_clip) -> None:
    path, _source = tiny_clip
    detail = upload_clip(client, path, name="Alpha")

    listing = client.get("/api/projects").json()
    assert any(p["id"] == detail["id"] and p["name"] == "Alpha" for p in listing)

    response = client.delete(f"/api/projects/{detail['id']}")
    assert response.status_code == 200

    listing_after = client.get("/api/projects").json()
    assert all(p["id"] != detail["id"] for p in listing_after)

    missing = client.get(f"/api/projects/{detail['id']}")
    assert missing.status_code == 404


def test_listing_counts_displayed_tracks(client: TestClient, tiny_clip, workspace) -> None:
    detail = upload_clip(client, tiny_clip[0])
    project_id = detail["id"]
    wait_job(client, project_id, detail["proxy_job_id"])

    def stats():
        return next(p["tracking_stats"] for p in client.get("/api/projects").json()
                    if p["id"] == project_id)

    assert stats() == {"tracked": 0, "total": 0}
    for _ in range(2):
        response = client.post(
            f"/api/projects/{project_id}/points",
            json={"frame": 0, "x": 10, "y": 10, "tracker": "lk"},
        )
        assert response.status_code == 200
    assert stats() == {"tracked": 0, "total": 2}

    project = workspace.load_project(project_id)
    n = project.video.frames
    empty_path = workspace.tracks_dir(project_id) / "empty.npz"
    empty_path.parent.mkdir(parents=True, exist_ok=True)
    PointTrack(
        points=np.full((n, 2), np.nan, dtype=np.float32),
        confidence=np.zeros(n, dtype=np.float32),
        visible=np.zeros(n, dtype=bool),
    ).save_npz(empty_path)

    def add_empty(project: Project) -> None:
        project.points[0].raw = project.relative_path(str(empty_path))

    workspace.update_project(project_id, add_empty)
    assert stats() == {"tracked": 0, "total": 2}

    positions = np.full((n, 2), np.nan, dtype=np.float32)
    positions[0] = (10, 10)
    tracked = PointTrack(
        points=positions,
        confidence=np.ones(n, dtype=np.float32),
        visible=np.ones(n, dtype=bool),
    )
    point_id = seed_tracks(workspace, project_id, [tracked])[0]
    assert stats() == {"tracked": 1, "total": 3}

    def mask_track(project: Project) -> None:
        project.point(point_id).track_range = (1, n)

    workspace.update_project(project_id, mask_track)
    assert stats() == {"tracked": 0, "total": 3}


def test_listing_reports_missing_track_statistics(
    client: TestClient, tiny_clip, workspace, caplog
) -> None:
    detail = upload_clip(client, tiny_clip[0])
    project_id = detail["id"]
    wait_job(client, project_id, detail["proxy_job_id"])
    response = client.post(
        f"/api/projects/{project_id}/points",
        json={"frame": 0, "x": 10, "y": 10, "tracker": "lk"},
    )
    point_id = response.json()["id"]

    def remove_track(project: Project) -> None:
        project.point(point_id).raw = "tracks/missing.npz"

    workspace.update_project(project_id, remove_track)
    listing = client.get("/api/projects").json()
    assert next(p["tracking_stats"] for p in listing if p["id"] == project_id) is None
    assert next(p["thumbnail_frame"] for p in listing if p["id"] == project_id) is None
    assert next(p["classes"] for p in listing if p["id"] == project_id) is None
    assert "Cannot load tracking statistics" in caplog.text
    missing_path = workspace.tracks_dir(project_id) / "missing.npz"
    missing_path.parent.mkdir(parents=True, exist_ok=True)
    missing_path.write_bytes(b"PK\x03\x04broken")
    listing = client.get("/api/projects").json()
    assert next(p["tracking_stats"] for p in listing if p["id"] == project_id) is None


def test_listing_unique_track_classes(client: TestClient, tiny_clip, workspace) -> None:
    detail = upload_clip(client, tiny_clip[0])
    project_id = detail["id"]
    wait_job(client, project_id, detail["proxy_job_id"])

    def classes():
        return next(p["classes"] for p in client.get("/api/projects").json()
                    if p["id"] == project_id)

    assert classes() == []
    for _ in range(5):
        response = client.post(
            f"/api/projects/{project_id}/points",
            json={"frame": 0, "x": 10, "y": 10, "tracker": "lk"},
        )
        assert response.status_code == 200

    def categorize(project: Project) -> None:
        for point, category in zip(
            project.points, ["car", "person", "car", None, None], strict=True
        ):
            point.category = category

    workspace.update_project(project_id, categorize)
    assert classes() == ["car", "person", "uncategorized"]


def test_listing_thumbnail_uses_earliest_annotation(
    client: TestClient, tiny_clip, workspace
) -> None:
    detail = upload_clip(client, tiny_clip[0])
    project_id = detail["id"]
    wait_job(client, project_id, detail["proxy_job_id"])

    def thumbnail_frame():
        return next(p["thumbnail_frame"] for p in client.get("/api/projects").json()
                    if p["id"] == project_id)

    assert thumbnail_frame() == 0
    for frame in (8, 5):
        response = client.post(
            f"/api/projects/{project_id}/points",
            json={"frame": frame, "x": 10, "y": 10, "tracker": "lk"},
        )
        assert response.status_code == 200
    assert thumbnail_frame() == 5

    n = workspace.load_project(project_id).video.frames
    positions = np.full((n, 2), np.nan, dtype=np.float32)
    positions[2:4] = (10, 10)
    track = PointTrack(
        points=positions,
        confidence=np.ones(n, dtype=np.float32),
        visible=np.ones(n, dtype=bool),
    )
    point_id = seed_tracks(workspace, project_id, [track])[0]

    def move_anchor(project: Project) -> None:
        point = project.point(point_id)
        point.queries[0] = replace(point.queries[0], frame=7)

    workspace.update_project(project_id, move_anchor)
    assert thumbnail_frame() == 2
    response = client.get(f"/api/projects/{project_id}/frames/{thumbnail_frame()}")
    assert response.status_code == 200
    assert response.content == client.get(f"/api/projects/{project_id}/frames/2").content

    def trim_track(project: Project) -> None:
        project.point(point_id).track_range = (3, n)

    workspace.update_project(project_id, trim_track)
    assert thumbnail_frame() == 3


def test_rename_project(client: TestClient, tiny_clip) -> None:
    path, _source = tiny_clip
    detail = upload_clip(client, path, name="Original")

    response = client.patch(f"/api/projects/{detail['id']}", json={"name": "Renamed"})
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed"


def test_unknown_project_returns_404(client: TestClient) -> None:
    response = client.get("/api/projects/does-not-exist")
    assert response.status_code == 404


def test_frame_requires_proxy(client: TestClient, tiny_clip) -> None:
    path, _source = tiny_clip
    detail = upload_clip(client, path)
    # Fetching before the proxy job finishes must fail cleanly, not 500.
    response = client.get(f"/api/projects/{detail['id']}/frames/0")
    assert response.status_code == 404

    wait_job(client, detail["id"], detail["proxy_job_id"])
    ready = client.get(f"/api/projects/{detail['id']}/frames/0")
    assert ready.status_code == 200
    assert ready.headers["content-type"] == "image/jpeg"

    out_of_range = client.get(f"/api/projects/{detail['id']}/frames/9999")
    assert out_of_range.status_code == 404
