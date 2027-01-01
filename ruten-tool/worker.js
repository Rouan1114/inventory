importScripts('https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js');

let py = null;
let ready = null;

function post(type, data) {
  self.postMessage(Object.assign({ type }, data || {}));
}

async function fetchBytes(url, label) {
  const res = await fetch(url, { cache: 'no-cache' });
  if (!res.ok) throw new Error(label + ' 下載失敗（HTTP ' + res.status + '）');
  return new Uint8Array(await res.arrayBuffer());
}

async function init() {
  post('phase', { key: 'load', text: '載入執行環境…' });
  py = await loadPyodide();
  post('phase', { key: 'code', text: '載入比對程式…' });
  const [bundle, runner] = await Promise.all([
    fetchBytes('py/bundle.zip', '比對程式'),
    fetchBytes('py/runner.py?v=' + Date.now(), '比對程式'),
  ]);
  py.unpackArchive(bundle, 'zip', { extractDir: '/app' });
  py.FS.writeFile('/app/runner.py', runner);
  post('phase', { key: 'data', text: '讀取露天資料…' });
  const [store, full, desc] = await Promise.all([
    fetchBytes('data/store_items.json?v=' + Date.now(), '露天資料'),
    fetchBytes('data/full_store.json?v=' + Date.now(), '露天資料'),
    fetchBytes('data/desc.json?v=' + Date.now(), '露天資料'),
  ]);
  py.FS.mkdirTree('/data');
  py.FS.writeFile('/data/store_items.json', store);
  py.FS.writeFile('/data/full_store.json', full);
  py.FS.writeFile('/data/desc.json', desc);
  py.runPython("import sys\nsys.path.insert(0, '/app')\nimport runner\nrunner.load_data('/data/full_store.json', '/data/desc.json')");
  post('ready');
}

self.onmessage = async (e) => {
  const msg = e.data;
  try {
    if (!ready) ready = init();
    await ready;
    if (msg.type !== 'run') return;
    py.FS.mkdirTree('/work');
    const base = msg.name.replace(/\.xlsx$/i, '');
    const src = '/work/' + base + '.xlsx';
    const dst = '/work/' + base + '_已更新.xlsx';
    py.FS.writeFile(src, new Uint8Array(msg.bytes));
    if (!msg.proxy) post('phase', { key: 'run', text: '比對、填表中…' });
    py.globals.set('js_log', (m) => post('log', { text: String(m) }));
    py.globals.set('args', py.toPy({ src, dst, overwrite: !!msg.overwrite, proxy: msg.proxy || '' }));
    if (msg.proxy) post('phase', { key: 'fetch', text: '即時從露天抓資料…' });
    const out = JSON.parse(py.runPython(
      "import runner\nrunner.enable_live(args['proxy']) if args['proxy'] else runner.disable_live()\nrunner.run(args['src'], args['dst'], '/data/store_items.json', args['overwrite'], lambda m: js_log(str(m)))"
    ));
    const files = out.outputs.map((p) => ({ name: p.split('/').pop(), bytes: py.FS.readFile(p) }));
    post('done', { res: out.res, files }, files.map((f) => f.bytes.buffer));
  } catch (err) {
    let text = String(err && err.message ? err.message : err);
    const lines = text.trim().split('\n');
    const last = lines[lines.length - 1];
    post('error', { text: last, detail: text });
  }
};
