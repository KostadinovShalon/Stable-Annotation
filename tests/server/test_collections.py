"""Multi-video projects preserve the existing video workspace API."""

import io
import json
import zipfile
from pathlib import Path

from stable.server.jobs import get_job_manager

from ._helpers import upload_clip, wait_job


def test_collection_crud_multi_upload_and_bulk_export(client, tiny_clip, workspace):
    clip, _ = tiny_clip
    standalone = upload_clip(client, clip)
    wait_job(client, standalone["id"], standalone["proxy_job_id"])
    created = client.post("/api/collections", json={"name": "Animals", "description": "First"})
    assert created.status_code == 200
    collection_id = created.json()["id"]
    updated = client.patch(
        f"/api/collections/{collection_id}", json={"name": "Wildlife", "description": "Second"}
    )
    assert updated.json()["name"] == "Wildlife"
    assert updated.json()["description"] == "Second"
    data = Path(clip).read_bytes()
    uploaded = client.post(
        f"/api/collections/{collection_id}/videos",
        files=[
            ("files", ("one.mp4", data, "video/mp4")),
            ("files", ("empty.mp4", b"", "video/mp4")),
            ("files", ("two.mp4", data, "video/mp4")),
        ],
    )
    assert uploaded.status_code == 200
    result = uploaded.json()
    assert len(result["uploaded"]) == 2
    assert result["errors"][0]["file"] == "empty.mp4"
    ids = [row["id"] for row in result["uploaded"]]
    for row in result["uploaded"]:
        wait_job(client, row["id"], row["proxy_job_id"])
    listed = client.get(f"/api/collections/{collection_id}").json()
    assert [video["id"] for video in listed["videos"]] == ids
    stats = {row["id"]: row["tracking_stats"] for row in client.get("/api/projects").json()}
    assert all(stats[id] == {"tracked": 0, "total": 0} for id in ids)

    exported = client.get(f"/api/collections/{collection_id}/export?format=coco")
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert set(archive.namelist()) == {"videos.json", *(f"{id}/tracks.json" for id in ids)}
        manifest = json.loads(archive.read("videos.json"))
        assert [row["original_filename"] for row in manifest] == ["one.mp4", "two.mp4"]
        first = json.loads(archive.read(f"{ids[0]}/tracks.json"))
        assert first["info"]["video_file_name"] == "one.mp4"

    assert client.delete(f"/api/collections/{collection_id}").status_code == 200
    assert all(not workspace.project_dir(id).exists() for id in ids)
    assert workspace.project_dir(standalone["id"]).exists()
    assert client.get("/api/collections").json() == []


def test_deleting_a_video_removes_its_collection_membership(client, tiny_clip):
    collection_id = client.post("/api/collections", json={"name": "Group"}).json()["id"]
    uploaded = client.post(
        f"/api/collections/{collection_id}/videos",
        files=[("files", ("one.mp4", Path(tiny_clip[0]).read_bytes(), "video/mp4"))],
    ).json()["uploaded"][0]
    wait_job(client, uploaded["id"], uploaded["proxy_job_id"])
    assert client.delete(f"/api/projects/{uploaded['id']}").status_code == 200
    assert client.get(f"/api/collections/{collection_id}").json()["videos"] == []


def test_deletion_refuses_active_video_jobs(client, tiny_clip, workspace, monkeypatch):
    collection_id = client.post("/api/collections", json={"name": "Group"}).json()["id"]
    uploaded = client.post(
        f"/api/collections/{collection_id}/videos",
        files=[("files", ("one.mp4", Path(tiny_clip[0]).read_bytes(), "video/mp4"))],
    ).json()["uploaded"][0]
    wait_job(client, uploaded["id"], uploaded["proxy_job_id"])
    monkeypatch.setattr(get_job_manager(), "snapshot", lambda _: [{"status": "running"}])
    assert client.delete(f"/api/collections/{collection_id}").status_code == 409
    assert workspace.project_dir(uploaded["id"]).is_dir()
    assert client.get(f"/api/collections/{collection_id}").status_code == 200
