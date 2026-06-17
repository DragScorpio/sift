"""Fetch the public Loghub HDFS dataset and build a small, completely-labeled slice.

The full ``HDFS_v1.zip`` (178 MB compressed; 1.58 GB / 11.2M lines uncompressed) ships
``preprocessed/anomaly_label.csv`` — block-level Normal/Anomaly ground truth. We do NOT extract the giant
log; we stream it straight from the zip and write a slice containing every line of the first ``--blocks``
distinct block ids, plus the matching label subset. That yields a self-contained labeled slice with whole
(non-truncated) blocks, which is what the anomaly eval needs.

Usage::

    python eval/datasets/download_hdfs.py                 # full zip -> 10k-block labeled slice
    python eval/datasets/download_hdfs.py --blocks 20000  # bigger slice
    python eval/datasets/download_hdfs.py --full          # also extract the entire HDFS.log
    python eval/datasets/download_hdfs.py --sample        # just the tiny HDFS_2k.log from GitHub (no labels)

Nothing here is committed; ``data/`` is gitignored. License: Loghub datasets are free for research/academic
use; cite https://github.com/logpai/loghub. See ``data/README.md``.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

ZENODO_URL = "https://zenodo.org/records/8196385/files/HDFS_v1.zip?download=1"
SAMPLE_URL = "https://raw.githubusercontent.com/logpai/loghub/master/HDFS/HDFS_2k.log"
LOG_MEMBER = "HDFS.log"
LABEL_MEMBER = "preprocessed/anomaly_label.csv"
_BLOCK = re.compile(r"blk_-?\d+")


def _download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"[skip] {dest} already present ({dest.stat().st_size:,} bytes)")
        return
    print(f"[get ] {url}\n       -> {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with (
        urllib.request.urlopen(url) as resp,
        open(dest, "wb") as out,
    ):  # noqa: S310 (public dataset)
        total = int(resp.headers.get("Content-Length", 0))
        read = 0
        while chunk := resp.read(1 << 20):
            out.write(chunk)
            read += len(chunk)
            if total:
                pct = read * 100 // total
                print(f"\r       {read:,} / {total:,} bytes ({pct}%)", end="", flush=True)
        print()


def _first_blocks(zf: zipfile.ZipFile, k: int) -> list[str]:
    """First ``k`` distinct block ids by appearance (early-terminating stream)."""
    seen: dict[str, None] = {}
    with zf.open(LOG_MEMBER) as fh:
        for line in io.TextIOWrapper(fh, encoding="utf-8", errors="replace"):
            m = _BLOCK.search(line)
            if m and m.group(0) not in seen:
                seen[m.group(0)] = None
                if len(seen) >= k:
                    break
    return list(seen)


def _write_slice(zf: zipfile.ZipFile, blocks: set[str], out_log: Path) -> int:
    """Write every line whose first block id is in ``blocks`` (full pass over the log)."""
    written = 0
    with zf.open(LOG_MEMBER) as fh, open(out_log, "w", encoding="utf-8") as out:
        for line in io.TextIOWrapper(fh, encoding="utf-8", errors="replace"):
            m = _BLOCK.search(line)
            if m and m.group(0) in blocks:
                out.write(line)
                written += 1
                if written % 100_000 == 0:
                    print(f"\r       wrote {written:,} lines", end="", flush=True)
    print(f"\r       wrote {written:,} lines")
    return written


def _load_labels_from_zip(zf: zipfile.ZipFile) -> dict[str, str]:
    with zf.open(LABEL_MEMBER) as fh:
        reader = csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))
        next(reader, None)  # header
        return {row[0].strip(): row[1].strip() for row in reader if len(row) >= 2}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch/slice the Loghub HDFS dataset")
    p.add_argument("--out-dir", default="data")
    p.add_argument("--blocks", type=int, default=10000, help="distinct blocks in the slice")
    p.add_argument("--url", default=ZENODO_URL)
    p.add_argument("--zip-name", default="HDFS_v1.zip")
    p.add_argument("--full", action="store_true", help="also extract the entire HDFS.log")
    p.add_argument(
        "--sample", action="store_true", help="only fetch the tiny HDFS_2k.log (no labels)"
    )
    args = p.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.sample:
        dest = out_dir / "HDFS_2k.log"
        _download(SAMPLE_URL, dest)
        print(f"\nsample log : {dest}  (no anomaly labels — use the full dataset for the eval)")
        return 0

    zip_path = out_dir / args.zip_name
    _download(args.url, zip_path)

    with zipfile.ZipFile(zip_path) as zf:
        labels_path = out_dir / "anomaly_label.csv"
        print(f"[xtr ] {LABEL_MEMBER} -> {labels_path}")
        labels_path.write_bytes(zf.read(LABEL_MEMBER))
        all_labels = _load_labels_from_zip(zf)

        if args.full:
            full_log = out_dir / "HDFS.log"
            print(f"[xtr ] {LOG_MEMBER} -> {full_log} (this is ~1.58 GB)")
            with zf.open(LOG_MEMBER) as fh, open(full_log, "wb") as out:
                while chunk := fh.read(1 << 20):
                    out.write(chunk)

        print(f"[slice] selecting first {args.blocks:,} distinct blocks ...")
        blocks = _first_blocks(zf, args.blocks)
        block_set = set(blocks)
        slice_log = out_dir / "HDFS_slice.log"
        print(f"[slice] writing lines for those blocks -> {slice_log}")
        lines = _write_slice(zf, block_set, slice_log)

        slice_labels = out_dir / "anomaly_label.slice.csv"
        n_anom = 0
        with open(slice_labels, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["BlockId", "Label"])
            for b in blocks:
                if b in all_labels:
                    w.writerow([b, all_labels[b]])
                    n_anom += all_labels[b].strip().lower() == "anomaly"

    print("\n=== ready ===")
    print(f"slice log     : {slice_log}  ({lines:,} lines)")
    print(f"slice labels  : {slice_labels}  ({len(block_set):,} blocks, {n_anom:,} anomalous)")
    print(f"full labels   : {labels_path}")
    print("\nNext:")
    print(f"  sift ingest {slice_log}")
    print("  sift analyze")
    print(f"  sift eval --labels {slice_labels}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
