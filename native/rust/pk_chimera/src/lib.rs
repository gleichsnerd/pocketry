//! pk_chimera: CHIMERA (github.com/jamesondh/chimera-vocal-synth, MIT, Jameson Hodge), a voice
//! made by simulating air through a throat, mouth and nose, as a Pocketry module, plus calls that
//! speak or sing text into a buffer.
//!
//! The module "voice" plays one voice (the last key held wins, as a singer would): the keys set
//! its pitch and open its breath, VOWEL A / VOWEL B / MORPH shape the mouth between two calibrated
//! vowels, NASAL opens the nose, and the source controls are the engine's own. BODY switches
//! between the three bodies; all three are built when the module is created, so switching on the
//! audio thread allocates nothing.
//!
//! Text: `pk_chimera_load_dict` (the CMU dictionary as text, optional: without it words are read
//! by letter-to-sound rules), then `pk_chimera_say` or `pk_chimera_sing`, which allocate and take
//! longer than real time on slow machines: call them off the audio thread. Free what they return
//! with `pk_chimera_free`.

use std::ffi::{CStr, c_char, c_int, c_void};
use std::sync::{Arc, Mutex, OnceLock};

use chimera::control::score::Gesture;
use chimera::engine::default_f0;

use chimera::anatomy::human::{ArticKey, ArticPatch, BodyMix, BODY_CHILD, BODY_FEMALE, BODY_MALE, HumanBody};
use chimera::engine::Engine;
use chimera::phonetics::beatbox::BeatStep;
use chimera::math::midi_to_hz;
use chimera::phonetics::english::EnglishG2P;
use chimera::phonetics::mandarin::MandarinLexicon;
use chimera::phonetics::planner::{PhraseInput, PlanOptions, plan_phrases, vowel_artic};
use chimera::phonetics::sing::{SongOptions, SungNote, plan_song};
use chimera::phonetics::syllables::{Lang, lyrics_in};
use chimera::voice::human_voice::{HumanVoice, SourcePatch};

// ---- the Pocketry ABI (native/include/pocketry.h, version 3) -----------------------------------
const PK_ABI_VERSION: c_int = 3;
const PK_SOURCE: c_int = 0;
const PK_PARAM_LOG: c_int = 1;
const PK_PARAM_STEPPED: c_int = 2;
const PK_EV_NOTE_ON: c_int = 1;
const PK_EV_NOTE_OFF: c_int = 2;
const PK_EV_ALL_OFF: c_int = 3;
const PK_EV_BEND: c_int = 4;

#[repr(C)]
pub struct PkParamInfo {
    id: *const c_char,
    label: *const c_char,
    unit: *const c_char,
    min: f32,
    max: f32,
    def: f32,
    flags: c_int,
}
unsafe impl Sync for PkParamInfo {}

#[repr(C)]
pub struct PkEvent {
    kind: c_int,
    note: c_int,
    channel: c_int,
    value: f32,
}

#[repr(C)]
pub struct PkCtx {
    sample_rate: f32,
    max_block: c_int,
    bpm: f32,
}

#[repr(C)]
pub struct PkModuleDesc {
    abi: c_int,
    id: *const c_char,
    name: *const c_char,
    kind: c_int,
    num_params: c_int,
    params: *const PkParamInfo,
    create: unsafe extern "C" fn(*const PkCtx) -> *mut c_void,
    destroy: unsafe extern "C" fn(*mut c_void),
    reset: unsafe extern "C" fn(*mut c_void),
    set_param: unsafe extern "C" fn(*mut c_void, c_int, f32),
    process: unsafe extern "C" fn(*mut c_void, *mut f32, c_int),
    load_sample: Option<unsafe extern "C" fn(*mut c_void, *const f32, c_int, f32) -> c_int>,
    readout: Option<unsafe extern "C" fn(*mut c_void, c_int) -> f32>,
    event: Option<unsafe extern "C" fn(*mut c_void, *const PkEvent)>,
}
unsafe impl Sync for PkModuleDesc {}

macro_rules! cs {
    ($s:expr) => {
        concat!($s, "\0").as_ptr() as *const c_char
    };
}
macro_rules! param {
    ($id:expr, $label:expr, $unit:expr, $min:expr, $max:expr, $def:expr, $flags:expr) => {
        PkParamInfo { id: cs!($id), label: cs!($label), unit: cs!($unit), min: $min, max: $max, def: $def, flags: $flags }
    };
}

/// The vowels the VOWEL controls offer, by name and IPA.
const VOWELS: [&str; 10] = ["i", "ɪ", "ɛ", "æ", "ɑ", "ɔ", "o", "ʊ", "u", "ʌ"];
const BODIES: [BodyMix; 3] = [BodyMix::MALE, BodyMix::FEMALE, BodyMix::CHILD];

enum P {
    VowelA,
    VowelB,
    Morph,
    Nasal,
    Body,
    Breath,
    Pressed,
    Breathy,
    Bright,
    Rough,
    Vibrato,
    VibRate,
    Glide,
    Level,
    Count,
}
const N: usize = P::Count as usize;

static PARAMS: [PkParamInfo; N] = [
    param!("vowel_a", "VOWEL A", "EE|IH|EH|AE|AH|AW|OH|UU|OO|UH", 0.0, 9.0, 4.0, PK_PARAM_STEPPED),
    param!("vowel_b", "VOWEL B", "EE|IH|EH|AE|AH|AW|OH|UU|OO|UH", 0.0, 9.0, 8.0, PK_PARAM_STEPPED),
    param!("morph", "MORPH", "", 0.0, 1.0, 0.0, 0),
    param!("nasal", "NASAL", "", 0.0, 1.0, 0.0, 0),
    param!("body", "BODY", "MALE|FEMALE|CHILD", 0.0, 2.0, 0.0, PK_PARAM_STEPPED),
    param!("breath", "BREATH", "cmH2O", 2.0, 22.0, 9.0, 0),
    param!("pressed", "PRESSED", "", 0.0, 1.0, 0.55, 0),
    param!("breathy", "BREATHY", "", 0.0, 1.0, 0.15, 0),
    param!("bright", "BRIGHT", "", 0.0, 1.0, 0.5, 0),
    param!("rough", "ROUGH", "", 0.0, 1.0, 0.0, 0),
    param!("vibrato", "VIBRATO", "ct", 0.0, 120.0, 35.0, 0),
    param!("vib_rate", "VIB RATE", "Hz", 3.5, 7.5, 5.5, 0),
    param!("glide", "GLIDE", "ms", 5.0, 600.0, 60.0, PK_PARAM_LOG),
    param!("level", "LEVEL", "", 0.0, 1.0, 0.7, 0),
];

/// What a view can see of a voice, refreshed from the audio thread about 40 times a second
/// (it only tries the lock: a view drawing never makes the audio wait), and what a caller wants
/// it to say next.
const SHAPES: usize = 11;
const SHAPE_POINTS: usize = 512;
struct Shared {
    /// contours, cm: outer wall, inner wall, tongue, velum, upper lip, lower lip, upper teeth,
    /// lower teeth, jaw bone, epiglottis, nasal cavity
    xy: [Vec<f32>; SHAPES],
    /// pitch (Hz), loudness (0..1), body, speaking (1) or not, keys held
    info: [f32; 5],
    /// gestures to start saying, and spent lists for the caller to free (not the audio thread)
    say: Option<Vec<Gesture>>,
    spent: Vec<Vec<Gesture>>,
}

fn registry() -> &'static Mutex<Vec<(i32, Arc<Mutex<Shared>>)>> {
    static R: OnceLock<Mutex<Vec<(i32, Arc<Mutex<Shared>>)>>> = OnceLock::new();
    R.get_or_init(|| Mutex::new(Vec::new()))
}

fn shared_of(id: i32) -> Option<Arc<Mutex<Shared>>> {
    registry().lock().unwrap().iter().find(|(i, _)| *i == id).map(|(_, s)| s.clone())
}

/// Copy the tract's outlines into the views' snapshot (no allocation: the vectors have room).
fn publish_shapes(engine: &Engine, sh: &mut Shared) {
    if let Some(f) = engine.voice().airway.frame.as_ref() {
        let parts: [&Vec<chimera::anatomy::geom::Vec2>; SHAPES] = [&f.outer, &f.inner, &f.tongue, &f.velum,
            &f.upper_lip, &f.lower_lip, &f.upper_teeth, &f.lower_teeth, &f.jaw_bone, &f.epiglottis, &f.nasal_cavity];
        for (dst, src) in sh.xy.iter_mut().zip(parts) {
            dst.clear();
            for p in src.iter().take(SHAPE_POINTS) {
                dst.push(p.x as f32);
                dst.push(p.y as f32);
            }
        }
    }
}

fn new_shared() -> (i32, Arc<Mutex<Shared>>) {
    static NEXT: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(1);
    let id = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let shared = Arc::new(Mutex::new(Shared {
        xy: std::array::from_fn(|_| Vec::with_capacity(2 * SHAPE_POINTS)),
        info: [0.0; 5],
        say: None,
        spent: Vec::with_capacity(16),
    }));
    registry().lock().unwrap().push((id, shared.clone()));
    (id, shared)
}

struct Voice {
    engine: Engine,
    id: i32,
    shared: Arc<Mutex<Shared>>,
    since_show: usize,
    loud: f32,
    speaking_until: f64,
    spares: [Option<Box<HumanVoice>>; 3],
    body: usize,
    p: [f32; N],
    applied: [f32; N],
    vowels: [[ArticPatch; 10]; 3],
    keys: Vec<(i32, f32)>,
    bend: f32,
    scratch: Vec<f32>,
    level_now: f32,
    sleep: Sleep,
    up: Up,
}

fn vowel_patch(ipa: &str, body: BodyMix) -> ArticPatch {
    vowel_artic(ipa, body).unwrap_or_default()
}

impl Voice {
    fn new(host_sr: f64, max_block: usize) -> Voice {
        let up = Up::new(divider(host_sr), host_sr, max_block);
        let sr = up.engine_sr();
        let engine = Engine::new(sr);
        let spares = [None, Some(Engine::prepare_voice(sr, BodyMix::FEMALE)), Some(Engine::prepare_voice(sr, BodyMix::CHILD))];
        let vowels = BODIES.map(|b| VOWELS.map(|v| vowel_patch(v, b)));
        let (id, shared) = new_shared();
        let mut v = Voice {
            engine,
            id,
            shared,
            since_show: 0,
            loud: 0.0,
            speaking_until: 0.0,
            spares,
            body: 0,
            p: std::array::from_fn(|i| PARAMS[i].def),
            applied: [f32::NAN; N],
            vowels,
            keys: Vec::with_capacity(128),
            bend: 0.0,
            sleep: Sleep::default(),
            scratch: vec![0.0; max_block.max(128)],
            level_now: 0.0,
            up,
        };
        v.apply();
        // let the airway settle into its first posture before anyone hears it (it moves there
        // from neutral, which is audible as a faint puff)
        let mut quiet = vec![0f32; (sr * 0.25) as usize];
        v.engine.render(&mut quiet);
        v
    }

    fn changed(&self, k: P) -> bool {
        let i = k as usize;
        self.p[i] != self.applied[i]
    }

    /// Hand the controls to the engine, only those that moved.
    fn apply(&mut self) {
        let body = (self.p[P::Body as usize].round() as usize).min(2);
        if body != self.body {
            if let Some(mut next) = self.spares[body].take() {
                self.engine.install_voice(&mut next, BODIES[body]);
                self.spares[self.body] = Some(next);
                self.body = body;
                self.applied = [f32::NAN; N]; // the new voice hears everything again
                self.pitch();                 // and the note being sung (it starts at its own pitch)
            }
        }
        if self.changed(P::VowelA) || self.changed(P::VowelB) || self.changed(P::Morph) || self.changed(P::Nasal) || self.changed(P::Body) {
            let a = (self.p[P::VowelA as usize].round() as usize).min(9);
            let b = (self.p[P::VowelB as usize].round() as usize).min(9);
            let m = self.p[P::Morph as usize] as f64;
            let mut patch = ArticPatch::blend(&[(1.0 - m, self.vowels[self.body][a]), (m, self.vowels[self.body][b])]);
            patch.set(ArticKey::Velum, -0.15 + 0.75 * self.p[P::Nasal as usize] as f64);
            self.engine.set_artic(&patch, None);
        }
        let src = [P::Breath, P::Pressed, P::Breathy, P::Bright, P::Rough, P::Vibrato, P::VibRate, P::Glide];
        if src.into_iter().any(|k| self.changed(k)) {
            let g = |k: P| self.p[k as usize] as f64;
            self.engine.set_source(&SourcePatch {
                pressure: Some(g(P::Breath)),
                tension: Some(g(P::Pressed)),
                breathiness: Some(g(P::Breathy)),
                brightness: Some(g(P::Bright)),
                roughness: Some(g(P::Rough)),
                vibrato_depth: Some(g(P::Vibrato)),
                vibrato_rate: Some(g(P::VibRate)),
                glide: Some(g(P::Glide) * 0.001),
                ..Default::default()
            });
        }
        self.applied = self.p;
    }

    fn pitch(&mut self) {
        if let Some(&(note, _)) = self.keys.last() {
            self.engine.set_source(&SourcePatch { f0: Some(midi_to_hz(note as f64)), voiced: Some(true), ..Default::default() });
        }
        self.engine.set_gate(if self.keys.is_empty() { 0.0 } else { 1.0 });
    }

    fn event(&mut self, ev: &PkEvent) {
        self.sleep.wake();
        match ev.kind {
            PK_EV_NOTE_ON => {
                self.keys.retain(|k| k.0 != ev.note);
                if self.keys.len() < self.keys.capacity() {
                    self.keys.push((ev.note, ev.value));
                }
                self.pitch();
            }
            PK_EV_NOTE_OFF => {
                self.keys.retain(|k| k.0 != ev.note);
                self.pitch();
            }
            PK_EV_ALL_OFF => {
                self.keys.clear();
                self.pitch();
            }
            PK_EV_BEND => {
                self.bend = ev.value;
                self.engine.set_bend(2f64.powf(ev.value as f64 / 12.0));
            }
            _ => {}
        }
    }

    /// Hand the views a fresh picture, and start any speech waiting. Never blocks.
    fn exchange(&mut self, frames: usize) {
        self.since_show += frames;
        if self.since_show < (self.up.host_sr / 40.0) as usize {
            return;
        }
        let Ok(mut sh) = self.shared.try_lock() else { return };
        self.since_show = 0;
        if let Some(g) = sh.say.take() {
            let at = self.engine.schedule(&g, 0.03, true);
            self.speaking_until = at + g.iter().fold(0.0f64, |e, x| e.max(x.t1)) + 0.2;
            if sh.spent.len() < sh.spent.capacity() {
                sh.spent.push(g); // freed by the next caller, not here
            } else {
                std::mem::forget(g); // never free on the audio thread (and this cannot really happen)
            }
        }
        publish_shapes(&self.engine, &mut sh);
        let voice = self.engine.voice();
        let clock = voice.clock;
        sh.info = [voice.source.f0 as f32, self.loud.min(1.0), self.body as f32,
                   if clock < self.speaking_until { 1.0 } else { 0.0 }, self.keys.len() as f32];
    }

    fn process(&mut self, io: &mut [f32]) {
        self.apply();
        self.exchange(io.len() / 2);
        let frames = io.len() / 2;
        let busy = !self.keys.is_empty() || self.engine.voice().clock < self.speaking_until;
        if busy {
            self.sleep.wake();
        }
        if self.sleep.asleep {
            self.loud = 0.0;
            return;
        }
        let mut peak = 0f32;
        let vel = self.keys.last().map_or(1.0, |k| k.1);
        let target = self.p[P::Level as usize] * (0.5 + 0.5 * vel);
        let mut done = 0;
        while done < frames {
            let n = (frames - done).min(self.scratch.len());
            let buf = &mut self.scratch[..n];
            self.up.render(&mut self.engine, buf);
            for (i, x) in buf.iter().enumerate() {
                let a = x.abs() * 4.0;
                self.loud += (a - self.loud) * if a > self.loud { 0.01 } else { 0.0005 };
                self.level_now += (target - self.level_now) * 0.002;
                let y = x * self.level_now;
                peak = peak.max(y.abs());
                io[2 * (done + i)] += y;
                io[2 * (done + i) + 1] += y;
            }
            done += n;
        }
        self.sleep.after(peak, frames, !busy, self.up.host_sr);
    }
}

unsafe extern "C" fn create(ctx: *const PkCtx) -> *mut c_void {
    let ctx = unsafe { &*ctx };
    let v = Box::new(Voice::new(ctx.sample_rate as f64, ctx.max_block.max(1) as usize));
    Box::into_raw(v) as *mut c_void
}
unsafe extern "C" fn destroy(s: *mut c_void) {
    let v = unsafe { Box::from_raw(s as *mut Voice) };
    registry().lock().unwrap().retain(|(i, _)| *i != v.id);
    drop(v);
}
unsafe extern "C" fn reset(s: *mut c_void) {
    let v = unsafe { &mut *(s as *mut Voice) };
    v.keys.clear();
    v.up.reset();
    v.sleep.wake();
    v.engine.stop_speech();
    v.engine.set_gate(0.0);
    v.level_now = v.p[P::Level as usize];
}
unsafe extern "C" fn set_param(s: *mut c_void, i: c_int, x: f32) {
    let v = unsafe { &mut *(s as *mut Voice) };
    if (0..N as c_int).contains(&i) {
        v.p[i as usize] = x;
    }
}
unsafe extern "C" fn process(s: *mut c_void, io: *mut f32, frames: c_int) {
    let v = unsafe { &mut *(s as *mut Voice) };
    let io = unsafe { std::slice::from_raw_parts_mut(io, 2 * frames.max(0) as usize) };
    v.process(io);
}
unsafe extern "C" fn event(s: *mut c_void, ev: *const PkEvent) {
    let v = unsafe { &mut *(s as *mut Voice) };
    v.event(unsafe { &*ev });
}
unsafe extern "C" fn readout(s: *mut c_void, what: c_int) -> f32 {
    let v = unsafe { &*(s as *mut Voice) };
    match what {
        0 => v.keys.last().map_or(-1.0, |k| k.0 as f32), // the note being sung, -1 for none
        1 => v.body as f32,
        2 => v.id as f32, // which voice: for pk_chimera_shape, pk_chimera_info and pk_chimera_tell
        _ => 0.0,
    }
}

static DESC: PkModuleDesc = PkModuleDesc {
    abi: PK_ABI_VERSION,
    id: cs!("voice"),
    name: cs!("Voice (CHIMERA)"),
    kind: PK_SOURCE,
    num_params: N as c_int,
    params: &PARAMS as *const PkParamInfo,
    create,
    destroy,
    reset,
    set_param,
    process,
    load_sample: None,
    readout: Some(readout),
    event: Some(event),
};

// ---- a lighter rate ------------------------------------------------------------------------
/// A tract simulation costs about the square of its sample rate (more sections, each run more
/// often), so a module may run its engine at a half or a third of the host's rate and bring the
/// result up with a polyphase low-pass: about 3x (half) or 7x (third) cheaper, losing only the top
/// of the air noise. `pk_chimera_set_divider` (or PK_CHIMERA_RATE=full|half|third) chooses for
/// modules created after it; by default half on ARM handhelds, full elsewhere.
static DIVIDER: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(0);

#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_set_divider(d: c_int) {
    DIVIDER.store(d.clamp(0, 3), std::sync::atomic::Ordering::Relaxed);
}

/// The divider a module created now at `host_sr` uses (never below 16 kHz).
fn divider(host_sr: f64) -> usize {
    let mut d = DIVIDER.load(std::sync::atomic::Ordering::Relaxed);
    if d == 0 {
        d = match std::env::var("PK_CHIMERA_RATE").as_deref() {
            Ok("full") => 1,
            Ok("half") => 2,
            Ok("third") => 3,
            _ => if cfg!(target_arch = "aarch64") || cfg!(target_arch = "arm") { 2 } else { 1 },
        };
    }
    let mut d = d.max(1) as usize;
    while d > 1 && host_sr / (d as f64) < 15999.0 {
        d -= 1;
    }
    d
}

#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_divider(host_sr: f32) -> c_int {
    divider(host_sr as f64) as c_int
}

const TAPS: usize = 16; // per phase

/// Renders an engine at host_sr / d and hands out host-rate samples.
struct Up {
    d: usize,
    host_sr: f64,
    h: Vec<f32>,
    hist: [f32; TAPS],
    at: usize,
    low: Vec<f32>,
    pend: [f32; 3],
    npend: usize,
    next: usize,
}

impl Up {
    fn new(d: usize, host_sr: f64, max_block: usize) -> Up {
        let len = d * TAPS;
        let fc = 0.45 / d as f64; // cycles per host sample: just under the low rate's Nyquist
        let mid = (len as f64 - 1.0) / 2.0;
        let mut h: Vec<f32> = (0..len).map(|j| {
            let x = j as f64 - mid;
            let sinc = if x.abs() < 1e-9 { 2.0 * fc } else { (2.0 * std::f64::consts::PI * fc * x).sin() / (std::f64::consts::PI * x) };
            let w = 0.42 - 0.5 * (2.0 * std::f64::consts::PI * (j as f64 + 0.5) / len as f64).cos()
                + 0.08 * (4.0 * std::f64::consts::PI * (j as f64 + 0.5) / len as f64).cos();
            (sinc * w) as f32
        }).collect();
        let sum: f32 = h.iter().sum();
        for c in h.iter_mut() {
            *c *= d as f32 / sum; // each phase passes the low band at unity
        }
        Up { d, host_sr, h, hist: [0.0; TAPS], at: 0, low: vec![0.0; max_block.max(128) / d + 2], pend: [0.0; 3], npend: 0, next: 0 }
    }

    /// The engine's sample rate for this divider.
    fn engine_sr(&self) -> f64 {
        self.host_sr / self.d as f64
    }

    fn render(&mut self, e: &mut Engine, out: &mut [f32]) {
        if self.d == 1 {
            e.render(out);
            return;
        }
        let mut o = 0;
        while o < out.len() && self.next < self.npend {
            out[o] = self.pend[self.next];
            self.next += 1;
            o += 1;
        }
        if o == out.len() {
            return;
        }
        self.npend = 0; // the queue is empty here: anything left over now starts it
        self.next = 0;
        let d = self.d;
        while o < out.len() {
            let want = (out.len() - o).div_ceil(d).min(self.low.len());
            e.render(&mut self.low[..want]);
            for i in 0..want {
                self.at = (self.at + 1) % TAPS;
                self.hist[self.at] = self.low[i];
                for p in 0..d {
                    let mut y = 0f32;
                    let mut idx = self.at;
                    for k in 0..TAPS {
                        y += self.h[p + k * d] * self.hist[idx];
                        idx = if idx == 0 { TAPS - 1 } else { idx - 1 };
                    }
                    if o < out.len() {
                        out[o] = y;
                        o += 1;
                    } else {
                        self.pend[self.npend] = y;
                        self.npend += 1;
                    }
                }
            }
        }
    }

    fn reset(&mut self) {
        self.hist = [0.0; TAPS];
        self.npend = 0;
        self.next = 0;
    }
}

// ---- sleeping while silent -----------------------------------------------------------------
/// A vocal tract costs the same silent as sounding, and most of a set is silence: after half a
/// second of output below -100 dB with nothing held or due, a module stops rendering (adds
/// nothing, costs nothing) until an event or a request wakes it.
#[derive(Default)]
struct Sleep {
    quiet: usize,
    asleep: bool,
}

impl Sleep {
    const FLOOR: f32 = 1e-5;
    fn wake(&mut self) {
        self.quiet = 0;
        self.asleep = false;
    }
    /// After a block: `peak` of what was rendered, `may` whether anything still wants sound.
    fn after(&mut self, peak: f32, frames: usize, may: bool, sample_rate: f64) {
        if peak > Self::FLOOR || !may {
            self.quiet = 0;
            return;
        }
        self.quiet += frames;
        if self.quiet as f64 > sample_rate * 0.5 {
            self.asleep = true;
        }
    }
}

// ---- "critter": CHIMERA's creatures --------------------------------------------------------
/// The creatures in CHIMERA's order of ours: seal, elephant, alligator, songbird.
const CRITTERS: [&str; 4] = ["seal", "elephant", "alligator", "songbird"];
static CRITTER_PARAMS: [PkParamInfo; 3] = [
    param!("species", "SPECIES", "SEAL|ELEPHANT|GATOR|BIRD", 0.0, 3.0, 0.0, PK_PARAM_STEPPED),
    param!("call", "CALL", "1|2|3|4", 0.0, 3.0, 0.0, PK_PARAM_STEPPED),
    param!("level", "LEVEL", "", 0.0, 1.0, 0.8, 0),
];

/// Each creature's loudness brought near the others' (the seal and the bird are quiet).
const CRITTER_GAIN: [f32; 4] = [4.0, 1.0, 1.0, 3.0];

/// Each creature has its own engine, all built at create (switching allocates nothing).
struct Critter {
    engines: Vec<Engine>,
    calls: [usize; 4],
    p: [f32; 3],
    species: usize,
    scratch: Vec<f32>,
    loud: f32,
    level_now: f32,
    last_call: f32,
    sleep: Sleep,
    up: Up,
}

unsafe extern "C" fn critter_create(ctx: *const PkCtx) -> *mut c_void {
    let ctx = unsafe { &*ctx };
    let up = Up::new(divider(ctx.sample_rate as f64), ctx.sample_rate as f64, ctx.max_block.max(1) as usize);
    let sr = up.engine_sr();
    let mut engines = Vec::with_capacity(4);
    let mut calls = [1usize; 4];
    for (i, id) in CRITTERS.iter().enumerate() {
        let mut e = Engine::new(sr);
        let def = chimera::creatures::creature_by_id(id);
        if let Some(d) = def {
            calls[i] = d.calls.len().max(1);
        }
        e.set_creature(def, &[]);
        engines.push(e);
    }
    let c = Critter { engines, calls, p: [0.0, 0.0, 0.8], species: 0, scratch: vec![0.0; ctx.max_block.max(128) as usize],
                      loud: 0.0, level_now: 0.8, last_call: 0.0, sleep: Sleep::default(), up };
    Box::into_raw(Box::new(c)) as *mut c_void
}
unsafe extern "C" fn critter_destroy(s: *mut c_void) {
    drop(unsafe { Box::from_raw(s as *mut Critter) });
}
unsafe extern "C" fn critter_reset(s: *mut c_void) {
    let c = unsafe { &mut *(s as *mut Critter) };
    for e in c.engines.iter_mut() {
        e.stop_call();
        e.set_gate(0.0);
    }
    c.up.reset();
    c.loud = 0.0;
    c.sleep.wake();
}
unsafe extern "C" fn critter_set_param(s: *mut c_void, i: c_int, x: f32) {
    let c = unsafe { &mut *(s as *mut Critter) };
    if (0..3).contains(&i) {
        c.p[i as usize] = x;
    }
    if i == 0 {
        critter_switch(c); // at once, so a key right after a change calls as the new creature
    }
}
fn critter_switch(c: &mut Critter) {
    let sp = (c.p[0].round().max(0.0) as usize).min(3);
    if sp != c.species {
        c.engines[c.species].stop_call();
        c.species = sp;
    }
}
unsafe extern "C" fn critter_event(s: *mut c_void, ev: *const PkEvent) {
    let c = unsafe { &mut *(s as *mut Critter) };
    let ev = unsafe { &*ev };
    critter_switch(c);
    c.sleep.wake();
    if ev.kind == PK_EV_NOTE_ON {
        let sp = c.species;
        let call = (c.p[1].round() as usize).min(c.calls[sp] - 1);
        c.engines[sp].play_call(call, Some(midi_to_hz(ev.note as f64)), Some(ev.value.max(0.05) as f64));
        c.last_call = call as f32;
    } else if ev.kind == PK_EV_ALL_OFF {
        c.engines[c.species].stop_call();
    }
}
unsafe extern "C" fn critter_process(s: *mut c_void, io: *mut f32, frames: c_int) {
    let c = unsafe { &mut *(s as *mut Critter) };
    let io = unsafe { std::slice::from_raw_parts_mut(io, 2 * frames.max(0) as usize) };
    critter_switch(c);
    let n = io.len() / 2;
    if c.sleep.asleep {
        c.loud = 0.0;
        return;
    }
    let mut peak = 0f32;
    let mut done = 0;
    while done < n {
        let k = (n - done).min(c.scratch.len());
        let buf = &mut c.scratch[..k];
        c.up.render(&mut c.engines[c.species], buf);
        for (i, x) in buf.iter().enumerate() {
            let a = x.abs() * 3.0;
            c.loud += (a - c.loud) * if a > c.loud { 0.01 } else { 0.0004 };
            c.level_now += (c.p[2] - c.level_now) * 0.002;
            let y = x * c.level_now * CRITTER_GAIN[c.species];
            peak = peak.max(y.abs());
            io[2 * (done + i)] += y;
            io[2 * (done + i) + 1] += y;
        }
        done += k;
    }
    let sr = c.up.host_sr;
    c.sleep.after(peak, n, true, sr);
}
unsafe extern "C" fn critter_readout(s: *mut c_void, what: c_int) -> f32 {
    let c = unsafe { &*(s as *mut Critter) };
    match what {
        0 => c.species as f32,
        1 => c.loud.min(1.0),
        2 => c.last_call,
        3 => c.calls[c.species] as f32,
        _ => 0.0,
    }
}
static CRITTER_DESC: PkModuleDesc = PkModuleDesc {
    abi: PK_ABI_VERSION,
    id: cs!("critter"),
    name: cs!("Critters (CHIMERA)"),
    kind: PK_SOURCE,
    num_params: 3,
    params: &CRITTER_PARAMS as *const PkParamInfo,
    create: critter_create,
    destroy: critter_destroy,
    reset: critter_reset,
    set_param: critter_set_param,
    process: critter_process,
    load_sample: None,
    readout: Some(critter_readout),
    event: Some(critter_event),
};

/// The name of a creature's call, for the screen (NUL-terminated, lives as long as the library).
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_call_name(species: c_int, call: c_int) -> *const c_char {
    static NAMES: OnceLock<Vec<Vec<std::ffi::CString>>> = OnceLock::new();
    let names = NAMES.get_or_init(|| {
        CRITTERS.iter().map(|id| match chimera::creatures::creature_by_id(id) {
            Some(d) => d.calls.iter().map(|c| std::ffi::CString::new(c.name).unwrap_or_default()).collect(),
            None => Vec::new(),
        }).collect()
    });
    names.get(species.max(0) as usize).and_then(|v| v.get(call.max(0) as usize)).map_or(std::ptr::null(), |c| c.as_ptr())
}

// ---- "mouth": CHIMERA's mouth drums ----------------------------------------------------------
/// The sounds, from the key C2 (36) up: kick, hi-hat, open hat, snare, rimshot, inward snare,
/// tongue click, lip pop, crash, and the hum, which follows the key (any key above B2 hums).
const MOUTH_IDS: [&str; 10] = ["B", "t", "tss", "Pf", "K", "^K", "!", "P!", "kch", "m"];
static MOUTH_PARAMS: [PkParamInfo; 2] = [
    param!("level", "LEVEL", "", 0.0, 1.0, 0.8, 0),
    param!("hum_from", "HUM FROM", "note", 36.0, 84.0, 47.0, PK_PARAM_STEPPED),
];
struct Mouth {
    engine: Engine,
    id: i32,
    shared: Arc<Mutex<Shared>>,
    p: [f32; 2],
    scratch: Vec<f32>,
    since_show: usize,
    loud: f32,
    level_now: f32,
    sleep: Sleep,
    up: Up,
}
unsafe extern "C" fn mouth_create(ctx: *const PkCtx) -> *mut c_void {
    let ctx = unsafe { &*ctx };
    let (id, shared) = new_shared();
    let up = Up::new(divider(ctx.sample_rate as f64), ctx.sample_rate as f64, ctx.max_block.max(1) as usize);
    let mut engine = Engine::new(up.engine_sr());
    let mut quiet = vec![0f32; (up.engine_sr() * 0.25) as usize];
    engine.render(&mut quiet);
    let m = Mouth { engine, id, shared, p: [0.8, 47.0], scratch: vec![0.0; ctx.max_block.max(128) as usize],
                    since_show: 0, loud: 0.0, level_now: 0.8, sleep: Sleep::default(), up };
    Box::into_raw(Box::new(m)) as *mut c_void
}
unsafe extern "C" fn mouth_destroy(s: *mut c_void) {
    let m = unsafe { Box::from_raw(s as *mut Mouth) };
    registry().lock().unwrap().retain(|(i, _)| *i != m.id);
    drop(m);
}
unsafe extern "C" fn mouth_reset(s: *mut c_void) {
    let m = unsafe { &mut *(s as *mut Mouth) };
    m.engine.stop_speech();
    m.up.reset();
    m.loud = 0.0;
    m.sleep.wake();
}
unsafe extern "C" fn mouth_set_param(s: *mut c_void, i: c_int, x: f32) {
    let m = unsafe { &mut *(s as *mut Mouth) };
    if (0..2).contains(&i) {
        m.p[i as usize] = x;
    }
}
unsafe extern "C" fn mouth_event(s: *mut c_void, ev: *const PkEvent) {
    let m = unsafe { &mut *(s as *mut Mouth) };
    let ev = unsafe { &*ev };
    if ev.kind != PK_EV_NOTE_ON {
        return;
    }
    m.sleep.wake();
    let hum_from = m.p[1].round() as i32;
    let mut step = if ev.note >= hum_from {
        let mut st = BeatStep::new("m");
        st.note = Some(ev.note as f64);
        st
    } else {
        BeatStep::new(MOUTH_IDS[((ev.note - 36).rem_euclid(9)) as usize])
    };
    step.accent = Some(ev.value as f64);
    m.engine.beat_hit(&step);
}
unsafe extern "C" fn mouth_process(s: *mut c_void, io: *mut f32, frames: c_int) {
    let m = unsafe { &mut *(s as *mut Mouth) };
    let io = unsafe { std::slice::from_raw_parts_mut(io, 2 * frames.max(0) as usize) };
    let n = io.len() / 2;
    m.since_show += n;
    if m.since_show >= (m.up.host_sr / 40.0) as usize {
        if let Ok(mut sh) = m.shared.try_lock() {
            m.since_show = 0;
            publish_shapes(&m.engine, &mut sh);
            sh.info = [m.engine.voice().source.f0 as f32, m.loud.min(1.0), 0.0, 0.0, 0.0];
        }
    }
    if m.sleep.asleep {
        m.loud = 0.0;
        return;
    }
    let mut peak = 0f32;
    let mut done = 0;
    while done < n {
        let k = (n - done).min(m.scratch.len());
        let buf = &mut m.scratch[..k];
        m.up.render(&mut m.engine, buf);
        for (i, x) in buf.iter().enumerate() {
            let a = x.abs() * 4.0;
            m.loud += (a - m.loud) * if a > m.loud { 0.02 } else { 0.0008 };
            m.level_now += (m.p[0] - m.level_now) * 0.002;
            let y = x * m.level_now * 3.0; // mouth drums are quiet next to a sung voice
            peak = peak.max(y.abs());
            io[2 * (done + i)] += y;
            io[2 * (done + i) + 1] += y;
        }
        done += k;
    }
    let sr = m.up.host_sr;
    m.sleep.after(peak, n, true, sr);
}
unsafe extern "C" fn mouth_readout(s: *mut c_void, what: c_int) -> f32 {
    let m = unsafe { &*(s as *mut Mouth) };
    match what {
        1 => m.loud.min(1.0),
        2 => m.id as f32,
        _ => 0.0,
    }
}
static MOUTH_DESC: PkModuleDesc = PkModuleDesc {
    abi: PK_ABI_VERSION,
    id: cs!("mouth"),
    name: cs!("Mouth drums (CHIMERA)"),
    kind: PK_SOURCE,
    num_params: 2,
    params: &MOUTH_PARAMS as *const PkParamInfo,
    create: mouth_create,
    destroy: mouth_destroy,
    reset: mouth_reset,
    set_param: mouth_set_param,
    process: mouth_process,
    load_sample: None,
    readout: Some(mouth_readout),
    event: Some(mouth_event),
};

#[unsafe(no_mangle)]
pub extern "C" fn pk_module_entry(index: c_int) -> *const PkModuleDesc {
    match index {
        0 => &DESC,
        1 => &CRITTER_DESC,
        2 => &MOUTH_DESC,
        _ => std::ptr::null(),
    }
}

// ---- text: speak and sing into a buffer ------------------------------------------------------
fn g2p() -> &'static Mutex<EnglishG2P> {
    static G: OnceLock<Mutex<EnglishG2P>> = OnceLock::new();
    G.get_or_init(|| Mutex::new(EnglishG2P::new()))
}

fn body_of(i: c_int) -> (HumanBody, &'static str, f64) {
    match i {
        1 => (BODY_FEMALE, "female", 205.0),
        2 => (BODY_CHILD, "child", 250.0),
        _ => (BODY_MALE, "male", 112.0),
    }
}

fn hand_over(mut out: Vec<f32>, dst: *mut *mut f32) -> c_int {
    out.shrink_to_fit();
    let n = out.len();
    let mut b = out.into_boxed_slice();
    unsafe { *dst = b.as_mut_ptr() };
    std::mem::forget(b);
    n as c_int
}

fn text_arg(p: *const c_char) -> Option<String> {
    if p.is_null() {
        return None;
    }
    unsafe { CStr::from_ptr(p) }.to_str().ok().map(str::to_owned)
}

/// The CMU dictionary as text ("word\tPHONES" lines). Optional; returns 0.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_load_dict(text: *const c_char) -> c_int {
    match text_arg(text) {
        Some(t) => {
            g2p().lock().unwrap().load_dict(&t);
            0
        }
        None => -1,
    }
}

/// Speak English `text` with `body` (0 male, 1 female, 2 child), its pitch scaled by `pitch`
/// (1: the body's own). Writes a new mono buffer to `*out` and returns its length in frames
/// (negative: an error). Not for the audio thread.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_say(text: *const c_char, body: c_int, sample_rate: f32, pitch: f32, out: *mut *mut f32) -> c_int {
    let Some(text) = text_arg(text) else { return -1 };
    if out.is_null() || sample_rate <= 0.0 {
        return -1;
    }
    let (b, name, f0) = body_of(body);
    let f0 = f0 * (pitch.max(0.1) as f64);
    let fs = sample_rate as f64;
    let phrases = g2p().lock().unwrap().to_phrases(&text);
    let inputs: Vec<PhraseInput> = phrases
        .iter()
        .map(|p| PhraseInput { segments: p.segments.clone(), intonation: Some(p.intonation), pause: Some(p.pause) })
        .collect();
    let plan = plan_phrases(&inputs, &PlanOptions { body: name.into(), t0: 0.05, f0: Some(f0), ..Default::default() });
    let mut voice = HumanVoice::new(fs, b, 2);
    voice.set_source(&SourcePatch::f0(f0));
    voice.schedule(&plan.gestures);
    let mut buf = vec![0f32; (fs * (plan.end + 0.3)).round() as usize];
    for block in buf.chunks_mut(128) {
        voice.render(block);
    }
    hand_over(buf, out)
}

/// Sing `lyrics` (English, one syllable per note) on `count` notes: `notes` holds pairs of
/// (MIDI note, length in beats), a note <= 0 being a rest, at `bpm`. Returns frames written to
/// `*out`, or a negative number: -2 when the syllables and the notes do not match.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_sing(lyrics: *const c_char, notes: *const f32, count: c_int, bpm: f32, body: c_int,
                                  sample_rate: f32, out: *mut *mut f32) -> c_int {
    let Some(lyrics) = text_arg(lyrics) else { return -1 };
    if notes.is_null() || count <= 0 || bpm <= 0.0 || out.is_null() {
        return -1;
    }
    let raw = unsafe { std::slice::from_raw_parts(notes, 2 * count as usize) };
    let (b, name, _) = body_of(body);
    let fs = sample_rate as f64;
    let syl = {
        let g = g2p().lock().unwrap();
        lyrics_in(&lyrics, &*g, &MandarinLexicon::new(), Lang::En)
    };
    let sounding = raw.chunks(2).filter(|n| n[0] > 0.0).count();
    if syl.len() != sounding {
        return -2;
    }
    let bpm = bpm as f64;
    let beat = 60.0 / bpm;
    let first = raw.chunks(2).find(|n| n[0] > 0.0).map_or(60.0, |n| n[0] as f64);
    let mut v = HumanVoice::new(fs, b, 2);
    v.set_source(&SourcePatch { f0: Some(midi_to_hz(first)), voiced: Some(true), pressure: Some(9.0), tension: Some(0.55), ..Default::default() });
    let (mut t, mut k, mut end, mut start) = (0.2f64, 0usize, 0.0f64, 0.2f64);
    let mut phrase: Vec<SungNote> = Vec::new();
    let mut flush = |phrase: &mut Vec<SungNote>, start: f64, v: &mut HumanVoice| {
        if !phrase.is_empty() {
            let plan = plan_song(phrase, &SongOptions { body: name.into(), bpm, t0: start, vibrato: 35.0, ..Default::default() });
            v.schedule(&plan.gestures);
            end = end.max(plan.end);
            phrase.clear();
        }
    };
    for n in raw.chunks(2) {
        if n[0] > 0.0 {
            if phrase.is_empty() {
                start = t;
            }
            phrase.push(SungNote { midi: n[0] as f64, beats: n[1] as f64, syl: syl[k].clone() });
            k += 1;
        } else {
            flush(&mut phrase, start, &mut v);
        }
        t += n[1] as f64 * beat;
    }
    flush(&mut phrase, start, &mut v);
    let mut buf = vec![0f32; (fs * (end + 0.4)).round() as usize];
    for block in buf.chunks_mut(128) {
        v.render(block);
    }
    hand_over(buf, out)
}

/// Copy contour `which` (see Shared) of voice `id` into `xy` as x, y pairs (cm); returns the
/// number of points (at most `max`), or -1 for no such voice.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_shape(id: c_int, which: c_int, xy: *mut f32, max: c_int) -> c_int {
    let Some(sh) = shared_of(id) else { return -1 };
    let sh = sh.lock().unwrap();
    let Some(src) = sh.xy.get(which.max(0) as usize) else { return 0 };
    let n = (src.len() / 2).min(max.max(0) as usize);
    if !xy.is_null() {
        unsafe { std::ptr::copy_nonoverlapping(src.as_ptr(), xy, 2 * n) };
    }
    n as c_int
}

/// Voice `id`'s pitch (Hz), loudness (0..1), body, speaking (1/0) and keys held, into `out[5]`.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_info(id: c_int, out: *mut f32) -> c_int {
    let Some(sh) = shared_of(id) else { return -1 };
    let sh = sh.lock().unwrap();
    if !out.is_null() {
        unsafe { std::ptr::copy_nonoverlapping(sh.info.as_ptr(), out, 5) };
    }
    0
}

/// Make voice `id` say English `text` live, at `rate` (1: normal) and its body's voice scaled by
/// `pitch`. Plans here (allocating, off the audio thread); the voice starts it within ~25 ms.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_tell(id: c_int, text: *const c_char, rate: f32, pitch: f32) -> c_int {
    let Some(text) = text_arg(text) else { return -1 };
    let Some(sh) = shared_of(id) else { return -1 };
    let body = BODIES[(sh.lock().unwrap().info[2] as usize).min(2)];
    let phrases = g2p().lock().unwrap().to_phrases(&text);
    let inputs: Vec<PhraseInput> = phrases
        .iter()
        .map(|p| PhraseInput { segments: p.segments.clone(), intonation: Some(p.intonation), pause: Some(p.pause) })
        .collect();
    let f0 = default_f0(body) * pitch.max(0.1) as f64;
    let plan = plan_phrases(&inputs, &PlanOptions { body, t0: 0.0, rate: Some(rate.max(0.2) as f64), f0: Some(f0), ..Default::default() });
    let mut sh = sh.lock().unwrap();
    sh.spent.clear(); // the lists the voice is done with: freed here, on this thread
    sh.say = Some(plan.gestures.clone());
    0
}

/// Free a buffer from pk_chimera_say or pk_chimera_sing.
#[unsafe(no_mangle)]
pub extern "C" fn pk_chimera_free(data: *mut f32, frames: c_int) {
    if !data.is_null() && frames > 0 {
        drop(unsafe { Box::from_raw(std::ptr::slice_from_raw_parts_mut(data, frames as usize)) });
    }
}
