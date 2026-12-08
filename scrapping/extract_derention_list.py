# pip install playwright requests lxml beautifulsoup4 pandas
# playwright install chromium
import os
import re
import time

import pandas as pd
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ---------------- settings ----------------
YEAR = int(os.environ.get("DET_YEAR", 2026))
MONTHS = [int(m) for m in os.environ["DET_MONTHS"].split(",")] if os.environ.get("DET_MONTHS") else range(1, 13)
BASE = "https://apcis.tmou.org/public/"
URL = "https://apcis.tmou.org/isss/public_apcis.php?Mode=DetList"
OUT_DIR = os.environ.get("DET_OUT_DIR", "tokyo_detentions_out")
HEADLESS = True
DELAY = 1.0
RETRIES = 3

os.makedirs(os.path.join(OUT_DIR, "raw_html"), exist_ok=True)
OUT_MAIN = os.path.join(OUT_DIR, f"detentions_{YEAR}.csv")
OUT_DEF = os.path.join(OUT_DIR, f"detention_deficiencies_{YEAR}.csv")

COLMAP = {
    "imo_no": "imo", "ship_name": "ship_name", "ship_flag": "flag",
    "year_of_build": "year_of_build", "gross_tonnage": "gross_tonnage",
    "ship_type": "ship_type", "classification_society": "class_society",
    "related_ros": "related_ros", "company": "company",
    "place_of_detention": "place_of_detention",
    "date_of_detention": "date_of_detention", "date_of_release": "date_of_release",
    "nature_of_deficiencies": "deficiencies_raw",
}


class SessionExpired(Exception):
    pass


# ---------------- 1) captcha ----------------
def solve_captcha(page):
    page.goto(BASE, wait_until="domcontentloaded")
    span = page.locator("span:has-text('=')").first
    if span.count() > 0 and span.is_visible():
        raw_text = span.inner_text().strip()
        m = re.search(r"(\d+)\s*([\+\-\*])\s*(\d+)", raw_text)
        if not m:
            raise RuntimeError(f"Could not parse captcha: {raw_text}")
        n1, op, n2 = int(m.group(1)), m.group(2), int(m.group(3))
        ans = n1 + n2 if op == "+" else n1 - n2 if op == "-" else n1 * n2
        page.fill("input[name='captcha']", str(ans))
        page.click("button:has-text('Send'), input[value='Send'], button[onclick*='onclick_login']")
        page.wait_for_selector("span:has-text('=')", state="detached", timeout=15000)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=HEADLESS)
    ctx = browser.new_context()
    page = ctx.new_page()
    solve_captcha(page)
    cookies = {c["name"]: c["value"] for c in ctx.cookies()}
    ua = page.evaluate("navigator.userAgent")
    browser.close()
print("[+] captcha solved, PHPSESSID:", cookies.get("PHPSESSID", "?")[:6])

sess = requests.Session()
sess.cookies.update(cookies)
sess.headers.update({
    "User-Agent": ua,
    "Origin": "https://apcis.tmou.org",
    "Referer": URL,
})


# ---------------- 2) fetch + parse ----------------
def norm(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def fetch(month):
    data = {"Mode": "DetList", "MOU": "TMOU", "Auth": "", "Src": "online",
            "Type": "Auth", "Month": str(month), "Year": str(YEAR), "SaveFile": ""}
    r = sess.post(URL, data=data, timeout=60)
    r.raise_for_status()
    text = r.text
    with open(os.path.join(OUT_DIR, "raw_html", f"{YEAR}_{month:02d}.html"), "w", encoding="utf-8") as f:
        f.write(text)
    if "onclick_login" in text or "window.location.reload" in text:
        raise SessionExpired()
    return text


def parse(html, month):
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for t in soup.find_all("table"):
        if t.find("table"):
            continue
        trs = t.find_all("tr")
        header, start = None, 0
        for i, tr in enumerate(trs):
            cells = [norm(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if "imo_no" in cells:
                header, start = cells, i + 1
                break
        if header is None:
            continue
        for tr in trs[start:]:
            tds = tr.find_all(["td", "th"], recursive=False)
            if len(tds) < len(header) - 1:
                continue
            d = {"month": month}
            for h, td in zip(header, tds):
                if h in COLMAP:
                    if h == "nature_of_deficiencies":
                        d[COLMAP[h]] = td.get_text("\n", strip=True)
                    else:
                        d[COLMAP[h]] = td.get_text(" ", strip=True)
            if d.get("imo"):
                rows.append(d)
    return rows


# ---------------- 3) run over months ----------------
all_rows = []
for month in MONTHS:
    rows = None
    for attempt in range(RETRIES):
        try:
            html = fetch(month)
            rows = parse(html, month)
            break
        except SessionExpired:
            raise SystemExit("Session rejected. Try HEADLESS = False or run again.")
        except Exception as e:
            print(f"  month {month} attempt {attempt + 1} failed: {e!r}")
            time.sleep(2 + attempt)
    if rows is None:
        print(f"[!] month {month}: failed, see raw_html folder")
        continue
    print(f"[+] {YEAR}-{month:02d}: {len(rows)} detentions")
    all_rows.extend(rows)
    time.sleep(DELAY)

if not all_rows:
    raise SystemExit("No rows parsed. Open one file in raw_html and check the table headers.")

df = pd.DataFrame(all_rows)
df["det_date"] = pd.to_datetime(df["date_of_detention"], format="%d.%m.%Y", errors="coerce")
df["rel_date"] = pd.to_datetime(df["date_of_release"], format="%d.%m.%Y", errors="coerce")
df["detention_days"] = (df["rel_date"] - df["det_date"]).dt.days
df["detention_id"] = (df["imo"].astype(str) + "_" + df["date_of_detention"].astype(str))
df = df.drop_duplicates("detention_id")

# ---------------- 4) split deficiencies ----------------
DEF_RE = re.compile(r"(?=\b\d{5}\s*-\s)")
def_rows = []
for _, r in df.iterrows():
    text = " ".join(str(r.get("deficiencies_raw", "")).split())
    for part in DEF_RE.split(text):
        part = part.strip()
        m = re.match(r"(\d{5})\s*-\s*(.*)", part)
        if not m:
            continue
        code, rest = m.group(1), m.group(2)
        ro = ""
        mo = re.search(r"\(([^()]*)\)\s*$", rest)
        if mo:
            ro = mo.group(1)
            rest = rest[:mo.start()].strip()
        def_rows.append({"detention_id": r["detention_id"], "imo": r["imo"],
                         "code": code, "nature": rest, "ro": ro})

main_cols = ["detention_id", "month", "imo", "ship_name", "flag", "year_of_build",
             "gross_tonnage", "ship_type", "class_society", "related_ros", "company",
             "place_of_detention", "date_of_detention", "date_of_release",
             "detention_days", "deficiencies_raw"]
df[[c for c in main_cols if c in df.columns]].to_csv(OUT_MAIN, index=False, encoding="utf-8-sig")
pd.DataFrame(def_rows).to_csv(OUT_DEF, index=False, encoding="utf-8-sig")

print(f"[OK] {len(df)} detentions -> {OUT_MAIN}")
print(f"[OK] {len(def_rows)} deficiencies -> {OUT_DEF}")