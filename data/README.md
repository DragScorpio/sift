# Data

This folder holds raw and downloaded datasets. **Nothing here is committed** except this README
(see `.gitignore`). Scripts under `eval/datasets/` fetch the data on demand.

## Source

[Loghub](https://github.com/logpai/loghub) — public research log datasets. v0.1 uses **HDFS_v1**, which
ships `preprocessed/anomaly_label.csv` (block-level Normal/Anomaly ground truth), so the anomaly eval is
quantitative from day one.

- **Dataset:** HDFS_v1 (Hadoop Distributed File System logs, 38.7 h, 11,175,629 lines, 575,061 blocks).
- **Download:** `HDFS_v1.zip` (~178 MB compressed; 1.58 GB log uncompressed) from Zenodo record
  [`8196385`](https://zenodo.org/records/8196385).
- **License / citation:** Loghub datasets are released for research and academic use. Cite the loghub
  repository (https://github.com/logpai/loghub) and the loghub paper
  (S. He, J. Zhu, P. He, M. R. Lyu, *Loghub: A Large Collection of System Log Datasets for AI-driven Log
  Analytics*, ISSRE 2023). The HDFS dataset originates from Xu et al., *Detecting Large-Scale System
  Problems by Mining Console Logs*, SOSP 2009.

## How to fetch

```bash
python eval/datasets/download_hdfs.py            # build a 10k-block labeled slice (default)
python eval/datasets/download_hdfs.py --blocks 20000
python eval/datasets/download_hdfs.py --full     # also extract the entire HDFS.log
python eval/datasets/download_hdfs.py --sample   # just the tiny HDFS_2k.log (no labels)
```

The default run produces, under `data/`:

- `HDFS_v1.zip` — the downloaded archive (kept so re-slicing is offline).
- `HDFS_slice.log` — every line of the first N distinct blocks (whole, non-truncated blocks).
- `anomaly_label.slice.csv` — labels for exactly those blocks.
- `anomaly_label.csv` — the full label file.

The slice is what `sift ingest` / `sift eval` use, so the quantitative eval runs in seconds without
touching the 1.58 GB log.

## Clean-room rule

Public datasets only. No work data, ever. Sift's own Drain miner is used for template mining; the
`preprocessed/*` artifacts shipped inside the zip (Loghub's own parser output) are intentionally NOT used,
except that `drain3` may serve as a comparison baseline in the v0.2 eval.
