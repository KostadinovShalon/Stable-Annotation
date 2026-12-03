"""Multi-video projects preserve the existing video workspace API."""

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.responses import Response
from fastapi.testclient import TestClient

from stable.server.app import create_app
from stable.server.jobs import get_job_manager
from stable.server.routes import collections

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
    second_batch = client.post(
        f"/api/collections/{collection_id}/videos",
        files=[("files", ("three.mp4", data, "video/mp4"))],
    )
    assert second_batch.status_code == 200
    assert second_batch.json()["errors"] == []
    result["uploaded"].extend(second_batch.json()["uploaded"])
    assert len(result["uploaded"]) == 3
    ids = [row["id"] for row in result["uploaded"]]
    for row in result["uploaded"]:
        wait_job(client, row["id"], row["proxy_job_id"])
    listed = client.get(f"/api/collections/{collection_id}").json()
    assert [video["id"] for video in listed["videos"]] == ids
    stats = {row["id"]: row["tracking_stats"] for row in client.get("/api/projects").json()}
    assert all(stats[id] == {"tracked": 0, "total": 0} for id in ids)

    for format, extension in (("coco", "json"), ("json", "json"), ("csv", "csv")):
        exported = client.get(f"/api/collections/{collection_id}/export?format={format}")
        assert exported.status_code == 200
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            assert set(archive.namelist()) == {
                f"one.{extension}", f"two.{extension}", f"three.{extension}"
            }
            if format == "coco":
                first = json.loads(archive.read("one.json"))
                assert first["info"]["video_file_name"] == "one.mp4"

    assert client.delete(f"/api/collections/{collection_id}").status_code == 200
    assert all(not workspace.project_dir(id).exists() for id in ids)
    assert workspace.project_dir(standalone["id"]).exists()
    assert client.get("/api/collections").json() == []


@pytest.mark.parametrize(
    ("format", "extension"), [("csv", "csv"), ("json", "json"), ("coco", "json"), ("ae", "txt")]
)
def test_collection_export_disambiguates_names(client, workspace, monkeypatch, format, extension):
    filenames = [
        "one.mp4", "one.mp4", "one_1.mp4", "other.mov", "other.mp4",
        r"C:\dir\clip.mp4", "Cat.mp4", "cat.mp4", "../..", "plain",
    ]
    ids = [str(index) for index in range(len(filenames))]
    monkeypatch.setattr(workspace, "get_collection", lambda _: {"video_ids": ids})
    monkeypatch.setattr(
        workspace, "load_meta", lambda video_id: SimpleNamespace(
            original_filename=filenames[int(video_id)]
        )
    )
    monkeypatch.setattr(
        collections, "export_tracks",
        lambda video_id, _format, _workspace: Response(content=video_id),
    )

    response = client.get(f"/api/collections/example/export?format={format}")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = [f"{stem}.{extension}" for stem in (
            "one_2", "one_3", "one_1", "other_1", "other_2", "clip",
            "Cat_1", "cat_2", "video", "plain",
        )]
        assert archive.namelist() == names
        assert [archive.read(name).decode() for name in names] == ids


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


def test_local_path_import_and_delete_preserve_original(workspace, tiny_clip):
    clip = Path(tiny_clip[0]).resolve()
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 1234)) as local:
        collection_id = local.post("/api/collections", json={"name": "Local"}).json()["id"]
        response = local.post(
            f"/api/collections/{collection_id}/local-videos", json={"path": str(clip)}
        )
        assert response.status_code == 200, response.text
        video = response.json()
        project = workspace.load_project(video["id"])
        assert project.video.path == str(clip)
        assert not workspace.video_dir(video["id"]).exists()
        assert workspace.get_video_source(video["id"]).frame_count == tiny_clip[1].frame_count
        assert local.get(f"/api/collections/{collection_id}").json()["video_ids"] == [video["id"]]
        assert any(p["id"] == video["id"] for p in local.get("/api/projects").json())
        wait_job(local, video["id"], video["proxy_job_id"])
        assert local.delete(f"/api/collections/{collection_id}").status_code == 200
        assert clip.is_file()
        assert not workspace.project_dir(video["id"]).exists()


def test_local_path_import_rejects_bad_paths(workspace, tiny_clip, tmp_path):
    bad_video = tmp_path / "bad.mp4"
    bad_video.write_bytes(b"not video")
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 1234)) as local:
        collection_id = local.post("/api/collections", json={"name": "Local"}).json()["id"]
        url = f"/api/collections/{collection_id}/local-videos"
        for path in ("relative.mp4", str(tmp_path / "missing.mp4"), str(tmp_path), str(bad_video)):
            response = local.post(url, json={"path": path})
            assert response.status_code == 400, response.text
        assert local.get(f"/api/collections/{collection_id}").json()["videos"] == []
        assert workspace.list_projects() == []
        assert list(workspace.root.iterdir()) == [workspace.root / "collections.json"]


def test_local_path_import_from_remote_browser(workspace, tiny_clip):
    with TestClient(
        create_app(), base_url="http://192.0.2.2", client=("192.0.2.1", 1234)
    ) as remote:
        collection_id = remote.post("/api/collections", json={"name": "Remote"}).json()["id"]
        response = remote.post(
            f"/api/collections/{collection_id}/local-videos", json={"path": str(tiny_clip[0])}
        )
        assert response.status_code == 200, response.text
        video = response.json()
        wait_job(remote, video["id"], video["proxy_job_id"])
        assert workspace.load_project(video["id"]).video.path == str(tiny_clip[0])


def test_scan_directory_lists_candidates_without_importing(client, workspace, tmp_path):
    collection_id = client.post("/api/collections", json={"name": "Scan"}).json()["id"]
    directory = tmp_path / "videos"
    directory.mkdir()
    (directory / "A.MP4").write_bytes(b"not yet validated")
    (directory / "notes.txt").write_text("not a video")
    subdir = directory / "sub"
    subdir.mkdir()
    (subdir / "b.mkv").write_bytes(b"also not yet validated")
    (subdir / "nested.mp4").mkdir()
    url = f"/api/collections/{collection_id}/scan-directory"

    direct = client.post(url, json={"path": str(directory)})
    assert direct.status_code == 200
    assert direct.json() == {"paths": [str(directory / "A.MP4")]}
    recursive = client.post(url, json={"path": str(directory), "recursive": True})
    assert recursive.status_code == 200
    assert recursive.json() == {"paths": [str(directory / "A.MP4"), str(subdir / "b.mkv")]}
    assert workspace.list_projects() == []
    assert client.get(f"/api/collections/{collection_id}").json()["videos"] == []


def test_scan_directory_rejects_bad_paths_and_reports_scan_errors(client, tmp_path, monkeypatch):
    collection_id = client.post("/api/collections", json={"name": "Scan"}).json()["id"]
    url = f"/api/collections/{collection_id}/scan-directory"
    (tmp_path / "file").write_text("not a directory")
    for path in ("relative", str(tmp_path / "missing"), str(tmp_path / "file"), "/invalid\0path"):
        response = client.post(url, json={"path": path})
        assert response.status_code == 400
    response = client.post("/api/collections/missing/scan-directory", json={"path": str(tmp_path)})
    assert response.status_code == 404

    def fail_scan(_path):
        raise PermissionError("access denied")

    monkeypatch.setattr(collections.os, "scandir", fail_scan)
    response = client.post(url, json={"path": str(tmp_path)})
    assert response.status_code == 400
    assert "access denied" in response.json()["detail"]


def test_scan_large_directory_ignores_symlinked_subdirectories(client, tmp_path):
    collection_id = client.post("/api/collections", json={"name": "Scan"}).json()["id"]
    directory = tmp_path / "videos"
    directory.mkdir()
    for index in range(300):
        (directory / f"clip{index:03}.mp4").touch()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "linked.mp4").touch()
    try:
        (directory / "link").symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("directory symlinks are unavailable")
    response = client.post(
        f"/api/collections/{collection_id}/scan-directory",
        json={"path": str(directory), "recursive": True},
    )
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert len(paths) == 300
    assert paths[0] == str(directory / "clip000.mp4")
    assert paths[-1] == str(directory / "clip299.mp4")
