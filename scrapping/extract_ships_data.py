# pip install playwright requests lxml beautifulsoup4 pandas
# playwright install chromium
import csv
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
URL = BASE + "?action=getshipinsp"
LIST_URL = BASE + "?action=getinspections"
OUT_DIR = os.environ.get("OUT_DIR", "tokyo_2024_out")
INPUT_CSV = os.path.join(OUT_DIR, "raw_rows.csv")
INITIATOR = "ships"
N_SESSIONS = 10          # one worker per session
DELAY = 0.1
LIMIT = None            # e.g. 100 for a test, None for all
RETRIES = 4
MAX_CONSEC_FAILS = 15   # a worker stops if its session seems dead
HEADLESS = True         # set False to watch the browser if the captcha step fails

# Turn on only if the server rejects UIDs from sessions that never ran the search.
# Each session will then send the same search once before fetching details.
PRIME_SEARCH = False
SEARCH_FILTERS = {
    "imo": "", "callsign": "", "name": "", "compimo": "", "compname": "",
    "From": os.environ.get("FROM_DATE", "01.01.2026"), "Till": os.environ.get("TILL_DATE", "31.12.2026"),
    "authority": "0", "flag": "0", "class": "0", "ro": "0", "type": "0",
    "result": "0", "insptype": "-1",
    "sort1": "0", "sort2": "DESC", "sort3": "0", "sort4": "DESC",
}

INSP_CSV = os.path.join(OUT_DIR, "inspection_details.csv")
SHIP_CSV = os.path.join(OUT_DIR, "ship_details.csv")
COMP_CSV = os.path.join(OUT_DIR, "company_details.csv")
CERT_CSV = os.path.join(OUT_DIR, "certificates.csv")
DEF_CSV = os.path.join(OUT_DIR, "deficiencies.csv")
DONE_TXT = os.path.join(OUT_DIR, "details_done_ids.txt")
FAIL_TXT = os.path.join(OUT_DIR, "details_failed_ids.txt")
SAMPLE_HTML = os.path.join(OUT_DIR, "sample_details.html")

INSP_MAP = {"date": "insp_date", "authority": "authority", "port": "port",
            "type": "insp_type", "detention": "detention"}
SHIP_MAP = {"ship_name": "ship_name", "imo_number": "imo", "mmsi": "mmsi",
            "callsign": "callsign", "classification_society": "class_society",
            "flag": "flag", "type": "ship_type", "date_keel_laid": "keel_laid",
            "deadweight": "deadweight", "tonnage": "tonnage"}
COMP_MAP = {"name": "company_name", "imo_number": "company_imo",
            "residence": "company_residence", "registered": "company_registered",
            "phone": "company_phone", "fax": "company_fax", "email": "company_email"}
CERT_MAP = {"code": "cert_code", "nature": "cert_nature",
            "issuing_authority_ro": "issuing_authority",
            "date_of_issue": "date_of_issue", "date_of_expire": "date_of_expire",
            "surveying_authority_ro": "surveying_authority",
            "date_of_survey": "date_of_survey", "surveyed_port": "surveyed_port"}
DEF_MAP = {"no": "def_no", "code": "def_code", "nature": "def_nature",
           "ground_for_detention": "ground_for_detention"}

INSP_COLS = ["inspection_id"] + list(INSP_MAP.values())
SHIP_COLS = ["inspection_id"] + list(SHIP_MAP.values())
COMP_COLS = ["inspection_id"] + list(COMP_MAP.values())
CERT_COLS = ["inspection_id"] + list(CERT_MAP.values())
DEF_COLS = ["inspection_id"] + list(DEF_MAP.values())

os.makedirs(OUT_DIR, exist_ok=True)


class SessionExpired(Exception):
    pass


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


sessions = []   # list of {"cookies": {...}, "ua": "..."}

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

print("initiator:", INITIATOR)
print("PHPSESSID per session:", [s["cookies"].get("PHPSESSID", "?")[:6] for s in sessions])


# ---------------- 2) requests ----------------
def make_session(info):
    s = requests.Session()
    s.cookies.update(info["cookies"])
    s.headers.update({
        "User-Agent": info["ua"],
        "X-Requested-With": "XMLHttpRequest",
        "Origin": "https://apcis.tmou.org",
        "Referer": BASE + "?action=getinspections",
    })
    return s


def fetch(sess, uid):
    r = sess.post(URL, data={"UID": uid, "initiator": INITIATOR}, timeout=40)
    if "window.location.reload" in r.text or "onclick_login" in r.text:
        raise SessionExpired()
    r.raise_for_status()
    return r.text


def prime(sess):
    r = sess.post(LIST_URL, data={**SEARCH_FILTERS, "Page": 1}, timeout=40)
    if "window.location.reload" in r.text or "onclick_login" in r.text:
        raise SessionExpired()
    r.raise_for_status()


# ---------------- 3) parsing ----------------
def norm(s):
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return s if s else "no"


def parse(html, uid):
    soup = BeautifulSoup(html, "lxml")
    insp = {"inspection_id": uid}
    ship = {"inspection_id": uid}
    comp = {"inspection_id": uid}
    certs, defs = [], []

    for t in soup.find_all("table"):
        if t.find("table"):
            continue
        trs = t.find_all("tr")
        if len(trs) < 2:
            continue
        header = [norm(c.get_text(" ", strip=True)) for c in trs[0].find_all(["th", "td"])]
        hs = set(header)
        rows = []
        for tr in trs[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue

        if {"authority", "port", "detention"} <= hs:
            target, mapping = insp, INSP_MAP
        elif "classification_society" in hs:
            target, mapping = ship, SHIP_MAP
        elif "residence" in hs:
            target, mapping = comp, COMP_MAP
        elif "issuing_authority_ro" in hs:
            for cells in rows:
                d = {"inspection_id": uid}
                for h, v in zip(header, cells):
                    if h in CERT_MAP:
                        d[CERT_MAP[h]] = v
                certs.append(d)
            continue
        elif "ground_for_detention" in hs:
            for cells in rows:
                d = {"inspection_id": uid}
                for h, v in zip(header, cells):
                    if h in DEF_MAP:
                        d[DEF_MAP[h]] = v
                defs.append(d)
            continue
        else:
            continue

        for h, v in zip(header, rows[0]):
            if h in mapping:
                target[mapping[h]] = v

    return insp, ship, comp, certs, defs


# ---------------- 4) resume state ----------------
if not os.path.exists(INPUT_CSV):
    raise SystemExit(f"{INPUT_CSV} not found. Run the list script first.")

ids = pd.read_csv(INPUT_CSV, dtype=str, keep_default_na=False)["inspection_id"]
ids = [x for x in ids.drop_duplicates() if x]
print("Inspections in list:", len(ids))

done = set()
if os.path.exists(DONE_TXT):
    with open(DONE_TXT) as f:
        done = {x.strip() for x in f if x.strip()}
todo = [x for x in ids if x not in done]
if LIMIT:
    todo = todo[:LIMIT]
print(f"Already done: {len(done)} | Remaining: {len(todo)}")


def open_writer(path, cols):
    new = not os.path.exists(path)
    f = open(path, "a", newline="", encoding="utf-8-sig")
    w = csv.DictWriter(f, fieldnames=cols, restval="", extrasaction="ignore")
    if new:
        w.writeheader()
    return f, w


insp_f, insp_w = open_writer(INSP_CSV, INSP_COLS)
ship_f, ship_w = open_writer(SHIP_CSV, SHIP_COLS)
comp_f, comp_w = open_writer(COMP_CSV, COMP_COLS)
cert_f, cert_w = open_writer(CERT_CSV, CERT_COLS)
def_f, def_w = open_writer(DEF_CSV, DEF_COLS)
done_f = open(DONE_TXT, "a")
fail_f = open(FAIL_TXT, "a")
all_files = (insp_f, ship_f, comp_f, cert_f, def_f, done_f, fail_f)

lock = threading.Lock()
stop = threading.Event()
counter = {"ok": 0, "fail": 0, "saved_sample": os.path.exists(SAMPLE_HTML)}
t0 = time.time()


def progress():
    total_done = counter["ok"] + counter["fail"]
    if total_done % 20 == 0 or total_done == len(todo):
        el = time.time() - t0
        eta = el / total_done * (len(todo) - total_done)
        print(f"{total_done}/{len(todo)} | ok={counter['ok']} fail={counter['fail']} "
              f"| {el/60:.1f} min | ETA {eta/60:.1f} min")


def record_ok(uid, html, insp, ship, comp, certs, defs):
    with lock:
        if not counter["saved_sample"]:
            with open(SAMPLE_HTML, "w", encoding="utf-8") as sf:
                sf.write(html)
            counter["saved_sample"] = True
        insp_w.writerow(insp)
        ship_w.writerow(ship)
        if len(comp) > 1:
            comp_w.writerow(comp)
        cert_w.writerows(certs)
        def_w.writerows(defs)
        done_f.write(uid + "\n")
        for f in all_files:
            f.flush()
        counter["ok"] += 1
        progress()


def record_fail(uid, err, html):
    with lock:
        os.makedirs(os.path.join(OUT_DIR, "failed_html"), exist_ok=True)
        if html:
            with open(os.path.join(OUT_DIR, "failed_html", uid + ".html"), "w", encoding="utf-8") as ff:
                ff.write(html)
        fail_f.write(f"{uid}\t{err}\n")
        fail_f.flush()
        counter["fail"] += 1
        progress()


# ---------------- 5) one worker per session ----------------
def worker(idx, info, my_ids):
    sess = make_session(info)
    if PRIME_SEARCH:
        try:
            prime(sess)
        except Exception as e:
            print(f"[session {idx}] priming search failed: {e!r}")
            return
    consec_fails = 0
    for uid in my_ids:
        if stop.is_set():
            return
        err, html, result = None, None, None
        for attempt in range(RETRIES):
            try:
                html = fetch(sess, uid)
                result = parse(html, uid)
                if len(result[0]) < 2 or len(result[1]) < 2:
                    raise ValueError(f"not parsed: insp={len(result[0])} ship={len(result[1])} len(html)={len(html)}")
                err = None
                break
            except SessionExpired:
                print(f"[session {idx}] expired, this worker stops")
                return
            except Exception as e:
                err = repr(e)
                time.sleep(1 + attempt)

        if err:
            record_fail(uid, err, html)
            consec_fails += 1
            if consec_fails >= MAX_CONSEC_FAILS:
                print(f"[session {idx}] {MAX_CONSEC_FAILS} failures in a row, this worker stops")
                return
        else:
            record_ok(uid, html, *result)
            consec_fails = 0
        time.sleep(DELAY)


chunks = [todo[i::N_SESSIONS] for i in range(N_SESSIONS)]

try:
    with ThreadPoolExecutor(max_workers=N_SESSIONS) as ex:
        futures = [ex.submit(worker, i, sessions[i], chunks[i]) for i in range(N_SESSIONS)]
        for fu in futures:
            fu.result()
except KeyboardInterrupt:
    stop.set()
    print("Stopped by user. Progress is saved, run again to resume.")
finally:
    for f in all_files:
        f.close()

# ---------------- 6) summary ----------------
for path in (INSP_CSV, SHIP_CSV, COMP_CSV, CERT_CSV, DEF_CSV):
    n = len(pd.read_csv(path, dtype=str)) if os.path.exists(path) else 0
    print(f"{os.path.basename(path)}: {n} rows")
print(f"ok={counter['ok']} fail={counter['fail']}. Failed ids: {FAIL_TXT}")
print("Run again to resume anything not finished.")