"""Convert Stable track CSV files into confidence-filtered COCO box annotations."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any

REQUIRED_COLUMNS = {"point_id", "frame", "x", "y", "w", "h", "confidence", "visible"}


def _number(value: str, column: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{column} must be finite")
    return number


def convert_csv(path: Path, threshold: float = 0.5, uncategorized: str = "uncategorized") -> Path:
    """Validate a Stable track CSV and write a sibling ``<stem>_coco.json``.

    Only visible box samples meeting the confidence threshold are annotated.
    Point-only samples still contribute image records; image dimensions are
    omitted because track CSVs do not contain them. Missing or blank classes
    use ``uncategorized``.

    Raises:
        ValueError: If the threshold, CSV header or any row is invalid.
        OSError: If the source cannot be read or the output cannot be written.
    """
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("confidence threshold must be between 0 and 1")
    if path.suffix.lower() != ".csv":
        raise ValueError("input must be a .csv file")
    annotations: list[dict[str, Any]] = []
    frames: set[int] = set()
    seen: set[tuple[str, int]] = set()
    names: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        try:
            columns = reader.fieldnames or []
            missing = REQUIRED_COLUMNS - set(columns)
            if missing:
                raise ValueError(f"missing track CSV columns: {', '.join(sorted(missing))}")
            if len(columns) != len(set(columns)):
                raise ValueError("duplicate CSV columns")
            for row in reader:
                try:
                    if None in row or any(value is None for value in row.values()):
                        raise ValueError("row does not match the CSV header")
                    point_id = row["point_id"].strip()
                    if not point_id:
                        raise ValueError("point_id must not be empty")
                    frame = int(row["frame"])
                    if frame < 0:
                        raise ValueError("frame must be a non-negative integer")
                    key = (point_id, frame)
                    if key in seen:
                        raise ValueError(f"duplicate point/frame pair: {key}")
                    seen.add(key)
                    confidence = _number(row["confidence"], "confidence")
                    if not 0 <= confidence <= 1:
                        raise ValueError("confidence must be between 0 and 1")
                    visible = row["visible"].strip().lower()
                    if visible not in ("true", "false"):
                        raise ValueError("visible must be True or False")
                    values = {
                        column: _number(row[column], column) if row[column].strip() else None
                        for column in ("x", "y", "w", "h")
                    }
                    x, y, w, h = (values[column] for column in ("x", "y", "w", "h"))
                    if (x is None) != (y is None) or (w is None) != (h is None):
                        raise ValueError("x/y and w/h must be supplied in pairs")
                    if w is not None and h is not None and (w <= 0 or h <= 0):
                        raise ValueError("box width and height must be positive")
                    frames.add(frame)
                    if (
                        visible == "false" or confidence < threshold
                        or x is None or y is None or w is None or h is None
                    ):
                        continue
                    name = row.get("class", "").strip() or uncategorized
                    names.add(name)
                    annotations.append({
                        "id": len(annotations) + 1,
                        "image_id": frame + 1,
                        "category_id": name,
                        "bbox": [x - w / 2, y - h / 2, w, h],
                        "area": w * h,
                        "iscrowd": 0,
                        "segmentation": [],
                        "track_id": point_id,
                        "confidence": confidence,
                    })
                except ValueError as exc:
                    raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
        except csv.Error as exc:
            raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc

    category_ids = {name: index + 1 for index, name in enumerate(sorted(names))}
    for annotation in annotations:
        annotation["category_id"] = category_ids[annotation["category_id"]]
    payload = {
        "info": {"source_csv": path.name},
        "licenses": [],
        "images": [
            {"id": frame + 1, "file_name": f"frame_{frame:06d}"}
            for frame in sorted(frames)
        ],
        "annotations": annotations,
        "categories": [
            {"id": category_id, "name": name, "supercategory": ""}
            for name, category_id in category_ids.items()
        ],
    }
    output = path.with_name(f"{path.stem}_coco.json")
    text = json.dumps(payload, indent=2, allow_nan=False)
    output.write_text(text + "\n", encoding="utf-8")
    return output


def main(argv: list[str] | None = None) -> int:
    """Convert one CSV or all immediate CSV children of a directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Track CSV file or directory of CSV files")
    parser.add_argument(
        "--threshold", type=float, default=0.5,
        help="Minimum annotation confidence, inclusive (default: 0.5)",
    )
    parser.add_argument(
        "--uncategorized", default="uncategorized", metavar="CLASS",
        help="Class for missing or blank class values (default: uncategorized)",
    )
    args = parser.parse_args(argv)
    if not math.isfinite(args.threshold) or not 0 <= args.threshold <= 1:
        parser.error("--threshold must be between 0 and 1")
    try:
        paths = (
            sorted(p for p in args.path.iterdir() if p.is_file() and p.suffix.lower() == ".csv")
            if args.path.is_dir() else [args.path]
        )
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not paths:
        print(f"Error: no CSV files found in {args.path}", file=sys.stderr)
        return 1
    failed = False
    for path in paths:
        try:
            output = convert_csv(path, args.threshold, args.uncategorized)
        except (OSError, ValueError, UnicodeError) as exc:
            print(f"Error converting {path}: {exc}", file=sys.stderr)
            failed = True
        else:
            print(f"{path} -> {output}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
