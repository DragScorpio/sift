# Data

This folder holds raw and downloaded datasets. **Nothing here is committed** except this README
(see `.gitignore`). Scripts under `eval/datasets/` fetch the data on demand.

## Source

[Loghub](https://github.com/logpai/loghub) — public research log datasets. Start with **HDFS**, which
ships `anomaly_label.csv` (block-level ground truth), so the anomaly eval is quantitative from day one.

Respect each dataset's upstream license; document the specific dataset and license here when added.

## Clean-room rule

Public datasets only. No work data, ever.
