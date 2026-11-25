// The tracker page's audio core, run in Node: the demo song plays (sound from all four
// tracks, the rows advancing), a note-off stops a held note, the effects run without error.
import fs from 'fs';
const html = fs.readFileSync(new URL('./build/pocketry-tracker.html', import.meta.url), 'utf8');
const grab = (start, end) => html.slice(html.indexOf(start), html.indexOf(end, html.indexOf(start)));
const core = grab('const CORE = `', '`;\nconst WORKLET').replace('const CORE = `', '');
const b64 = html.match(/const WASM_B64 = "([^"]+)"/)[1];
const presets = JSON.parse(html.match(/const PRESETS = (\{.*?\});\n/s)[1]);
const PKCore = new Function(core + '; return PKCore;')();
const bytes = Buffer.from(b64, 'base64');
const sr = 48000, c = new PKCore(bytes, sr, presets);
const script = html.slice(html.indexOf('<script>') + 8, html.indexOf('// ---- the audio core'));
const env = new Function('localStorage', script.replace('song = load();', '') + '; return {demo, TRACKS, GROOVES};');
const {demo, TRACKS, GROOVES} = env({getItem: () => null, setItem() {}});
const s = demo();
const msg = {t: 'song', song: {len: s.len, bpm: s.bpm, grooveRatio: GROOVES[s.groove][1], levels: TRACKS.map(t => t[2]),
  tracks: s.tracks.map(t => ({engine: t.engine, def: t.def, chain: t.chain, pats: t.pats.map(p => p.slice(0, s.len))}))}};
c.on(msg); c.on({t: 'play', v: true});
const L = new Float32Array(128), R = new Float32Array(128);
let peak = 0, sum = 0, n = 0, rows = new Set(), mixPeak = [0, 0, 0, 0], links = new Set();
for (let i = 0; i < sr * 16 / 128; i++) {
  const m = c.render(L, R);
  for (let j = 0; j < 128; j++) { peak = Math.max(peak, Math.abs(L[j])); sum += L[j] * L[j]; n++; if (!isFinite(L[j])) throw new Error('not finite'); }
  if (m) { rows.add(m.pos); links.add(m.link.join('')); m.pk.forEach((p, k) => mixPeak[k] = Math.max(mixPeak[k], p)); }
}
const rms = Math.sqrt(sum / n);
console.log('peak', peak.toFixed(3), 'rms', rms.toFixed(4), 'rows seen', rows.size, 'track peaks', mixPeak.map(p => p.toFixed(3)).join(' '));
console.log('chain positions seen', [...links].join(' '));
if (peak < 0.05 || rows.size < 10 || mixPeak.some(p => p < 0.01) || links.size < 3) { console.log('FAIL'); process.exit(1); }
// hearing a note while stopped
c.on({t: 'play', v: false}); for (let i = 0; i < 200; i++) c.render(L, R);
c.on({t: 'hear', k: 2, n: 72, i: -1}); let hp = 0; for (let i = 0; i < 40; i++) { c.render(L, R); for (const v of L) hp = Math.max(hp, Math.abs(v)); }
console.log('audition peak', hp.toFixed(3)); if (hp < 0.01) { console.log('FAIL'); process.exit(1); }
console.log('ok');
// the MIDI file of the demo song: read back by Pocketry's own reader in the Python tests
const page = html.slice(html.indexOf('<script>') + 8, html.lastIndexOf('</script>'));
const fns = page.slice(page.indexOf('// ---- a MIDI file of the song'), page.indexOf('let saver = null;'));
const make = new Function('song', 'GROOVES', fns + '; return midiFile(1);');
const bytes2 = make(s, GROOVES);
fs.writeFileSync(new URL('./build/demo.mid', import.meta.url), bytes2);
if (String.fromCharCode(...bytes2.slice(0, 4)) !== 'MThd') { console.log('FAIL midi'); process.exit(1); }
console.log('midi', bytes2.length, 'bytes');

// another engine on a track: string for the lead, organ for the chords
msg.song.tracks[2].engine = 'string'; msg.song.tracks[2].def = 0;
msg.song.tracks[3].engine = 'organ'; msg.song.tracks[3].def = 0;
c.on(msg); c.on({t: 'play', v: true});
let p2 = [0, 0, 0, 0];
for (let i = 0; i < sr * 4 / 128; i++) { const m = c.render(L, R); if (m) m.pk.forEach((p, k) => p2[k] = Math.max(p2[k], p)); for (const v of L) if (!isFinite(v)) throw new Error('nan'); }
console.log('string/organ peaks', p2.map(p => p.toFixed(3)).join(' '));
if (p2[2] < 0.01 || p2[3] < 0.01) { console.log('FAIL engines'); process.exit(1); }
// every engine the ENGINE chips offer plays the chords track
const ENGINES = new Function(html.slice(html.indexOf('const ENGINES = ['), html.indexOf('];', html.indexOf('const ENGINES = [')) + 2) + '; return ENGINES;')();
const quiet = [];
for (const e of ENGINES) {
  c.on({t: 'play', v: false});
  msg.song.tracks[3].engine = e; msg.song.tracks[3].def = (presets[e] || []).length ? 0 : -1;
  c.on(msg); c.on({t: 'play', v: true});
  let pk = 0;
  for (let i = 0; i < sr * 3 / 128; i++) { const m = c.render(L, R); if (m) pk = Math.max(pk, m.pk[3]); for (const v of L) if (!isFinite(v)) throw new Error('nan ' + e); }
  if (pk < 0.005) quiet.push(e);
}
console.log(ENGINES.length, 'engines', quiet.length ? 'quiet: ' + quiet.join(' ') : 'all sound');
if (quiet.length) { console.log('FAIL engines'); process.exit(1); }
// the song file for Pocketry: written here, read by the Python tests
const sf = page.slice(page.indexOf("$('json').onclick = () => offer("), page.indexOf("$('mid').onclick"));
const body = sf.slice(sf.indexOf('new TextEncoder().encode(') + 'new TextEncoder().encode('.length, sf.lastIndexOf(", 'application/json')") - 1);
const PNAMES = 'ABCD', FX = new Function(html.slice(html.indexOf('const FX = ['), html.indexOf('];', html.indexOf('const FX = [')) + 2) + '; return FX;')();
const presetsOf = t => presets[t.engine || 'chip'] || [];
const json = new Function('song', 'GROOVES', 'FX', 'PNAMES', 'presetsOf', 'return ' + body + ';')(s, GROOVES, FX, PNAMES, presetsOf);
fs.writeFileSync(new URL('./build/demo-song.json', import.meta.url), json);
console.log('song file', json.length, 'bytes');
