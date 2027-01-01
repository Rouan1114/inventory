import glob
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, '/app')

import fetch_store as fs
import fill_sheet as F


class Offline(Exception):
    pass


def _offline(*args, **kwargs):
    raise Offline('網頁版不直接連線露天')


fs.get = _offline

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
    found = LivePool()
    seen = set()
    for k in search_keys(name):
        for it in local_search(k):
            if it['id'] not in seen:
                seen.add(it['id'])
                found.append(dict(it))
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


def best(row, pool):
    item, sc, note = _best(row, pool)
    if item is not None or not isinstance(pool, LivePool):
        return item, sc, note
    rcore = F.norm(F.core(_clean(row['name'])))
    rdig = F.digits(F.core(row['name']))
    rprice = _num(row.get('price'))
    kind = row.get('kind')
    cands = []
    for it in pool:
        if rprice is not None and _num(it.get('price')) != rprice:
            continue
        air = F.is_air(it.get('name') or '')
        if kind == 'air' and not air:
            continue
        if kind == 'sea' and air:
            continue
        if not rdig <= F.digits(it.get('name') or ''):
            continue
        s = F.sim(rcore, F.norm(F.core(_clean(it.get('name') or '')))) or 0
        if s >= 0.35:
            cands.append((s, it))
    cands.sort(key=lambda x: -x[0])
    if cands and (len(cands) == 1 or cands[0][0] - cands[1][0] >= 0.15):
        s, it = cands[0]
        return it, s, '可能改名，短關鍵字找到：' + _link(it)
    if cands:
        return None, sc, (note or '') + '；疑似改名請確認：' + ' / '.join(_link(it) for s, it in cands[:3])
    return item, sc, note


def fetch_desc(ids):
    return {i: DESC.get(i, (None, None)) for i in ids}


F.live_search = live_search
F.best = best
F.fetch_desc = fetch_desc


def run(src, dst, store_path, overwrite, log):
    for p in glob.glob(os.path.join(os.path.dirname(dst), '*')):
        if p != src:
            os.remove(p)
    res = F.run(src, dst, items=store_path, overwrite=overwrite, log=log, add_new=True)
    outputs = [p for p in glob.glob(os.path.join(os.path.dirname(dst), '*')) if p != src]
    return json.dumps({'res': res, 'outputs': outputs}, ensure_ascii=False, default=str)
