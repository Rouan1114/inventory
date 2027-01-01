import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SELLER_ID = '3200085'
SEARCH = f'https://rtapi.ruten.com.tw/api/search/v3/index.php/core/seller/{SELLER_ID}/prod'
DETAIL = 'https://rapi.ruten.com.tw/api/items/v2/list'
CLASSES = 'https://rapi.ruten.com.tw/api/categories/v1/tokyocomics2009/class'
UA = {'User-Agent': 'RutenStockUpdater/1.0 (inventory tracking; low-rate)'}


def get(url, params=None):
    if params:
        url += '?' + urllib.parse.urlencode(params)
    time.sleep(0.5)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode('utf-8'))


def step(name, fn, out):
    try:
        out[name] = {'ok': True, 'info': fn()}
    except Exception as e:
        out[name] = {'ok': False, 'error': f'{type(e).__name__}: {e}'}


def main(path):
    out = {'time': datetime.now(timezone.utc).isoformat()}
    ids = []

    def classes():
        s, d = get(CLASSES)
        return {'status': s, 'count': len(d.get('data') or []), 'names': [c.get('classname') for c in (d.get('data') or [])][:40]}

    def listing():
        s, d = get(SEARCH, {'sort': 'new/dc', 'limit': 5, 'offset': 1})
        ids.extend(r['Id'] for r in d.get('Rows') or [])
        return {'status': s, 'total': d.get('TotalRows'), 'ids': ids}

    def detail():
        s, d = get(DETAIL, {'gno': ','.join(ids), 'level': 'simple'})
        return {'status': s, 'items': [{k: it.get(k) for k in ('id', 'name', 'num', 'sold_num', 'goods_price')} for it in d.get('data') or []]}

    def search():
        s, d = get(SEARCH, {'sort': 'rnk/dc', 'limit': 5, 'offset': 1, 'q': '畫集'})
        return {'status': s, 'total': d.get('TotalRows'), 'ids': [r['Id'] for r in d.get('Rows') or []]}

    step('classes', classes, out)
    step('listing', listing, out)
    step('detail', detail, out)
    step('search', search, out)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False)[:2000])


if __name__ == '__main__':
    main(sys.argv[1])
