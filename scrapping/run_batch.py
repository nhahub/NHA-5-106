"""Incremental scrape. Start date comes from Snowflake: max(insp_date) already loaded.
Scrapes from that date to yesterday, only if >= 21 days passed.

Output: datasets/incoming/*.csv  (one file per Snowflake stage table, with source_year)
Nothing is stored in GitHub: Snowflake (bronze) is the history.
"""
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import snowflake.connector

ROOT = Path(__file__).resolve().parent.parent
INCOMING = ROOT / "datasets" / "incoming"
WORK = ROOT / "work"
FMT = "%d.%m.%Y"
MIN_DAYS = 21


def set_output(key, value):
    print(f"{key}={value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"{key}={value}\n")


def run(script, env_extra):
    env = {**os.environ, **env_extra}
    subprocess.run([sys.executable, f"scrapping/{script}"], cwd=ROOT, env=env, check=True)


def last_loaded_date():
    conn = snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        private_key_file=os.environ["SNOWFLAKE_KEY_PATH"],
        warehouse="MY_WH",
        database="VESSEL_DETENTION",
    )
    try:
        cur = conn.cursor()
        cur.execute("select max(insp_date) from SILVER.SILVER_TOKYO_MOU_INSPECTIONS")
        return cur.fetchone()[0]
    finally:
        conn.close()


last = last_loaded_date()
print("Last inspection date in Snowflake:", last)
# start AT the last loaded day (not +1): overlap is safe, bronze/silver dedupe it
frm = last
till = date.today() - timedelta(days=1)
force = os.environ.get("FORCE") == "true"

if (till - last).days < MIN_DAYS and not force:
    print(f"Only {(till - last).days} days since {last}; need {MIN_DAYS}. Skipping.")
    set_output("has_new", "false")
    sys.exit(0)

print(f"Scraping {frm:{FMT}} -> {till:{FMT}}")
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir()

# 1) inspections list, then 2) per-inspection details (ships/companies/certs/deficiencies)
dates = {"FROM_DATE": f"{frm:{FMT}}", "TILL_DATE": f"{till:{FMT}}", "OUT_DIR": str(WORK / "insp")}
run("extract_inspection_data.py", dates)
run("extract_ships_data.py", dates)

# 3) detentions: month by month, one run per calendar year in the range
months = {}
d = date(frm.year, frm.month, 1)
while d <= till:
    months.setdefault(d.year, []).append(d.month)
    d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
for year, ms in months.items():
    run("extract_derention_list.py", {"DET_YEAR": str(year), "DET_MONTHS": ",".join(map(str, ms)),
                                       "DET_OUT_DIR": str(WORK / "det")})

# 4) standardize file names (same as datasets/23_26) + add source_year
shutil.rmtree(INCOMING, ignore_errors=True)
INCOMING.mkdir(parents=True)
src_year = str(till.year)


def save(name, files):
    dfs = [pd.read_csv(f, dtype=str) for f in files if Path(f).exists()]
    if not dfs:
        print(f"[!] no data for {name}")
        return
    df = pd.concat(dfs, ignore_index=True)
    df.insert(0, "source_year", src_year)
    df.to_csv(INCOMING / f"{name}.csv", index=False, encoding="utf-8-sig")
    print(f"{name}: {len(df)} rows")


insp = WORK / "insp"
save("tokyo_mou_inspections", sorted(insp.glob("tokyo_mou_inspections_*.csv")))
for n in ["inspection_details", "ship_details", "company_details", "certificates", "deficiencies"]:
    save(n, [insp / f"{n}.csv"])
det = WORK / "det"
save("detentions", [det / f"detentions_{y}.csv" for y in months])
save("detention_deficiencies", [det / f"detention_deficiencies_{y}.csv" for y in months])

set_output("has_new", "true")
