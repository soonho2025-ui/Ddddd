// PM214 natcov: precise V8 call counts plus script sources of this node process, written at exit (observation only).
'use strict';
const inspector = require('inspector');
const fs = require('fs');
const path = require('path');
const dir = process.env.PM214_NATCOV_DIR;
if (dir) {
  const s = new inspector.Session();
  s.connect();
  const scripts = new Map();
  s.on('Debugger.scriptParsed', (m) => { const p = m.params; if (p.url && p.url.startsWith('node:')) return; scripts.set(p.scriptId, p.url); });
  s.post('Debugger.enable');
  s.post('Profiler.enable');
  s.post('Profiler.startPreciseCoverage', { callCount: true, detailed: false });
  let done = false;
  const dump = () => {
    if (done) return; done = true;
    s.post('Profiler.takePreciseCoverage', (err, res) => {
      if (err || !res) return;
      const out = { pid: process.pid, argv: process.argv, scripts: [] };
      for (const r of res.result) {
        if (!scripts.has(r.scriptId)) continue;
        let src = null;
        s.post('Debugger.getScriptSource', { scriptId: r.scriptId }, (e2, ss) => { if (!e2 && ss) src = ss.scriptSource; });
        out.scripts.push({ url: r.url, source: src, functions: r.functions });
      }
      try { fs.mkdirSync(path.join(dir, 'js'), { recursive: true });
            fs.writeFileSync(path.join(dir, 'js', 'cov_' + process.pid + '_' + Date.now() + '.json'), JSON.stringify(out)); } catch (e) {}
    });
  };
  process.on('exit', dump);
}
