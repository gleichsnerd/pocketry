// Every module in the playground's WebAssembly: listed, and a note (or the
// test tone, for effects) makes sound and stays finite.
//   node web/smoke.mjs web/build/pk.wasm
import fs from 'fs';
const bytes = fs.readFileSync(process.argv[2] || new URL('build/pk.wasm', import.meta.url));
const {instance} = await WebAssembly.instantiate(bytes, {wasi_snapshot_preview1: new Proxy({}, {get: () => () => 0})});
const x = instance.exports, str = p => { const m = new Uint8Array(x.memory.buffer); let e = p; while (m[e]) e++; return new TextDecoder().decode(m.subarray(p, e)); };
x.setup(48000);
const need = (process.env.NEED || '').split(',').filter(Boolean);
let bad = 0;
const ids = [];
for (let i = 0; i < x.n_modules(); i++) {
  const id = str(x.mod_id(i)); ids.push(id);
  const h = x.make(i); if (h < 0) { console.log('FAIL make', id); bad++; continue; }
  if (process.env.V) console.log('..', id);
  if (x.mod_loads(i)) {   // a sample to play (or a voice for the vocoder)
    const n = 24000, b = x.buffer(n), d = new Float32Array(x.memory.buffer, b, n);
    for (let k = 0; k < n; k++) d[k] = 0.4 * Math.sin(2 * Math.PI * 220 * k / 48000) * (1 - k / n);
    x.load(h, n);
  }
  let ss = 0, finite = true;
  if (x.mod_kind(i) === 0) { x.set_inst(h); x.event(h, 1, 60, 0.9); }
  else { const src = x.make(ids.indexOf('osc') >= 0 ? ids.indexOf('osc') : 0); x.set_inst(src); x.event(src, 1, 60, 0.9); x.set_fx(0, h); }
  for (let b = 0; b < 24; b++) { x.render(1024); for (const v of new Float32Array(x.memory.buffer, x.out_ptr(), 2048)) { ss += v * v; if (!Number.isFinite(v)) finite = false; } }
  const r = Math.sqrt(ss / 49152);
  const ok = finite && (r > 1e-4 || ['looper', 'vocoder', 'transient', 'comp'].includes(id));
  console.log(ok ? 'ok  ' : 'FAIL', id.padEnd(12), r.toFixed(4));
  if (!ok) bad++;
  const src = x.mod_kind(i) ? ids.length : -1;
  x.set_fx(0, -1); x.set_inst(-1); x.unmake(h);
  for (let k = 0; k < 16; k++) if (k !== h) x.unmake(k);   // and the test source
}
for (const id of need) if (!ids.includes(id)) { console.log('FAIL missing', id); bad++; }
console.log(`${ids.length} modules, ${bad} failed`);
process.exit(bad ? 1 : 0);
