import json
import os
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, 'data')
BUNDLE = os.path.join(ROOT, 'py', 'bundle.zip')
LIB = '/tmp/ruten_bundle'

with zipfile.ZipFile(BUNDLE) as z:
    z.extractall(LIB)
sys.path.insert(0, LIB)

import fetch_store as fs
import fill_sheet as F

TW = timezone(timedelta(hours=8))


def log(msg):
    print(msg, flush=True)


def write_json(name, obj):
    path = os.path.join(DATA, name)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)


def list_all_ids(cate_id, page=50, sort='new/dc'):
    offset = 1
    ids = []
    while True:
        d = fs.get(fs.SEARCH, {'sort': sort, 'limit': page, 'offset': offset, 'cateid.seller': cate_id})
        rows = d.get('Rows') or []
        ids += [r['Id'] for r in rows]
        if len(rows) < page or len(ids) >= int(d.get('TotalRows', 0)):
            return ids
        offset += page


def full_store():
    classes = fs.category_ids()
    pairs = list(classes.items()) if isinstance(classes, dict) else [(c.get('classname'), c.get('class_id')) for c in classes]
    seen = {}
    for i, (name, cid) in enumerate(pairs, 1):
        try:
            ids = list_all_ids(cid)
        except Exception as e:
            log(f'  分類 {name} 讀取失敗：{e}')
            continue
        for x in ids:
            seen.setdefault(x, name)
        log(f'  [{i}/{len(pairs)}] {name}: {len(ids)} 筆')
    ids = list(seen)
    items = fs.details(ids) if ids else []
    out = []
    for it in items:
        it = dict(it)
        it['cat'] = seen.get(it['id'])
        out.append(it)
    return out


def main():
    os.makedirs(DATA, exist_ok=True)
    started = datetime.now(TW)
    log('抓取分類資料（原本程式的分類）…')
    store = fs.fetch_all(log=log)
    write_json('store_items.json', store)

    log('抓取整個賣場（給短關鍵字搜尋用）…')
    full = full_store()
    write_json('full_store.json', full)

    log('抓取新上架商品的日幣定價、發行日期…')
    cutoff = time.time() - 9 * 86400
    new_ids = sorted({it['id'] for cat in store.values() for it in cat
                      if it.get('post_time') and int(it['post_time']) >= cutoff})
    desc = {}
    if new_ids:
        for k, (yen, day) in F.fetch_desc(new_ids).items():
            desc[k] = [yen, day.strftime('%Y-%m-%d') if day else None]
    write_json('desc.json', desc)

    finished = datetime.now(TW)
    write_json('status.json', {
        'updated': finished.strftime('%Y-%m-%d %H:%M'),
        'updated_ts': int(finished.timestamp()),
        'seconds': int((finished - started).total_seconds()),
        'store_items': sum(len(v) for v in store.values()),
        'full_store': len(full),
        'requests': fs.request_count(),
    })
    log(f'完成：分類 {sum(len(v) for v in store.values())} 筆，整個賣場 {len(full)} 筆，送出 {fs.request_count()} 個請求')


if __name__ == '__main__':
    main()
