import csv
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ---------------- settings ----------------
BASE = "https://apcis.tmou.org/public/"
URL = BASE + "?action=getinspections"
OUT_DIR = os.environ.get("OUT_DIR", "tokyo_2024_out")
N_SESSIONS = 6          # one worker per session; keep it 6-8 to be gentle on the server
DELAY = 0.2
MAX_PAGES = None        # e.g. 5 for a quick test
RETRIES = 4
HEADLESS = True         # set False if the captcha step fails, to see the page

SEARCH_FILTERS = {
    "imo": "", "callsign": "", "name": "", "compimo": "", "compname": "",
    "From": os.environ.get("FROM_DATE", "01.01.2024"), "Till": os.environ.get("TILL_DATE", "31.12.2024"),
    "authority": "0", "flag": "0", "class": "0", "ro": "0", "type": "0",
    "result": "0", "insptype": "-1",
    "sort1": "0", "sort2": "DESC", "sort3": "0", "sort4": "DESC",
}

COLS = ["inspection_id", "type", "date", "place", "flag_code", "imo", "ship_name",
        "callsign", "mmsi", "flag", "deficiencies", "detention", "risk_profile", "page"]

os.makedirs(OUT_DIR, exist_ok=True)
RAW_CSV = os.path.join(OUT_DIR, "raw_rows.csv")
DONE_TXT = os.path.join(OUT_DIR, "done_pages.txt")
STATE_JSON = os.path.join(OUT_DIR, "state.json")
FINAL_CSV = os.path.join(OUT_DIR, "tokyo_mou_inspections_2024.csv")


class SessionExpired(Exception):
    pass


form_nopage = dict(SEARCH_FILTERS)
print("Active filters:", {k: v for k, v in form_nopage.items() if v not in ("", "0", "-1")})

# resume safety: filters must match the previous run in this folder
if os.path.exists(STATE_JSON):
    with open(STATE_JSON, encoding="utf-8") as f:
        old = json.load(f)
    if old != form_nopage:
        raise SystemExit(f"Filters differ from the previous run in '{OUT_DIR}'. "
                         f"Change OUT_DIR or delete that folder.")
else:
    with open(STATE_JSON, "w", encoding="utf-8") as f:
        json.dump(form_nopage, f, indent=2)


# ---------------- 1) browser: one captcha-solved session per worker ----------------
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


sessions = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=HEADLESS)
    for i in range(N_SESSIONS):
        ctx = browser.new_context()          # separate cookies = separate PHPSESSID
        page = ctx.new_page()
        solve_captcha(page)
        sessions.append({
            "cookies": {c["name"]: c["value"] for c in ctx.cookies()},
            "ua": page.evaluate("navigator.userAgent"),
        })
        ctx.close()
        print(f"[+] session {i + 1}/{N_SESSIONS} ready")
    browser.close()


# ---------------- 2) requests ----------------
def make_session(info):
    s = requests.Session()
    s.cookies.update(info["cookies"])
    s.headers.update({
        "User-Agent": info["ua"],
        "X-Requested-With": "XMLHttpRequest",
        "Origin": "https://apcis.tmou.org",
        "Referer": BASE,
    })
    return s


def fetch(sess, n):
    r = sess.post(URL, data={**form_nopage, "Page": n}, timeout=40)
    if "window.location.reload" in r.text or "onclick_login" in r.text:
        raise SessionExpired()
    r.raise_for_status()
    return r.text


def parse(html, page_no):
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for tr in soup.select("tr[onclick*=onclick_shipinsp]"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 11:
            continue
        txt = lambda td: td.get_text(" ", strip=True)

        type_img = tds[0].find("img")
        hidden = tds[0].find("input")
        place_img = tds[2].find("img")
        flag_code = ""
        if place_img is not None and place_img.get("src"):
            flag_code = os.path.splitext(os.path.basename(place_img["src"]))[0]

        rows.append({
            "inspection_id": hidden.get("value", "") if hidden else "",
            "type": type_img.get("title", "") if type_img else "",
            "date": txt(tds[1]),
            "place": txt(tds[2]),
            "flag_code": flag_code,
            "imo": txt(tds[3]),
            "ship_name": txt(tds[4]),
            "callsign": txt(tds[5]),
            "mmsi": txt(tds[6]),
            "flag": txt(tds[7]),
            "deficiencies": txt(tds[8]),
            "detention": txt(tds[9]),
            "risk_profile": txt(tds[10]),
            "page": page_no,
        })
    return rows


# ---------------- 3) total pages + resume state ----------------
try:
    first_html = fetch(make_session(sessions[0]), 1)
except SessionExpired:
    raise SystemExit("Session rejected on the first request. Check the captcha step (try HEADLESS = False).")

m = re.search(r"on (\d+) page", first_html)
total = int(m.group(1)) if m else 1
found = re.search(r"Found (\d+) elements", first_html)
print(f"[+] Found {found.group(1) if found else '?'} elements on {total} pages")
if MAX_PAGES:
    total = min(total, MAX_PAGES)

done = set()
if os.path.exists(DONE_TXT):
    with open(DONE_TXT) as f:
        done = {int(x) for x in f.read().split() if x.strip().isdigit()}
todo = [n for n in range(1, total + 1) if n not in done]
print(f"[+] Completed: {len(done)} | Remaining: {len(todo)}")

new_file = not os.path.exists(RAW_CSV)
raw_f = open(RAW_CSV, "a", newline="", encoding="utf-8-sig")
writer = csv.DictWriter(raw_f, fieldnames=COLS)
if new_file:
    writer.writeheader()
done_f = open(DONE_TXT, "a")

lock = threading.Lock()
stop = threading.Event()
failed = []
counter = {"n": 0}
t0 = time.time()


# ---------------- 4) one worker per session ----------------
def worker(idx, my_pages):
    sess = make_session(sessions[idx])
    for n in my_pages:
        if stop.is_set():
            return
        rows = None
        for attempt in range(RETRIES):
            try:
                html = first_html if n == 1 else fetch(sess, n)
                rows = parse(html, n)
                if not rows:
                    raise ValueError("empty page")
                break
            except SessionExpired:
                print(f"[session {idx}] expired, this worker stops")
                return
            except Exception:
                rows = None
                time.sleep(1 + attempt)
        if not rows:
            failed.append(n)
            continue

        with lock:
            writer.writerows(rows)
            raw_f.flush()
            done_f.write(f"{n}\n")
            done_f.flush()
            counter["n"] += 1
            c = counter["n"]
            if c % 20 == 0 or c == len(todo):
                el = time.time() - t0
                eta = el / c * (len(todo) - c)
                print(f"{c}/{len(todo)} pages | {el/60:.1f} min | ETA {eta/60:.1f} min")
        time.sleep(DELAY)


chunks = [todo[i::N_SESSIONS] for i in range(N_SESSIONS)]
try:
    with ThreadPoolExecutor(max_workers=N_SESSIONS) as ex:
        futures = [ex.submit(worker, i, chunks[i]) for i in range(N_SESSIONS)]
        for fu in futures:
            fu.result()
except KeyboardInterrupt:
    stop.set()
    print("Interrupted. Progress is saved, run again to resume.")
finally:
    raw_f.close()
    done_f.close()

# ---------------- 5) dedup + final output ----------------
if os.path.exists(RAW_CSV) and os.path.getsize(RAW_CSV) > 0:
    df = pd.read_csv(RAW_CSV, dtype=str, keep_default_na=False)
    before = len(df)
    if df["inspection_id"].ne("").any():
        df = df.drop_duplicates(subset="inspection_id")
    else:
        df = df.drop_duplicates()
    df = df.sort_values("page", key=lambda s: s.astype(int)).reset_index(drop=True)
    df.to_csv(FINAL_CSV, index=False, encoding="utf-8-sig")
    print(f"[OK] Saved {len(df)} rows (removed {before - len(df)} duplicates) -> {FINAL_CSV}")

with open(DONE_TXT) as f:
    done_now = {int(x) for x in f.read().split() if x.strip().isdigit()}
missing = sorted(set(range(1, total + 1)) - done_now)
if missing:
    print(f"[!] Missing pages: {len(missing)} (e.g. {missing[:10]}). Run again to resume.")
else:
    print("[OK] All pages downloaded.")