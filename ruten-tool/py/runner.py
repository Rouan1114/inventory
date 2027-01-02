import glob
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, '/app')

import fetch_store as fs
import fill_sheet as F


import urllib.error
import urllib.parse
import urllib.request

_orig_get = fs.get
PROXY = ''


class Offline(Exception):
    pass


def _offline(*args, **kwargs):
    raise Offline('網頁版不直接連線露天')


class _Resp:
    def __init__(self, body, status):
        self._body = body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _xhr_urlopen(req, timeout=None, **kwargs):
    from js import XMLHttpRequest
    url = req.full_url if hasattr(req, 'full_url') else str(req)
    x = XMLHttpRequest.new()
    x.open('GET', PROXY + '?u=' + urllib.parse.quote(url, safe=''), False)
    try:
        x.send(None)
    except Exception as e:
        raise urllib.error.URLError(f'轉接服務連不上：{e}')
    status = int(x.status)
    if status == 0:
        raise urllib.error.URLError('轉接服務連不上')
    if status != 200:
        hdrs = {}
        ra = x.getResponseHeader('Retry-After')
        if ra:
            hdrs['Retry-After'] = str(ra)
        raise urllib.error.HTTPError(url, status, f'HTTP {status}', hdrs, None)
    return _Resp(str(x.responseText).encode('utf-8'), status)


class _SyncExecutor:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def map(self, fn, *iterables):
        return [fn(*args) for args in zip(*iterables)]


def enable_live(proxy):
    global PROXY
    PROXY = proxy.rstrip('/')
    import concurrent.futures
    concurrent.futures.ThreadPoolExecutor = _SyncExecutor
    urllib.request.urlopen = _xhr_urlopen
    fs.get = _orig_get
    F.fetch_desc = _orig_fetch_desc


fs.get = _offline

from openpyxl.cell import cell as _cell

_orig_check_string = _cell.Cell.check_string


def _check_string(self, value):
    if isinstance(value, str):
        value = _cell.ILLEGAL_CHARACTERS_RE.sub('', value)
    return _orig_check_string(self, value)


_cell.Cell.check_string = _check_string

SKIP_WORDS = ('月曆',)


def _skip_cat(name):
    return any(w in (name or '') for w in SKIP_WORDS)


fs.USED_CATEGORIES[:] = [c for c in fs.USED_CATEGORIES if not _skip_cat(c)]
for _cats in fs.SECTION_CATEGORIES.values():
    _cats[:] = [c for c in _cats if not _skip_cat(c)]

_orig_read_rows = F.read_rows
SKIPPED = []


def _skip_ranges(ws, last_row):
    markers = [m for m in F.SUB_MARKERS if not _skip_cat(m)]
    ranges = []
    start = None
    for r in range(1, last_row + 1):
        a = str(ws.cell(r, 1).value or '')
        if start is None:
            if _skip_cat(a):
                start = r
        elif any(m in a for m in markers) or (a.strip() and ws.cell(r, 3).value is None and ws.cell(r, 4).value is None):
            ranges.append((start, r - 1))
            start = None if not _skip_cat(a) else r
    if start is not None:
        ranges.append((start, last_row))
    return ranges


ROWINFO = {}


def _as_day(v):
    if isinstance(v, datetime):
        return v.date()
    try:
        from datetime import date as _d
        if isinstance(v, _d):
            return v
    except Exception:
        pass
    return None


def _collect_rowinfo(ws, last_row, rows):
    ROWINFO.clear()
    dcols = [c for c in range(1, ws.max_column + 1) if isinstance(ws.cell(1, c).value, datetime)]
    if len(dcols) < 2:
        return
    psales = dcols[-2] + 1
    for row in rows:
        r = row['row']
        day = _as_day(ws.cell(r, 8).value)
        if day is None and row.get('kind') == 'sea':
            day = _as_day(ws.cell(r - 1, 8).value)
        sold = ws.cell(r, psales).value
        ROWINFO[row['name'], row.get('kind'), row.get('price')] = {
            'day': day,
            'sold': sold if isinstance(sold, (int, float)) and not isinstance(sold, bool) else None,
        }


def read_rows(ws, last_row):
    rows = _orig_read_rows(ws, last_row)
    _collect_rowinfo(ws, last_row, rows)
    ranges = _skip_ranges(ws, last_row)
    SKIPPED[:] = ranges
    return [row for row in rows if not any(a <= row['row'] <= b for a, b in ranges)]


F.read_rows = read_rows

FULL = []
NORMS = []
DESC = {}


class LivePool(list):
    pass


def load_data(full_path, desc_path):
    global FULL, NORMS, DESC
    with open(full_path, encoding='utf-8') as f:
        FULL = [it for it in json.load(f) if it.get('available', True)]
    NORMS = [F.norm(it.get('name') or '') for it in FULL]
    with open(desc_path, encoding='utf-8') as f:
        raw = json.load(f)
    DESC = {k: (v[0], datetime.strptime(v[1], '%Y-%m-%d') if v[1] else None) for k, v in raw.items()}


def _clean(name):
    s = re.sub('【[^】]*】', '', name or '')
    s = re.sub('(航空|空運|海運)版?', '', s)
    return s


def search_keys(name):
    base = _clean(name)
    m = re.search('《([^》]+)》', base)
    title = m.group(1) if m else base
    author = base.split('《')[0] if m else ''
    core = F.core(title)
    keys = []

    def add(k):
        k = F.norm(k)
        if len(k) >= 2 and k not in keys:
            keys.append(k)

    add(title)
    add(re.sub('[《》【】]', ' ', base)[:20])
    add(core)
    nc = F.norm(core)
    for n in (10, 8, 6, 4):
        if len(nc) > n:
            add(nc[:n])
    words = [w for w in re.split(r'[\s　\-－~～:：/／、，,!！?？()（）\[\]「」『』]+', core) if len(F.norm(w)) >= 2]
    for w in sorted(words, key=lambda w: -len(F.norm(w)))[:3]:
        add(w)
    if len(F.norm(author)) >= 2:
        add(author)
    return keys


def local_search(key, limit=80):
    out = []
    for i, n in enumerate(NORMS):
        if key in n:
            out.append(FULL[i])
            if len(out) >= limit:
                break
    return out


def live_search(row, cache):
    name = row['name']
    if name in cache:
        return cache[name]
    keys = search_keys(name)
    local = []
    seen = set()
    for k in keys:
        for it in local_search(k):
            if it['id'] not in seen:
                seen.add(it['id'])
                local.append({k: v for k, v in it.items() if k not in ('cat', 'rank')})
    if not PROXY:
        found = LivePool(local)
        cache[name] = found
        return found
    found = LivePool()
    try:
        ids = [it['id'] for it in local[:40]]
        if ids:
            found.extend(it for it in fs.details(ids) if it.get('available', True))
    except Exception:
        pass
    if best(row, found)[0] is None:
        have = {it['id'] for it in found}
        asked = set(seen)
        for k in keys[:7]:
            try:
                d = fs.get(fs.SEARCH, {'sort': 'rnk/dc', 'limit': 20, 'offset': 1, 'q': k})
                ids = [r['Id'] for r in d.get('Rows') or [] if r['Id'] not in asked]
                if not ids:
                    continue
                asked.update(ids)
                new = [it for it in fs.details(ids) if it.get('available', True) and it['id'] not in have]
                have.update(it['id'] for it in new)
                found.extend(new)
                if best(row, found)[0] is not None:
                    break
            except Exception:
                break
    cache[name] = found
    return found


def _num(v):
    try:
        return round(float(v))
    except (TypeError, ValueError):
        return None


def _link(it):
    return f"{it['name']}（https://www.ruten.com.tw/item/show?{it['id']}）"


_best = F.best


def _cand_days(items):
    need = [it['id'] for it in items if it['id'] not in DESC]
    if need:
        try:
            got = _orig_fetch_desc(need) if PROXY else {}
            for k, v in got.items():
                DESC[k] = v
        except Exception:
            pass
    out = {}
    for it in items:
        v = DESC.get(it['id'])
        out[it['id']] = v[1].date() if v and v[1] else None
    return out


def best(row, pool):
    item, sc, note = _best(row, pool)
    if item is not None or not isinstance(pool, LivePool):
        return item, sc, note
    info = ROWINFO.get((row['name'], row.get('kind'), row.get('price')), {})
    rcore = F.norm(F.core(_clean(row['name'])))
    rdig = F.digits(F.core(row['name']))
    rprice = _num(row.get('price'))
    kind = row.get('kind')
    cands = []
    seen_ids = set()
    for it in pool:
        if it['id'] in seen_ids:
            continue
        seen_ids.add(it['id'])
        air = F.is_air(it.get('name') or '')
        if kind == 'air' and not air:
            continue
        if kind == 'sea' and air:
            continue
        s = F.sim(rcore, F.norm(F.core(_clean(it.get('name') or '')))) or 0
        if s >= 0.3:
            cands.append([s, it])
    if not cands:
        return item, sc, note
    cands.sort(key=lambda x: -x[0])
    cands = cands[:6]
    days = _cand_days([it for s, it in cands]) if info.get('day') else {}
    strong, medium, weak = [], [], []
    for s, it in cands:
        same_price = rprice is not None and _num(it.get('price')) == rprice
        iday = days.get(it['id'])
        if info.get('day') is not None and iday is not None and iday != info['day']:
            continue
        same_day = info.get('day') is not None and iday == info['day']
        psold = info.get('sold')
        isold = it.get('sold')
        same_sold = psold is not None and isold is not None and isold == psold
        sold_ok = psold is None or isold is None or isold >= psold
        if same_day and same_price and same_sold:
            strong.append((s, it, '出版日、售價、銷售都一樣'))
        elif same_day and sold_ok and s >= 0.35 and (same_price or rdig <= F.digits(it.get('name') or '')):
            medium.append((s, it, '出版日一樣' + ('、售價一樣' if same_price else '、售價不同（可能改價）')))
        elif same_price and sold_ok and s >= 0.35 and rdig <= F.digits(it.get('name') or ''):
            weak.append((s, it, '售價一樣、名稱相似'))
    for group in (strong, medium):
        if len(group) == 1 or (len(group) > 1 and group[0][0] - group[1][0] >= 0.15):
            s, it, why = group[0]
            return it, max(s, F.NAME_MIN), f'可能改名（{why}）：' + _link(it)
    if len(weak) == 1 and not (strong or medium):
        s, it, why = weak[0]
        return it, max(s, F.NAME_MIN), f'可能改名（{why}）：' + _link(it)
    top = (strong + medium + weak)[:3]
    if top:
        return None, sc, (note or '') + '；疑似改名請確認：' + ' / '.join(f'{_link(it)}〔{why}〕' for s, it, why in top)
    return item, sc, note


def fetch_desc(ids):
    return {i: DESC.get(i, (None, None)) for i in ids}


_orig_fetch_desc = F.fetch_desc
F.live_search = live_search
F.best = best
F.fetch_desc = fetch_desc


def _is_date(v):
    if isinstance(v, datetime):
        return True
    try:
        from datetime import date as _d
        if isinstance(v, _d):
            return True
    except Exception:
        pass
    return isinstance(v, str) and re.fullmatch(r'\s*\d{1,2}\s*/\s*\d{1,2}\s*', v) is not None


def _num_cell(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def fix_sales_formulas(path, log):
    import openpyxl
    from openpyxl.utils import get_column_letter as L
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    dcols = [c for c in range(1, ws.max_column + 1) if _is_date(ws.cell(1, c).value)]
    if len(dcols) < 2:
        return 0
    cur, prev = dcols[-1], dcols[-2]
    sales, psales, diff = cur + 1, prev + 1, cur + 2
    sales_cols = [c + 1 for c in dcols[:-1]]
    S, D = L(sales), L(diff)
    fixed = 0
    for r in range(3, ws.max_row + 1):
        cell = ws.cell(r, diff)
        v = cell.value
        if isinstance(v, str) and v.upper().startswith('=SUM('):
            want = re.sub(r'=SUM\(\$?[A-Z]{1,3}(\$?\d+):\$?[A-Z]{1,3}(\$?\d+)\)', lambda m: f'=SUM({D}{m.group(1)}:{D}{m.group(2)})', v, flags=re.I)
            if want != v:
                cell.value = want
                fixed += 1
            continue
        is_formula = isinstance(v, str) and v.startswith('=')
        if not is_formula and not (v is None and _num_cell(ws.cell(r, sales).value)):
            continue
        p = psales
        if not _num_cell(ws.cell(r, psales).value):
            for c in reversed(sales_cols):
                if _num_cell(ws.cell(r, c).value):
                    p = c
                    break
        want = f'={S}{r}-{L(p)}{r}'
        if v != want:
            cell.value = want
            fixed += 1
        rv = ws.cell(r, diff + 1).value
        if isinstance(rv, str):
            m = re.fullmatch(r'=\$?([A-Z]{1,3})\$?(\d+)\*(\$?D\$?\d+)', rv.strip(), flags=re.I)
            if m and m.group(1).upper() != D:
                ws.cell(r, diff + 1).value = f'={D}{r}*{m.group(3)}'
                fixed += 1
    from copy import copy as _copy
    for r in range(1, ws.max_row + 1):
        a = ws.cell(r, 1)
        if not a.value or a.fill.fill_type != 'solid' or ws.cell(r, 4).value is not None:
            continue
        cols = [c for c in range(1, ws.max_column + 1) if ws.cell(r, c).fill.fill_type == 'solid']
        last = max(cols)
        if len(cols) < 0.8 * last or last < sales:
            continue
        for c in range(1, last + 1):
            cell = ws.cell(r, c)
            if cell.fill.fill_type != 'solid':
                cell.fill = _copy(a.fill)
    try:
        from openpyxl.workbook.properties import CalcProperties
        if wb.calculation is None:
            wb.calculation = CalcProperties()
        wb.calculation.fullCalcOnLoad = True
    except Exception:
        pass
    wb.save(path)
    log(f'銷售差額公式檢查：{D} 欄 = {S}（{ws.cell(1, cur).value:%m/%d} 銷售）− 上一期銷售，修正 {fixed} 格' if isinstance(ws.cell(1, cur).value, datetime) else f'銷售差額公式檢查：修正 {fixed} 格')
    return fixed


def disable_live():
    global PROXY
    PROXY = ''
    fs.get = _offline
    F.fetch_desc = fetch_desc


_ORIG_SECTIONS = {k: list(v) for k, v in fs.SECTION_CATEGORIES.items()}


def align_sections(src, log):
    import openpyxl
    wb = openpyxl.load_workbook(src, read_only=False)
    ws = wb.active
    sheet_secs = []
    for row in _orig_read_rows(ws, ws.max_row):
        if row['section'] not in sheet_secs:
            sheet_secs.append(row['section'])
    fs.SECTION_CATEGORIES.clear()
    for k, v in _ORIG_SECTIONS.items():
        name = k
        if k not in sheet_secs:
            hits = [x for x in sheet_secs if x and (x in k or k in x)]
            if len(hits) == 1:
                name = hits[0]
                log(f'分區名稱對應：程式的「{k}」= 表格的「{name}」')
        fs.SECTION_CATEGORIES[name] = [c for c in v if not _skip_cat(c)]


def run(src, dst, store_path, overwrite, log):
    align_sections(src, log)
    for p in glob.glob(os.path.join(os.path.dirname(dst), '*')):
        if p != src:
            os.remove(p)
    res = F.run(src, dst, items=None if PROXY else store_path, overwrite=overwrite, log=log, add_new=True)
    try:
        res['salesfix'] = fix_sales_formulas(dst, log)
    except Exception as e:
        log(f'銷售差額公式檢查失敗：{e}')
        res['salesfix'] = -1
    outputs = [p for p in glob.glob(os.path.join(os.path.dirname(dst), '*')) if p != src]
    return json.dumps({'res': res, 'outputs': outputs, 'skipped': SKIPPED}, ensure_ascii=False, default=str)
