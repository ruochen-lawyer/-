# -*- coding: utf-8 -*-
"""采集深圳市市场监督管理局 行政处罚公示 最新10条"""
import json, re, time
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

LIST_URL = "https://amr.sz.gov.cn/outer/doublePublic/list.html"
BASE = "https://amr.sz.gov.cn/outer/doublePublic/"

def clean(s):
    if s is None:
        return ""
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def get_json_list(pg):
    txt = pg.evaluate("""async () => {
        const body = new URLSearchParams({action:'getXZCFGSList', Type:'', keyword:'', pageIndex:'1'});
        const r = await fetch('/outer/xzcf/loading_xzcf_list.do', {
            method:'POST',
            headers:{'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8',
                     'X-Requested-With':'XMLHttpRequest'},
            body: body.toString()
        });
        return await r.text();
    }""")
    d = json.loads(txt)
    node = d["data"][0]["data"][0]
    return node["list"], node.get("total")

def parse_detail(html):
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one("div.d_gs_detail") or soup
    rec = {}
    # 键值对：label / value 单元格
    for tr in root.select("tr"):
        cells = tr.find_all("td", recursive=False)
        for i, td in enumerate(cells):
            if "label" in (td.get("class") or []) and i + 1 < len(cells):
                key = clean(td.get_text(" "))
                val_td = cells[i + 1]
                if val_td.find("table"):
                    continue
                val = clean(val_td.get_text(" "))
                key = key.rstrip(":：").strip()
                if key and key not in rec and val:
                    rec[key] = val
    # 相对人代码子表
    code_tbl = root.select_one("td.table-inner table") or root.find("table", recursive=True)
    codes = {}
    for t in root.select("td.table-inner table"):
        rows = t.find_all("tr")
        if len(rows) >= 2:
            heads = [clean(c.get_text(" ")) for c in rows[0].find_all(["td", "th"])]
            vals = [clean(c.get_text(" ")) for c in rows[-1].find_all(["td", "th"])]
            for h, v in zip(heads, vals):
                if h and v:
                    codes[h] = v
    rec.update(codes)
    return rec

def main():
    rows = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True,
                              args=["--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(locale="zh-CN",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        pg = ctx.new_page()
        pg.goto(LIST_URL, wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_timeout(6000)

        items, total = get_json_list(pg)
        print(f"[list] total={total} 本页={len(items)} 条")

        pg.click("ul.d_gs_nav li[data=XZCF]")
        pg.wait_for_timeout(6000)
        hrefs = pg.eval_on_selector_all(
            "div.list_ul ul.List li a", "els => els.map(e => e.getAttribute('href'))")
        print("[list] hrefs =", len(hrefs))

        for i, it in enumerate(items[:10], 1):
            url = BASE + hrefs[i - 1].replace("detail.html", "detail.html")
            pg.goto(url, wait_until="domcontentloaded", timeout=90000)
            try:
                pg.wait_for_selector("div.d_gs_detail", timeout=20000)
            except Exception:
                pass
            pg.wait_for_timeout(2500)
            rec = parse_detail(pg.content())
            rec["_url"] = url.replace(BASE + "detail.html", BASE + "detail.html")
            rec["_detail_url"] = url
            rec["_api_date"] = clean(it.get("CF_JDRQ", ""))
            rec["_api_name"] = clean(it.get("CF_CFMC", ""))
            rows.append(rec)
            print(f"  {i:02d}. {rec.get('处罚决定书文号') or '无文号'} | {rec.get('行政相对人名称','')[:20]}")
            time.sleep(1.2)
        b.close()

    json.dump(rows, open("raw_records.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("saved raw_records.json:", len(rows))

if __name__ == "__main__":
    main()
