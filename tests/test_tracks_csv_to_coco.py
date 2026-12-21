"""Tests for the standalone track CSV converter."""

import csv
import json

import pytest

from scripts.tracks_csv_to_coco import convert_csv, main

HEADER = ["point_id", "frame", "x", "y", "w", "h", "confidence", "visible", "class"]


def write_csv(path, rows, header=HEADER):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    return path


@pytest.mark.parametrize("with_class", [True, False])
def test_conversion_filters_boxes_and_preserves_confidence(tmp_path, with_class):
    rows = [
        ["p1", 0, 20, 30, 10, 8, 0.5, True, 'person, "walking"'],
        ["p2", 0, 50, 60, 6, 4, 0.9, True, ""],
        ["p1", 1, 21, 31, 10, 8, 0.49, True, "person"],
        ["p1", 2, 22, 32, 10, 8, 0.99, False, "person"],
        ["p3", 3, 10, 10, "", "", 1, True, "point only"],
        ["p1", 4, "", "", "", "", 0, False, ""],
    ]
    path = write_csv(
        tmp_path / "track.csv",
        rows if with_class else [row[:-1] for row in rows],
        HEADER if with_class else HEADER[:-1],
    )
    output = convert_csv(path)
    assert output.name == "track_coco.json"
    payload = json.loads(output.read_text())
    annotations = payload["annotations"]
    assert len(annotations) == 2
    assert [a["confidence"] for a in annotations] == [0.5, 0.9]
    assert annotations[0]["bbox"] == [15, 26, 10, 8]
    assert annotations[0]["area"] == 80
    names = {c["id"]: c["name"] for c in payload["categories"]}
    assert names[annotations[0]["category_id"]] == (
        'person, "walking"' if with_class else "uncategorized"
    )
    assert names[annotations[1]["category_id"]] == "uncategorized"
    assert [image["id"] for image in payload["images"]] == [1, 2, 3, 4, 5]
    assert all("width" not in image and "height" not in image for image in payload["images"])
    assert all(a["image_id"] == 1 for a in annotations)
    assert len(json.loads(convert_csv(path, 0.9).read_text())["annotations"]) == 1


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("confidence", "nan"), ("confidence", "1.1"), ("frame", "-1"),
        ("frame", "1.5"), ("point_id", ""), ("w", "-1"), ("h", ""),
        ("visible", "maybe"), ("x", "invalid"),
    ],
)
def test_invalid_rows_do_not_write_output(tmp_path, column, value):
    row = dict(zip(HEADER, ["p1", 0, 20, 30, 10, 8, 0.9, True, ""], strict=True))
    row[column] = value
    path = write_csv(tmp_path / "bad.csv", [row.values()])
    with pytest.raises(ValueError, match="CSV line 2"):
        convert_csv(path)
    assert not (tmp_path / "bad_coco.json").exists()


def test_directory_converts_valid_files_and_reports_invalid_csv(tmp_path, capsys):
    valid = write_csv(tmp_path / "valid.csv", [["p1", 0, 20, 30, 10, 8, 0.6, True, "car"]])
    write_csv(tmp_path / "old.CSV", [["p1", 0, 20, 30, 10, 8, 0.7, True]], HEADER[:-1])
    (tmp_path / "unrelated.csv").write_text("frame,x,y\n0,1,2\n")
    assert main([str(tmp_path), "--threshold", "0.65"]) == 1
    assert json.loads(valid.with_name("valid_coco.json").read_text())["annotations"] == []
    assert len(json.loads((tmp_path / "old_coco.json").read_text())["annotations"]) == 1
    assert not (tmp_path / "unrelated_coco.json").exists()
    assert "missing track CSV columns" in capsys.readouterr().err


def test_duplicate_samples_are_rejected(tmp_path):
    row = ["p1", 0, 20, 30, 10, 8, 0.9, True, "car"]
    path = write_csv(tmp_path / "duplicate.csv", [row, row])
    with pytest.raises(ValueError, match="duplicate point/frame"):
        convert_csv(path)


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("with_class", [False, True])
def test_cli_custom_uncategorized_class(tmp_path, directory, with_class):
    rows = [
        ["p1", 0, 20, 30, 10, 8, 0.9, True, ""],
        ["p2", 0, 20, 30, 10, 8, 0.9, True, "car"],
    ]
    path = write_csv(
        tmp_path / "track.csv",
        rows if with_class else [row[:-1] for row in rows],
        HEADER if with_class else HEADER[:-1],
    )
    assert main([str(tmp_path if directory else path), "--uncategorized", "unknown"]) == 0
    payload = json.loads((tmp_path / "track_coco.json").read_text())
    names = {category["id"]: category["name"] for category in payload["categories"]}
    assert [names[a["category_id"]] for a in payload["annotations"]] == [
        "unknown", "car" if with_class else "unknown",
    ]


def test_cli_rejects_missing_inputs_and_invalid_thresholds(tmp_path, capsys):
    assert main([str(tmp_path / "missing.csv")]) == 1
    assert main([str(tmp_path)]) == 1
    assert "Error" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:
        main([str(tmp_path), "--threshold", "nan"])
    assert exc.value.code == 2
