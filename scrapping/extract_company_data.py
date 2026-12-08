"""
extract_companies.py
يقرأ أرقام IMO الشركات من ships_data.csv، يبحث عن كل شركة في APCIS،
ويحفظ:
  companies_data.csv          بيانات الشركة + مؤشرات الأداء
  company_fleet_inspections.csv  تفتيشات أسطول الشركة (آخر 36 شهر)

"""
import json
import random
import re
import time
from pathlib import Path

import pandas as pd
from playwright.sync_api import sync_playwright

# ---------------- الإعدادات ----------------
SHIPS_CSV = "ships_data.csv"
RAW_JSONL = "companies_raw.jsonl"       # بيتحفظ فيه كل شركة فور ما تخلص (للاستكمال)
OUT_COMPANIES = "companies_data.csv"
OUT_FLEET = "company_fleet_inspections.csv"
FAILED_TXT = "failed_companies.txt"
LIMIT = 5                               # جرّب 5 الأول، وبعدين None للكل
URL = "https://apcis.tmou.org/public/"

# ترتيب خانة "IMO Company Number" وزرار Search بتاعها بين العناصر الظاهرة
# (خانات: 0 IMO سفينة، 1 Callsign، 2 اسم سفينة، 3 IMO شركة، 4 اسم شركة)
COMPANY_INPUT_INDEX = 3
COMPANY_BTN_INDEX = 3

PERF_LABELS = [
    "Deficiency Average",
    "Detention Average",
    "Inspections Count",
    "Deficiencies Count(Non ISM)",
    "Detentions Count",
    "ISM Related Deficiencies Count",
    "Deficiency Index",
    "Detention Index",
    "Company Performance",
]
# -------------------------------------------


# ---------- قراءة نص الصفحة ----------
def raw_text(page):
    out = []
    for fr in page.frames:
        try:
            out.append(fr.evaluate("() => document.body ? document.body.innerText : ''"))
        except Exception:
            pass
    return "\n".join(out)


def page_text(page):
    return re.sub(r"\s+", " ", raw_text(page)).lower()


def wait_any(page, markers, timeout=10000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        t = page_text(page)
        if any(m in t for m in markers):
            return True
        time.sleep(0.25)
    return False


def wait_text(page, text, timeout=15000):
    if not wait_any(page, [text.lower()], timeout):
        raise TimeoutError(f"النص '{text}' ما ظهرش خلال {timeout // 1000} ثانية")


def wait_stable(page, quiet=1.0, timeout=10):
    end = time.time() + timeout
    last, since = None, time.time()
    while time.time() < end:
        cur = len(page_text(page))
        if cur != last:
            last, since = cur, time.time()
        elif time.time() - since >= quiet:
            return
        time.sleep(0.25)


# ---------- أدوات العناصر الظاهرة ----------
def visible_list(loc):
    return [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]


def click_visible(loc):
    vis = visible_list(loc)
    if not vis:
        raise RuntimeError("مفيش عنصر ظاهر للضغط عليه")
    vis[0].click()


def check_captcha(page):
    if "please enter the solution" in page_text(page):
        input("ظهر التحقق (كابتشا)، حله في المتصفح ثم دوس Enter هنا...")


# ---------- التنقل ----------
def on_search_page(page):
    t = page_text(page)
    return "ship search" in t and "company search" in t


def back_to_search(page, tries=4):
    for _ in range(tries):
        if on_search_page(page):
            return
        try:
            click_visible(page.get_by_text("Start new search", exact=True))
        except Exception:
            pass
        wait_any(page, ["company search"], timeout=4000)
    if not on_search_page(page):
        raise RuntimeError("ما قدرتش أرجع لصفحة البحث")
    page.wait_for_timeout(800)  # نسيب الصفحة تستقر بعد الرجوع


def search_company(page, imo7):
    """يكتب رقم الشركة ويدوس Search. لو ما ظهرتش نتايج يجرّب Enter بدل الزرار."""
    last = ""
    for attempt in (1, 2):
        inputs = visible_list(page.locator('input[type="text"]'))
        buttons = visible_list(page.get_by_text("Search", exact=True))
        if len(inputs) <= COMPANY_INPUT_INDEX or len(buttons) <= COMPANY_BTN_INDEX:
            raise RuntimeError(
                f"ملقتش خانة/زرار بحث الشركة (خانات ظاهرة: {len(inputs)}، أزرار: {len(buttons)})"
            )
        box = inputs[COMPANY_INPUT_INDEX]
        box.fill(imo7)
        if box.input_value() != imo7:  # تأكد إن الرقم اتكتب فعلاً
            box.fill(imo7)
        if attempt == 1:
            buttons[COMPANY_BTN_INDEX].click()
        else:
            box.press("Enter")
        if wait_any(page, ["search results"], timeout=15000):
            return
        last = page_text(page)[:200]
        print(f"  محاولة بحث {attempt} ما جابتش نتايج")
    raise TimeoutError("نتايج البحث ما ظهرتش. النص الظاهر: " + last)


def open_company(page, imo7):
    page.wait_for_timeout(800)  # نستنى الـ JavaScript يربط الضغط بالصف
    el = None
    for cand in (imo7, str(int(imo7))):
        for e in visible_list(page.get_by_text(cand, exact=True)):
            el = e
            break
        if el is not None:
            break
    if el is None:  # احتياطي: أول صف بيانات ظاهر في النتائج
        rows = visible_list(page.locator("tr:has(td)"))
        if rows:
            el = rows[0]
    if el is None:
        raise RuntimeError("مفيش نتيجة بحث ظاهرة للشركة")
    el.scroll_into_view_if_needed()

    def by_mouse():
        box = el.bounding_box(timeout=3000)
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    strategies = [
        ("click", lambda: el.click(timeout=3000)),
        ("mouse", by_mouse),
        ("row", lambda: el.locator("xpath=ancestor-or-self::tr[1]").click(timeout=3000)),
        ("dblclick", lambda: el.dblclick(timeout=3000)),
    ]
    for i, (name, act) in enumerate(strategies):
        if "company performance" in page_text(page):  # الصفحة اتفتحت فعلاً
            return
        try:
            act()
        except Exception as e:
            print(f"  [{name}] خطأ في الضغط: {str(e)[:80]}")
            continue
        # الشركات الكبيرة صفحتها تقيلة، فنستنى أكتر بعد أول ضغطة
        if wait_any(page, ["company performance"], timeout=20000 if i == 0 else 8000):
            return
    raise RuntimeError(
        "الضغط تم لكن صفحة الشركة ما ظهرتش. النص الظاهر: " + page_text(page)[:200]
    )


# ---------- استخراج الجداول كنصوص ----------
TABLES_JS = r"""() => [...document.querySelectorAll('table')]
  .filter(t => t.offsetParent !== null && !t.querySelector('table'))
  .map(t => [...t.querySelectorAll('tr')]
    .map(tr => ({
      cells: [...tr.querySelectorAll('th,td')]
              .map(c => (c.innerText || '').replace(/\s+/g, ' ').trim()),
      c0: tr.cells.length ? tr.cells[0].innerHTML.slice(0, 150) : ''
    }))
    .filter(r => r.cells.length))"""


def extract_tables(page):
    tables = []
    for fr in page.frames:
        try:
            tables += fr.evaluate(TABLES_JS)
        except Exception:
            pass
    return tables


def norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def snake(s):
    return re.sub(r"[^a-z0-9]+", "_", norm(s)).strip("_")


def pick(tables, pred):
    for t in tables:
        if t and pred([norm(c) for c in t[0]["cells"]]):
            return t
    return None


def to_records(t, with_type_raw=False):
    hdr = [snake(c) for c in t[0]["cells"]]
    recs = []
    for r in t[1:]:
        cells = list(r["cells"]) + [""] * max(0, len(hdr) - len(r["cells"]))
        rec = dict(zip(hdr, cells))
        if with_type_raw:
            rec["type_raw"] = r["c0"]
        recs.append(rec)
    return recs


def scrape_company(page, imo7):
    wait_stable(page)
    tables = extract_tables(page)

    comp_t = pick(
        tables,
        lambda h: any("residence" in c for c in h) and any("address" in c for c in h),
    )
    if not comp_t or len(comp_t) < 2:
        raise ValueError("جدول بيانات الشركة مش موجود")
    company = to_records(comp_t)[0]
    got = re.sub(r"\D", "", company.get("imo_number", ""))
    if not got or int(got) != int(imo7):
        raise ValueError(f"IMO الشركة مش متطابق: اتقرا '{got}'")

    # مؤشرات الأداء (label: value) من نص الصفحة
    raw = raw_text(page)
    perf = {}
    for label in PERF_LABELS:
        m = re.search(re.escape(label) + r"\s*:\s*([^\n\t]*)", raw, re.I)
        perf[snake(label)] = m.group(1).strip() if m else None

    fleet_t = pick(
        tables,
        lambda h: any("callsign" in c for c in h)
        and any("detention" in c for c in h)
        and any("mmsi" in c for c in h),
    )
    fleet = to_records(fleet_t, with_type_raw=True) if fleet_t else []

    return {"imo": imo7, "company": company, "performance": perf, "fleet": fleet}


# ---------- الحفظ والاستكمال ----------
def save_row(rec):
    with open(RAW_JSONL, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_rows():
    if not Path(RAW_JSONL).exists():
        return []
    with open(RAW_JSONL, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    return list({r["imo"]: r for r in rows}.values())


def export_csvs():
    rows = load_rows()
    if not rows:
        return
    comps, fleet = [], []
    for r in rows:
        c = {"imo": r["imo"]}
        c.update({f"company_{k}": v for k, v in r["company"].items()})
        c.update({f"perf_{k}": v for k, v in r["performance"].items()})
        comps.append(c)
        fleet += [{"company_imo": r["imo"], **f} for f in r["fleet"]]

    df = pd.DataFrame(comps)
    for col in df.columns:
        if col.startswith("perf_") and col != "perf_company_performance":
            df[col] = pd.to_numeric(df[col].replace("-", None), errors="coerce")
    if "perf_company_performance" in df:
        df["perf_company_performance"] = df["perf_company_performance"].replace("-", None)
    df.to_csv(OUT_COMPANIES, index=False, encoding="utf-8-sig")
    pd.DataFrame(fleet).to_csv(OUT_FLEET, index=False, encoding="utf-8-sig")
    print(f"اتحفظ: {len(df)} شركة | {len(fleet)} تفتيش أسطول")


# ---------- قراءة أرقام الشركات ----------
def load_company_imos():
    df = pd.read_csv(SHIPS_CSV, dtype=str)
    col = next(
        (c for c in df.columns if c.lower().replace(" ", "_") == "company_imo_number"),
        None,
    )
    if col is None:
        raise SystemExit("مفيش عمود company IMO number في " + SHIPS_CSV)
    out = set()
    for v in df[col].dropna():
        digits = re.sub(r"\D", "", str(v).split(".")[0])
        if digits:
            out.add(digits.zfill(7))  # الصفر في الأول بيضيع لما الرقم يتحول لعدد
    return sorted(out)


# ---------- البرنامج الرئيسي ----------
def main():
    imos = load_company_imos()
    done = {r["imo"] for r in load_rows()}
    todo = [i for i in imos if i not in done]
    if LIMIT:
        todo = todo[:LIMIT]
    print(
        f"شركات فريدة: {len(imos)} | اتسحبت قبل كده: {len(done)} | هتتسحب دلوقتي: {len(todo)}"
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(URL)
        input("حل التحقق لو ظهر، واتأكد إن صفحة البحث ظاهرة، وبعدين دوس Enter...")

        fails_in_row = 0
        try:
            for n, imo7 in enumerate(todo, 1):
                try:
                    check_captcha(page)
                    back_to_search(page)

                    search_company(page, imo7)  # بيستنى نتايج البحث جواه
                    open_company(page, imo7)

                    rec = scrape_company(page, imo7)
                    save_row(rec)
                    fails_in_row = 0
                    print(
                        f"تمام {imo7} ({n}/{len(todo)}) | {rec['company'].get('name', '')}"
                        f" | تفتيشات الأسطول: {len(rec['fleet'])}"
                    )

                except Exception as e:
                    fails_in_row += 1
                    print(f"فشل {imo7} | {str(e)[:300]}")
                    try:
                        page.screenshot(path=f"fail_company_{imo7}.png")
                        Path(f"fail_company_{imo7}.txt").write_text(
                            page_text(page)[:3000], encoding="utf-8"
                        )
                    except Exception:
                        pass
                    with open(FAILED_TXT, "a") as f:
                        f.write(f"{imo7}\n")
                    if fails_in_row >= 3:
                        input(
                            "3 فشلات ورا بعض. ارجع لصفحة البحث بإيدك (وحل التحقق لو ظهر) "
                            "ودوس Enter..."
                        )
                        fails_in_row = 0

                time.sleep(random.uniform(1.5, 3))
        finally:
            browser.close()
            export_csvs()


if __name__ == "__main__":
    main()
