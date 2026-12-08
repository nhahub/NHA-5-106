from pathlib import Path
import pandas as pd

ROOT = Path(r"datasets")
OUT = ROOT / "23_26"
OUT.mkdir(exist_ok=True)

groups = {}
for year_dir in sorted(p for p in ROOT.iterdir() if p.is_dir() and p.name != "combined"):
    for f in year_dir.glob("*.csv"):
        groups.setdefault(f.name, []).append((year_dir.name, f))

for name, items in groups.items():
    dfs = []
    for year, f in items:
        df = pd.read_csv(f, dtype=str) 
        df.insert(0, "source_year", year)
        dfs.append(df)
    pd.concat(dfs, ignore_index=True).to_csv(OUT / name, index=False, encoding="utf-8-sig")
    print(f"{name}: {len(items)} combined files, {sum(len(df) for df in dfs)} rows")