// Auto-assembled from Hex's rune_hud dot_scope simulation.

use std::f32::consts::{PI, TAU};

pub const MAX_COLUMNS: usize = 96;

pub const MAX_ROWS: usize = 15;

pub const MAX_DOTS: usize = 1024;

pub const PLATE_HEIGHT: f32 = 26.0;

const CRITICAL_DAMPING_TOLERANCE: f32 = 1e-4;

/// Duration + bounce, SwiftUI mapping (`ω = 2π / duration`, `ζ = 1 − bounce`).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Spec {
    pub duration: f32,
    pub bounce: f32,
}

impl Spec {
    pub const fn new(duration: f32, bounce: f32) -> Self {
        Self { duration, bounce }
    }

    /// Constructs a critically damped spring (`bounce = 0`) from its angular frequency `ω` (rad/s).
    pub fn from_omega(omega: f32) -> Self {
        Self {
            duration: std::f32::consts::TAU / omega.max(0.1),
            bounce: 0.0,
        }
    }

    pub fn omega(self) -> f32 {
        std::f32::consts::TAU / self.duration.max(0.01)
    }

    pub fn zeta(self) -> f32 {
        if self.bounce >= 0.0 {
            (1.0 - self.bounce).max(0.0)
        } else {
            1.0 / (1.0 + self.bounce).max(0.01)
        }
    }
}

// The HUD family's springs: the dictation HUD and the capture capsule both
// move on these, so they come, change and go alike.

/// Width, walls and scale, coming in, changing and going: a little bounce.
/// Opacity, softness and colour fade over the same time with no bounce.
pub const MORPH: Spec = Spec::new(0.30, 0.15);
/// Short opacity-only crossfade preserved when Reduce Motion is enabled.
pub const REDUCED_FADE: Spec = Spec::new(0.16, 0.0);

/// Exact analytical damped harmonic oscillator state.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Spring {
    pub x: f32,
    pub v: f32,
    pub target: f32,
}

impl Spring {
    pub const fn at(x: f32) -> Self {
        Self {
            x,
            v: 0.0,
            target: x,
        }
    }

    /// Snaps immediately to `x` and clears velocity (for first paint or Reduce Motion).
    pub fn jump(&mut self, x: f32) {
        self.x = x;
        self.v = 0.0;
        self.target = x;
    }

    /// Retargets to `target` and advances by `dt` seconds using the closed-form state propagator.
    pub fn step_to(&mut self, target: f32, spec: Spec, dt: f32) {
        self.target = target;
        self.step(spec, dt);
    }

    /// Advances the spring toward `self.target` by `dt` seconds.
    ///
    /// Solved analytically across underdamped, critically damped, and overdamped regimes
    /// so trajectories are independent of frame rate and unconditionally stable.
    fn step(&mut self, spec: Spec, dt: f32) {
        if dt <= 0.0 || !dt.is_finite() {
            return;
        }
        let omega = spec.omega();
        let zeta = spec.zeta();
        let x0 = self.x - self.target;
        let v0 = self.v;

        if zeta < 1.0 - CRITICAL_DAMPING_TOLERANCE {
            let decay = zeta * omega;
            let omega_d = omega * (1.0 - zeta * zeta).sqrt();
            let exp = (-decay * dt).exp();
            let (sin, cos) = (omega_d * dt).sin_cos();
            let sin_over_d = sin / omega_d;
            self.x = self.target + exp * (x0 * (cos + decay * sin_over_d) + v0 * sin_over_d);
            self.v = exp * (-x0 * omega * omega * sin_over_d + v0 * (cos - decay * sin_over_d));
        } else if zeta > 1.0 + CRITICAL_DAMPING_TOLERANCE {
            let root = (zeta * zeta - 1.0).sqrt();
            let root_sum = zeta + root;
            let slow_root = -omega / root_sum;
            let fast_root = -omega * root_sum;
            let denom = slow_root - fast_root;
            let slow_exp = (slow_root * dt).exp();
            let fast_exp = (fast_root * dt).exp();
            let p00 = (-fast_root * slow_exp + slow_root * fast_exp) / denom;
            let p01 = (slow_exp - fast_exp) / denom;
            let p10 = slow_root * fast_root * (fast_exp - slow_exp) / denom;
            let p11 = (slow_root * slow_exp - fast_root * fast_exp) / denom;
            self.x = self.target + p00 * x0 + p01 * v0;
            self.v = p10 * x0 + p11 * v0;
        } else {
            let exp = (-omega * dt).exp();
            let c = v0 + omega * x0;
            self.x = self.target + (x0 + c * dt) * exp;
            self.v = (v0 - omega * c * dt) * exp;
        }
    }

    /// Tests whether both displacement and ω-scaled velocity are within `eps` of `self.target`.
    pub fn settled(&self, spec: Spec, eps: f32) -> bool {
        let omega = spec.omega();
        (self.x - self.target).abs() <= eps && self.v.abs() <= eps * omega
    }
}

/// Dot scope's live parameters. Every default is the prototype's value.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Tuning {
    pub columns: f32,
    pub rows: f32,
    /// Dot pitch, pt.
    pub spacing: f32,
    /// Plate width while recording, pt.
    pub width: f32,
    /// Plate width while transcribing and processing, pt.
    pub processing_width: f32,
    pub height: f32,
    /// Multiplies how fast the braid's components and carrier travel.
    pub braid_speed: f32,
    /// Helix turns across the plate.
    pub helix_cycles: f32,
    /// Multiplies the microphone level.
    pub gain: f32,
    /// The amplitude spring's frequency, Hz.
    pub response: f32,
    /// How long the level takes to fall, s.
    pub release: f32,
    /// How fast the voice's history travels out from the centre, pt/s.
    pub history_speed: f32,
    /// The phosphor tail, s.
    pub phosphor: f32,
    /// Multiplies the glow behind the voice.
    pub glow: f32,
    /// Multiplies the colours' saturation.
    pub saturation: f32,
    /// One processing beam pass, s.
    pub shimmer_pass: f32,
    /// Multiplies the processing beam's brightness.
    pub shimmer: f32,
    /// Enter, exit, and morph duration, s.
    pub transition: f32,
    pub bounce: f32,
    /// Follows the speaker's recent peak instead of the prototype's fixed
    /// −40 to −10 dB window ([`AutoLevel`]).
    pub auto_level: bool,
    /// How long the auto level takes to forget a loud peak, s.
    pub auto_release: f32,
    /// Input below this never lights the scope, and the auto level never
    /// boosts the room up to full, dBFS.
    pub noise_floor: f32,
    /// How transcribing and processing look.
    pub processing: Processing,
    /// Where the HUD sits.
    pub placement: Placement,
    /// Draws From the notch's island on a screen without a notch, from a
    /// pretend one in the middle of the menu bar, for trying it on a
    /// flat display.
    pub pretend_notch: bool,
    /// How far From the notch's island reaches past the notch on each
    /// side, pt. The braid fills the island.
    pub island_spread: f32,
    /// Liquid Glass capsule: the smoked body's opacity, from clear glass
    /// (0) to an opaque dark plate (1).
    pub glass_tint: f32,
    /// Liquid Glass capsule: how strong the hairline of light inside the
    /// edge and the dark one outside it are, 0–1 (0.5 is the design's own).
    pub glass_rim: f32,
    /// Liquid Glass capsule: how much of that light gathers on the top
    /// edge, 0–1.
    pub glass_glint: f32,
    /// Liquid Glass capsule: the contact and ambient shadow, 0–1.
    pub glass_shadow: f32,
}

/// How Dot scope says "working" while a dictation transcribes and
/// processes. Every look settles into done the same way: the field clears
/// from the middle out as it collapses.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Processing {
    /// Round 1: the braid irons flat and a beam sweeps back and forth.
    Sweep,
    /// The braid keeps turning and light flows through it left to right.
    #[default]
    Flow,
    /// Pulses leave the middle the way the voice did.
    Pulse,
}

impl Processing {
    pub const ALL: [Self; 3] = [Self::Sweep, Self::Flow, Self::Pulse];

    pub fn label(self) -> &'static str {
        match self {
            Self::Sweep => "Sweep",
            Self::Flow => "Flow",
            Self::Pulse => "Pulse",
        }
    }
}

/// Where the HUD sits on the screen with the pointer.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Placement {
    /// Under the menu bar (or above the Dock, with the indicator at the
    /// bottom), as before.
    #[default]
    Below,
    /// A small plate in the menu bar: centred on a flat screen, and just
    /// right of the notch on a screen with one.
    MenuBar,
    /// A black island that grows out of the notch; in the menu bar on a
    /// screen without one.
    Notch,
}

impl Placement {
    pub const ALL: [Self; 3] = [Self::Below, Self::MenuBar, Self::Notch];

    pub fn label(self) -> &'static str {
        match self {
            Self::Below => "Below the menu bar",
            Self::MenuBar => "In the menu bar",
            Self::Notch => "From the notch",
        }
    }
}

impl Default for Tuning {
    fn default() -> Self {
        Self {
            columns: 43.0,
            rows: 9.0,
            spacing: 2.6,
            width: 112.0,
            processing_width: 76.0,
            height: PLATE_HEIGHT,
            braid_speed: 1.0,
            helix_cycles: 1.6,
            gain: 1.0,
            response: 6.5,
            release: 0.15,
            history_speed: 150.0,
            phosphor: 0.6,
            glow: 1.0,
            saturation: 1.0,
            shimmer_pass: 0.55,
            shimmer: 1.0,
            transition: MORPH.duration,
            bounce: MORPH.bounce,
            auto_level: true,
            auto_release: 3.0,
            noise_floor: -60.0,
            processing: Processing::default(),
            placement: Placement::default(),
            pretend_notch: false,
            island_spread: 28.0,
            glass_tint: 0.97,
            glass_rim: 0.5,
            glass_glint: 0.5,
            glass_shadow: 0.5,
        }
    }
}

impl Tuning {
    /// How many whole columns fit in `room` pt at this spacing.
    pub fn columns_in(&self, room: f32, edge: f32) -> f32 {
        (((room - 2.0 * edge) / self.spacing + 1e-3).floor() + 1.0).max(1.0)
    }

    /// Every value inside its knob's range.
    pub fn clamped(mut self) -> Self {
        fn c(v: f32, lo: f32, hi: f32, d: f32) -> f32 {
            let v = if v.is_finite() { v } else { d };
            v.clamp(lo, hi)
        }
        self.columns = c(self.columns, 11.0, MAX_COLUMNS as f32, 43.0).round();
        self.rows = c(self.rows, 3.0, MAX_ROWS as f32, 9.0).round();
        self.spacing = c(self.spacing, 1.6, 4.0, 2.6);
        self.width = c(self.width, 40.0, 280.0, 112.0);
        self.processing_width = c(self.processing_width, 26.0, 280.0, 76.0);
        self.height = c(self.height, 14.0, 40.0, PLATE_HEIGHT);
        self.braid_speed = c(self.braid_speed, 0.0, 3.0, 1.0);
        self.helix_cycles = c(self.helix_cycles, 0.0, 4.0, 1.6);
        self.gain = c(self.gain, 0.25, 3.0, 1.0);
        self.response = c(self.response, 1.0, 16.0, 6.5);
        self.release = c(self.release, 0.03, 0.6, 0.15);
        self.history_speed = c(self.history_speed, 40.0, 400.0, 150.0);
        self.phosphor = c(self.phosphor, 0.05, 1.5, 0.6);
        self.glow = c(self.glow, 0.0, 3.0, 1.0);
        self.saturation = c(self.saturation, 0.0, 2.5, 1.0);
        self.shimmer_pass = c(self.shimmer_pass, 0.2, 1.5, 0.55);
        self.shimmer = c(self.shimmer, 0.0, 2.5, 1.0);
        self.transition = c(self.transition, 0.1, 0.8, 0.3);
        self.bounce = c(self.bounce, 0.0, 0.6, 0.15);
        self.auto_release = c(self.auto_release, 0.5, 10.0, 3.0);
        self.noise_floor = c(self.noise_floor, -80.0, -30.0, -60.0);
        self.island_spread = c(self.island_spread, 0.0, 60.0, 28.0);
        self.glass_tint = c(self.glass_tint, 0.0, 1.0, 0.97);
        self.glass_rim = c(self.glass_rim, 0.0, 1.0, 0.5);
        self.glass_glint = c(self.glass_glint, 0.0, 1.0, 0.5);
        self.glass_shadow = c(self.glass_shadow, 0.0, 1.0, 0.5);
        let rows = (MAX_DOTS / self.columns as usize).min(MAX_ROWS);
        self.rows = self.rows.min(rows as f32);
        self
    }
}

/// A meter's RMS as dBFS.
pub fn loudness(rms: f32) -> f32 {
    20.0 * (rms.max(0.0) + 1e-6).log10()
}

/// The prototype's level: −40 dB silent through −10 dB full. A laptop
/// microphone at talking distance peaks near −30 dB, so speech rarely
/// lit a third of it.
pub fn fixed_level(loudness: f32) -> f32 {
    ((loudness + 40.0) / 30.0).clamp(0.0, 1.0)
}

/// The quietest the speaker's peak may be thought to be, above the room.
const AUTO_MIN_SPAN: f32 = 16.0;
/// How far below the peak the level starts.
const AUTO_RANGE: f32 = 24.0;
/// How far above the room the level starts.
const AUTO_ROOM_MARGIN: f32 = 5.0;
const AUTO_ATTACK: f32 = 0.04;
const ROOM_FALL: f32 = 0.3;
const ROOM_RISE: f32 = 6.0;

/// A slow auto level: the loudest the speaker has recently been reads as
/// full and the room as silent, so a quiet microphone and a loud one move
/// the scope alike. The peak rises within 40 ms and falls back over
/// `release`; the room level falls to any quieter moment in 0.3 s and
/// creeps up over 6 s, so speech never becomes the room. The peak never
/// sits less than 16 dB above the room or `noise_floor`, so silence is
/// never boosted to full.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct AutoLevel {
    peak: f32,
    room: f32,
}

impl Default for AutoLevel {
    /// A laptop microphone at talking distance: peaks near −30 dB over a
    /// room near −55 dB.
    fn default() -> Self {
        Self {
            peak: -30.0,
            room: -55.0,
        }
    }
}

impl AutoLevel {
    /// Steps `h` seconds at `loudness` dBFS and returns the 0–1 level.
    pub fn step(&mut self, loudness: f32, h: f32, release: f32, noise_floor: f32) -> f32 {
        let db = loudness.max(-120.0);
        let follow = |value: &mut f32, target: f32, time: f32| {
            *value += (target - *value) * (1.0 - (-h / time.max(1e-3)).exp());
        };
        let room_time = if db < self.room { ROOM_FALL } else { ROOM_RISE };
        follow(&mut self.room, db, room_time);
        let lowest = self.room.max(noise_floor) + AUTO_MIN_SPAN;
        if db > self.peak {
            follow(&mut self.peak, db, AUTO_ATTACK);
        } else {
            follow(&mut self.peak, lowest, release);
        }
        self.peak = self.peak.max(lowest);
        self.level(db, noise_floor)
    }

    /// Where `loudness` dBFS sits in the current window, 0 to 1, without
    /// learning from it.
    pub fn level(&self, loudness: f32, noise_floor: f32) -> f32 {
        let low = (self.room.max(noise_floor) + AUTO_ROOM_MARGIN).max(self.peak - AUTO_RANGE);
        ((loudness - low) / (self.peak - low).max(1.0)).clamp(0.0, 1.0)
    }

}

const STEP: f32 = 1.0 / 240.0;
const HISTORY: usize = 512;
const SAMPLES_PER_COLUMN: usize = 3;
const SPEEDS: [f32; 4] = [0.8, 1.25, 1.85, 2.6];
const BASE: [f32; 4] = [0.55, 0.42, 0.3, 0.2];
const SPATIAL: [f32; 4] = [1.4, 2.4, 3.8, 5.6];
const START_WIDTH: f32 = 30.0;
const ENTER: f32 = 0.42;
/// A crisp start's arrival (Labs › Liquid Glass HUD): the capsule is there,
/// sharp and whole, within a few frames.
const LAND: Spec = Spec::new(0.08, 0.0);
const WIPE: f32 = 0.3;
const PASS_INSET: f32 = 9.0;
const PHOSPHOR_HEAD: f32 = 0.15;
const BREATH_PERIOD: f32 = 5.5;
const HIDDEN_SCALE: f32 = 0.9;
const HIDDEN_SOFTNESS: f32 = 3.0;
/// How much the resting helix swells while Flow and Pulse work.
const WORK_HELIX: f32 = 2.6;
/// Flow's bands sit this far apart, as a share of the processing width.
const FLOW_SPACING: f32 = 0.7;
/// The recording carrier's slowest turn, Hz.
const CARRIER_REST: f32 = 0.14;
/// How long a Pulse ring takes to swell in, s.
const RING_BIRTH: f32 = 0.15;
/// How long Sweep's beam takes to fade where it is once done begins, s.
const BEAM_FADE: f32 = 0.14;

/// HUD Lab's synthetic voice: phrases of syllables at about 4.5 a second
/// with breaths between, as a 0–1 level.
pub fn demo_level(time: f32) -> f32 {
    const PHRASE: f32 = 2.4;
    const SPOKEN: f32 = 1.7;
    let phrase = (time / PHRASE).floor();
    let t = time - phrase * PHRASE;
    if t > SPOKEN {
        return 0.04;
    }
    let shape = (PI * t / SPOKEN).sin().powf(0.4);
    let rate = TAU * (4.3 + 0.6 * (phrase * 1.7).sin());
    let syllable = 0.5 + 0.5 * (rate * t + phrase).sin();
    let stress = 0.75 + 0.25 * (TAU * 1.1 * t + 2.0 * phrase).sin();
    (0.08 + 0.82 * shape * syllable.powf(1.6) * stress).clamp(0.0, 1.0)
}

/// [`demo_level`] as a laptop microphone at talking distance hears it:
/// breaths near −57 dB and stressed syllables near −32 dB, dBFS.
pub fn demo_loudness(time: f32) -> f32 {
    -58.0 + 28.0 * demo_level(time)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Stage {
    Recording,
    Processing,
    Done,
    Failed,
}

/// What the HUD wants this frame.
#[derive(Clone, Copy, Debug)]
pub struct Frame {
    pub stage: Stage,
    pub visible: bool,
    /// The microphone's loudness, dBFS ([`super::loudness`]).
    pub loudness: f32,
    pub reduce_motion: bool,
}

/// The plate's pose and the field's global terms, for the shader.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Pose {
    pub width: f32,
    pub height: f32,
    pub opacity: f32,
    pub scale: f32,
    pub softness: f32,
    pub cool: f32,
    pub fail: f32,
    pub glow: f32,
    pub grid: f32,
    pub live: f32,
    /// How far the plate has grown in, 0 hidden to 1 shown, past 1 as it
    /// bounces: what an island grows by.
    pub reveal: f32,
    /// The voice's smoothed 0–1 level while recording, else 0.
    pub level: f32,
    /// Seconds into the current stage, held at 0 with Reduce Motion: what
    /// the notch indicator's glyphs animate by.
    pub clock: f32,
    /// 1 once the dictation is done, else 0.
    pub done: f32,
    /// How far right of the plate's middle the dots' middle sits, pt: not 0
    /// only while a field held by one end is between whole columns
    /// ([`Scope::span`]).
    pub shift: f32,
}

/// The end of the field that stays where it is as its width changes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Hold {
    #[default]
    Middle,
    Left,
    Right,
}

#[derive(Clone, Copy, Default)]
struct Voice {
    level: f32,
    reservoir: f32,
    energy: f32,
    kick: f32,
    kick_velocity: f32,
    /// The prototype's 16 bands, all the level: Hex meters no spectrum.
    band: f32,
}

impl Voice {
    fn step(&mut self, raw: f32, h: f32) {
        let previous = self.level;
        let time = if raw > self.level { 0.035 } else { 0.095 };
        self.level += (raw - self.level) * (1.0 - (-h / time).exp());
        let rise = ((self.level - previous) / h).max(0.0);
        self.reservoir += (1.75 * self.level * self.level - self.reservoir / 1.8) * h;
        self.energy = 1.0 - (-self.reservoir * 1.45).exp();
        let (w, z) = (TAU * 1.3, 0.22);
        self.kick_velocity += (-w * w * self.kick - 2.0 * z * w * self.kick_velocity
            + 15.0 * rise
            + 2.2 * self.level)
            * h;
        self.kick += self.kick_velocity * h;
        let time = if raw > self.band { 0.025 } else { 0.14 };
        self.band += (raw - self.band) * (1.0 - (-h / time).exp());
    }
}

struct Trace {
    envelope: f32,
    amplitude: f32,
    amplitude_velocity: f32,
    glow_fast: f32,
    glow_spring: f32,
    glow_spring_velocity: f32,
    glow_slow: f32,
    glow: f32,
    phases: [f32; 4],
    history: Vec<f32>,
    head: usize,
}

impl Trace {
    fn new(phases: [f32; 4]) -> Self {
        Self {
            envelope: 0.0,
            amplitude: 0.0,
            amplitude_velocity: 0.0,
            glow_fast: 0.0,
            glow_spring: 0.0,
            glow_spring_velocity: 0.0,
            glow_slow: 0.0,
            glow: 0.0,
            phases,
            history: vec![0.0; HISTORY * 5],
            head: 0,
        }
    }

    fn tick(&mut self, voice: &Voice, live: f32, speed: f32, tuning: &Tuning, h: f32) {
        let follow = |value: &mut f32, target: f32, rise: f32, fall: f32| {
            let time = if target > *value { rise } else { fall };
            *value += (target - *value) * (1.0 - (-h / time).exp());
        };
        follow(&mut self.envelope, voice.level, 0.022, tuning.release);
        let (w, z) = (TAU * tuning.response, 0.52);
        self.amplitude_velocity +=
            (-w * w * (self.amplitude - self.envelope) - 2.0 * z * w * self.amplitude_velocity) * h;
        self.amplitude += self.amplitude_velocity * h;
        follow(&mut self.glow_fast, voice.level, 0.045, 0.13);
        let (gw, gz) = (TAU * 3.6, 0.5);
        self.glow_spring_velocity += (-gw * gw * (self.glow_spring - self.glow_fast)
            - 2.0 * gz * gw * self.glow_spring_velocity)
            * h;
        self.glow_spring += self.glow_spring_velocity * h;
        follow(&mut self.glow_slow, voice.level, 0.15, 0.7);
        let swell = 0.8 * (self.glow_spring - 0.25).max(0.0) + 0.04 * voice.kick.max(-0.5);
        self.glow = (swell.max(0.0) + 0.42 * self.glow_slow + 0.2 * voice.energy).min(1.15) * live;
        let go = 0.6 + 1.1 * (self.envelope * 1.6).min(1.0);
        for (phase, speed_hz) in self.phases.iter_mut().zip(SPEEDS) {
            *phase = (*phase + h * TAU * speed_hz * go * speed) % TAU;
        }
        // With flat bands each group is the mean, so the prototype's
        // `g / (mean + 0.06)` emphasis is the same for every component.
        let emphasis = 0.35 + 0.65 * (voice.band / (voice.band + 0.06)).min(2.0);
        let offset = self.head * 5;
        let amplitude = self.amplitude.max(0.0) * live;
        self.history[offset] = amplitude;
        for (c, base) in BASE.into_iter().enumerate() {
            self.history[offset + 1 + c] = amplitude * base * emphasis;
        }
        self.head = (self.head + 1) % HISTORY;
    }

    fn past(&self, delay: f32, channel: usize) -> f32 {
        let d = (delay / STEP).min((HISTORY - 2) as f32);
        let i = d.floor() as usize;
        let k = d - i as f32;
        let a = (self.head + 2 * HISTORY - 1 - i) % HISTORY;
        let b = (a + HISTORY - 1) % HISTORY;
        self.history[a * 5 + channel] * (1.0 - k) + self.history[b * 5 + channel] * k
    }
}

fn smoothstep(a: f32, b: f32, x: f32) -> f32 {
    let t = ((x - a) / (b - a)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

fn bump(d: f32, w: f32) -> f32 {
    (-(d / w) * (d / w)).exp()
}

/// From `start` moving at `speed` to rest at `end` as `t` goes 0 to 1 over
/// [`WIPE`]: a cubic Hermite, so done picks up the motion it interrupts.
fn hermite(start: f32, speed: f32, end: f32, t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    let (t2, t3) = (t * t, t * t * t);
    (2.0 * t3 - 3.0 * t2 + 1.0) * start
        + (t3 - 2.0 * t2 + t) * WIPE * speed
        + (3.0 * t2 - 2.0 * t3) * end
}

fn pass_position(p: f32) -> f32 {
    0.5 - 0.5 * (PI * p.clamp(0.0, 1.0)).cos()
}

/// Flow's bands or Pulse's rings, as light along the plate.
#[derive(Clone, Copy)]
enum Working {
    /// Bands `spacing` apart, one at `offset`.
    Flow { offset: f32, spacing: f32 },
    /// Rings leaving the middle every `period` at `speed`, `time` in.
    Pulse { time: f32, period: f32, speed: f32 },
}

impl Working {
    /// 0–1 light at `x`, and how far toward the plate's ends it fades.
    fn light(self, x: f32, half_width: f32) -> f32 {
        match self {
            Working::Flow { offset, spacing } => {
                let d = (x - offset + spacing / 2.0).rem_euclid(spacing) - spacing / 2.0;
                bump(d, 7.0)
            }
            Working::Pulse {
                time,
                period,
                speed,
            } => {
                let d = x.abs();
                let mut light = 0.0;
                let mut age = time.rem_euclid(period);
                while age * speed < half_width + 12.0 && age <= time + 1e-4 {
                    let radius = age * speed;
                    // A ring swells in as it leaves the middle, never pops.
                    let fade = smoothstep(0.0, RING_BIRTH, age)
                        * (1.0 - 0.6 * smoothstep(0.3 * half_width, half_width, radius));
                    light += bump(d - radius, 6.0) * fade;
                    age += period;
                }
                light.min(1.0)
            }
        }
    }
}

/// How the trace is drawn this instant: the scanner that unfolds it, the
/// processing beam or the working light, or the done wipe.
enum Envelope {
    Enter {
        reach: f32,
        head: f32,
        unfold: f32,
    },
    /// Sweep: the beam over the ironed trace.
    Process {
        iron: f32,
        front: f32,
        head: f32,
    },
    /// Flow and Pulse: light travels through the turning braid.
    Work {
        working: Working,
        head: f32,
        swell: f32,
        half_width: f32,
    },
    /// Done, for every look: a front clears the field from the middle
    /// out as it collapses, while the light ahead of it fades. Sweep's
    /// ironed field is already dark (`field` 0), so only the fronts show,
    /// and its beam fades out where it was (`beam` at `beam_at`).
    Clear {
        front: f32,
        head: f32,
        beam: f32,
        beam_at: f32,
        field: f32,
        working: Working,
        glow: f32,
        swell: f32,
        half_width: f32,
    },
}

struct Scan {
    helix: f32,
    decay: f32,
    tail: f32,
    grid: f32,
    envelope: Envelope,
}

impl Scan {
    /// (amplitude, brightness, swell) at `x`.
    fn at(&self, x: f32) -> (f32, f32, f32) {
        match self.envelope {
            Envelope::Enter {
                reach,
                head,
                unfold,
            } => {
                let d = x.abs();
                let drawn =
                    unfold * (1.0 - smoothstep((reach - 14.0).max(0.0), reach.max(0.001), d));
                let amplitude = drawn
                    * (1.0 - smoothstep((reach - 22.0).max(0.0), (reach - 3.0).max(0.001), d));
                let beam = head * bump(d - reach, 6.0);
                let swell = 1.8 * unfold * (head / 2.8) * bump(d - (reach - 14.0).max(0.0), 14.0);
                (amplitude, amplitude + beam, swell)
            }
            Envelope::Process { iron, front, head } => {
                (iron, iron + head * bump(x - front, 5.0), 0.0)
            }
            Envelope::Work {
                working,
                head,
                swell,
                half_width,
            } => {
                let light = working.light(x, half_width);
                (1.0, 1.0 + head * light, swell * light)
            }
            Envelope::Clear {
                front,
                head,
                beam,
                beam_at,
                field,
                working,
                glow,
                swell,
                half_width,
            } => {
                let d = x.abs();
                let keep = field * smoothstep(front - 12.0, front - 2.0, d);
                let light = working.light(x, half_width);
                (
                    keep,
                    keep * (1.0 + glow * light)
                        + head * bump(d - front, 6.0)
                        + beam * bump(x - beam_at, 5.0),
                    keep * swell * light,
                )
            }
        }
    }
}

/// The Dot scope simulation.
pub struct Scope {
    tuning: Tuning,
    stage: Stage,
    elapsed: f32,
    /// How fast the done front was moving when done arrived, pt/s.
    speed_at_done: f32,
    /// How long it had processed when done arrived, s.
    done_from: f32,
    /// Flow's band offset, pt, travelling right while it works.
    flow_offset: f32,
    /// How far the carrier has handed its turn over to Flow's, 0–1.
    flow_turn: f32,
    auto: AutoLevel,
    /// The level the voice follows, 0–1, before the gain.
    level: f32,
    voices: [Voice; 2],
    traces: [Trace; 2],
    live: f32,
    carrier: f32,
    time: f32,
    steps: u64,
    pending: f32,
    reduce_motion: bool,
    columns: usize,
    rows: usize,
    /// The end the dots keep their places from when the columns change.
    hold: Hold,
    /// [`Pose::shift`].
    shift: f32,
    head: [Vec<f32>; 2],
    tail: [Vec<f32>; 2],
    dots: Vec<[f32; 2]>,
    ys: [Vec<f32>; 2],
    brightness: [Vec<f32>; 2],
    grid: f32,
    width: Spring,
    opacity: Spring,
    scale: Spring,
    softness: Spring,
    cool: Spring,
    fail: Spring,
    /// Whether a recording starts crisp (Labs › Liquid Glass HUD): the
    /// capsule lands at once and the field is live from its first frame,
    /// with no sweep to wait for.
    crisp_start: bool,
}

impl Scope {
    pub fn new(tuning: Tuning) -> Self {
        let mut scope = Self {
            tuning: tuning.clamped(),
            stage: Stage::Recording,
            elapsed: 0.0,
            speed_at_done: 0.0,
            done_from: 0.0,
            flow_offset: 0.0,
            flow_turn: 0.0,
            auto: AutoLevel::default(),
            level: 0.0,
            voices: [Voice::default(); 2],
            traces: [
                Trace::new([0.1, 1.7, 3.3, 4.6]),
                Trace::new([2.4, 0.6, 5.1, 1.9]),
            ],
            live: 0.0,
            carrier: 0.0,
            time: 0.0,
            steps: 0,
            pending: 0.0,
            reduce_motion: false,
            columns: 0,
            rows: 0,
            hold: Hold::Middle,
            shift: 0.0,
            head: [Vec::new(), Vec::new()],
            tail: [Vec::new(), Vec::new()],
            dots: Vec::new(),
            ys: [Vec::new(), Vec::new()],
            brightness: [Vec::new(), Vec::new()],
            grid: 0.0,
            width: Spring::at(START_WIDTH),
            opacity: Spring::at(0.0),
            scale: Spring::at(HIDDEN_SCALE),
            softness: Spring::at(HIDDEN_SOFTNESS),
            cool: Spring::at(0.0),
            fail: Spring::at(0.0),
            crisp_start: false,
        };
        scope.resize();
        scope
    }

    /// Starts a recording from nothing: the scanner unfolds the trace again.
    /// The auto level remembers the speaker.
    pub fn restart(&mut self, reduce_motion: bool) {
        let auto = self.auto;
        let crisp_start = self.crisp_start;
        *self = Self::new(self.tuning);
        self.auto = auto;
        self.crisp_start = crisp_start;
        if reduce_motion {
            self.scale.jump(1.0);
            self.softness.jump(0.0);
            self.width.jump(self.tuning.width);
        }
    }

    pub fn tune(&mut self, tuning: Tuning) {
        self.tuning = tuning.clamped();
        self.hold = Hold::Middle;
        self.shift = 0.0;
        self.resize();
    }

    /// Spreads the same field over `room` pt, holding its `hold` end where
    /// it is: the plate is `room` wide at once, with no spring of its own,
    /// and the dots are the whole columns that fit in it at the same
    /// spacing, counted from the held end. Every dot that stays keeps its
    /// place and its light, and a column that arrives is lit from the
    /// voice's history in the same step, so a field that follows a moving
    /// edge frame by frame is one field widening, never a second one
    /// unfolding from its middle.
    pub fn span(&mut self, room: f32, hold: Hold) {
        let columns = self.tuning.columns_in(room, 0.0);
        let tuning = Tuning {
            columns,
            width: room,
            processing_width: room,
            ..self.tuning
        }
        .clamped();
        let room = tuning.width;
        let lattice = (tuning.columns - 1.0) * tuning.spacing;
        let shift = match hold {
            Hold::Middle => 0.0,
            Hold::Left => (lattice - room) / 2.0,
            Hold::Right => (room - lattice) / 2.0,
        };
        if tuning == self.tuning && hold == self.hold && shift == self.shift {
            return;
        }
        self.tuning = tuning;
        self.hold = hold;
        self.shift = shift;
        self.width.jump(room);
        self.resize();
        // Draw the traces where they are now, without ageing the phosphor.
        self.beam(0.0);
    }

    pub fn tuning(&self) -> Tuning {
        self.tuning
    }

    /// Makes a recording's start crisp, or stock (Labs › Liquid Glass HUD).
    pub fn set_crisp_start(&mut self, crisp: bool) {
        self.crisp_start = crisp;
    }

    /// The 0–1 level the voice follows now, before the gain.
    #[cfg(test)]
    pub fn level(&self) -> f32 {
        self.level
    }

    fn resize(&mut self) {
        let columns = self.tuning.columns as usize;
        let rows = self.tuning.rows as usize;
        if columns == self.columns && rows == self.rows {
            return;
        }
        // A dot that is still there keeps its phosphor: the columns count
        // from the held end and the rows from the middle.
        let (was_columns, was_rows) = (self.columns as isize, self.rows as isize);
        let across = match self.hold {
            Hold::Left => 0,
            Hold::Middle => (columns as isize - was_columns).div_euclid(2),
            Hold::Right => columns as isize - was_columns,
        };
        let down = (rows as isize - was_rows).div_euclid(2);
        let dots = columns * rows;
        let kept = |old: &[f32]| {
            let mut new = vec![0.0; dots];
            for (n, value) in new.iter_mut().enumerate() {
                let i = (n % columns) as isize - across;
                let j = (n / columns) as isize - down;
                if (0..was_columns).contains(&i) && (0..was_rows).contains(&j) {
                    *value = old[(j * was_columns + i) as usize];
                }
            }
            new
        };
        self.head = [kept(&self.head[0]), kept(&self.head[1])];
        self.tail = [kept(&self.tail[0]), kept(&self.tail[1])];
        let power: Vec<f32> = self.dots.iter().map(|dot| dot[0]).collect();
        let fresh: Vec<f32> = self.dots.iter().map(|dot| dot[1]).collect();
        self.dots = kept(&power)
            .into_iter()
            .zip(kept(&fresh))
            .map(|(power, fresh)| [power, fresh])
            .collect();
        self.columns = columns;
        self.rows = rows;
        let samples = (columns - 1) * SAMPLES_PER_COLUMN + 1;
        self.ys = [vec![0.0; samples], vec![0.0; samples]];
        self.brightness = [vec![0.0; samples], vec![0.0; samples]];
    }

    pub fn columns(&self) -> usize {
        self.columns
    }

    pub fn rows(&self) -> usize {
        self.rows
    }

    /// Each dot's (brightness, freshness), row by row.
    pub fn dots(&self) -> &[[f32; 2]] {
        &self.dots
    }

    pub fn pose(&self) -> Pose {
        Pose {
            width: self.width.x.max(self.tuning.height),
            height: self.tuning.height,
            opacity: self.opacity.x.clamp(0.0, 1.0),
            scale: self.scale.x.max(0.01),
            softness: self.softness.x.clamp(0.0, HIDDEN_SOFTNESS),
            cool: self.cool.x.clamp(0.0, 1.0),
            fail: self.fail.x.clamp(0.0, 1.0),
            glow: (self.traces[0].glow + self.traces[1].glow) / 2.0 * self.tuning.glow,
            grid: self.grid,
            live: self.live,
            reveal: ((self.scale.x - HIDDEN_SCALE) / (1.0 - HIDDEN_SCALE)).max(0.0),
            level: self.voices[0].level.clamp(0.0, 1.0),
            clock: if self.reduce_motion {
                0.0
            } else {
                self.elapsed
            },
            done: if self.stage == Stage::Done { 1.0 } else { 0.0 },
            shift: self.shift,
        }
    }

    /// Whether the scope has faded out after being hidden.
    pub fn settled(&self) -> bool {
        self.opacity.target == 0.0 && self.opacity.x < 0.002
    }

    /// Advances by `dt` seconds in fixed 240 Hz steps.
    pub fn advance(&mut self, dt: f32, frame: Frame) {
        if frame.stage != self.stage {
            if frame.stage == Stage::Done {
                self.arm_done();
            }
            if frame.stage == Stage::Processing {
                self.flow_offset = -self.width.x / 2.0 - 4.0;
            }
            self.stage = frame.stage;
            self.elapsed = 0.0;
        }
        self.reduce_motion = frame.reduce_motion;
        self.pending += dt.clamp(0.0, 0.25);
        while self.pending >= STEP {
            self.pending -= STEP;
            self.step(frame);
        }
    }

    fn step(&mut self, frame: Frame) {
        let h = STEP;
        let tuning = self.tuning;
        let recording = self.stage == Stage::Recording && frame.visible;
        let level = if recording {
            self.level = if tuning.auto_level {
                self.auto
                    .step(frame.loudness, h, tuning.auto_release, tuning.noise_floor)
            } else {
                fixed_level(frame.loudness)
            };
            (self.level * tuning.gain).clamp(0.0, 1.0)
        } else {
            self.level = 0.0;
            0.0
        };
        self.voices[0].step(level, h);
        self.voices[1].step(level * 0.85, h);
        let live_target = if recording { 1.0 } else { 0.0 };
        self.live += (live_target - self.live) * (1.0 - (-h / 0.55).exp());
        let speed = if frame.reduce_motion {
            0.0
        } else {
            tuning.braid_speed
        };
        for (trace, voice) in self.traces.iter_mut().zip(&self.voices) {
            trace.tick(voice, self.live, speed, &tuning, h);
        }
        let energy = self.voices[0].energy.max(self.voices[1].energy);
        let working = matches!(self.stage, Stage::Processing | Stage::Done);
        let flowing = working && tuning.processing == Processing::Flow;
        self.flow_turn +=
            (if flowing { 1.0 } else { 0.0 } - self.flow_turn) * (1.0 - (-h / 0.25).exp());
        if working {
            self.flow_offset += self.flow_speed() * h;
        }
        let rest = CARRIER_REST + 0.22 * energy;
        let turn = rest + (self.flow_turn_hz() - rest) * self.flow_turn;
        self.carrier = (self.carrier + h * TAU * turn * speed) % TAU;

        let width = match self.stage {
            Stage::Recording => tuning.width,
            Stage::Processing | Stage::Done => tuning.processing_width,
            Stage::Failed => self.width.target,
        };
        let cool = if matches!(self.stage, Stage::Processing | Stage::Done) {
            1.0
        } else {
            0.0
        };
        let fail = if self.stage == Stage::Failed {
            1.0
        } else {
            0.0
        };
        let shown = if frame.visible { 1.0 } else { 0.0 };
        let fade = Spec::new(tuning.transition, 0.0);
        let bouncy = Spec::new(tuning.transition, tuning.bounce);
        if frame.reduce_motion {
            self.width.jump(width);
            self.scale.jump(1.0);
            self.softness.jump(0.0);
            self.opacity.step_to(shown, REDUCED_FADE, h);
            self.cool.step_to(cool, REDUCED_FADE, h);
            self.fail.step_to(fail, REDUCED_FADE, h);
        } else {
            // A crisp recording's capsule lands; everything else, and its
            // leaving, eases as stock.
            let lands = self.crisp_start && frame.visible && self.stage == Stage::Recording;
            let (arrive, settle) = if lands { (LAND, LAND) } else { (fade, bouncy) };
            self.width.step_to(width, bouncy, h);
            self.opacity.step_to(shown, arrive, h);
            self.scale
                .step_to(if frame.visible { 1.0 } else { HIDDEN_SCALE }, settle, h);
            self.softness
                .step_to(if frame.visible { 0.0 } else { HIDDEN_SOFTNESS }, arrive, h);
            self.cool.step_to(cool, fade, h);
            self.fail.step_to(fail, fade, h);
        }

        self.elapsed += h;
        self.time += h;
        self.steps += 1;
        if self.steps.is_multiple_of(2) {
            self.beam(2.0 * h);
        }
    }

    /// One band or pulse per this many seconds.
    fn work_period(&self) -> f32 {
        2.0 * self.tuning.shimmer_pass.max(0.05)
    }

    fn flow_spacing(&self) -> f32 {
        FLOW_SPACING * self.tuning.processing_width
    }

    fn flow_speed(&self) -> f32 {
        self.flow_spacing() / self.work_period()
    }

    /// The carrier turn that moves the helix at Flow's band speed, Hz.
    fn flow_turn_hz(&self) -> f32 {
        self.flow_speed() * self.tuning.helix_cycles / self.width.x.max(1.0)
    }

    fn pulse_speed(&self) -> f32 {
        (self.tuning.processing_width / 2.0 + 12.0) / (1.4 * self.work_period())
    }

    fn working(&self, time: f32) -> Working {
        match self.tuning.processing {
            Processing::Pulse => Working::Pulse {
                time,
                period: self.work_period(),
                speed: self.pulse_speed(),
            },
            Processing::Sweep | Processing::Flow => Working::Flow {
                offset: self.flow_offset,
                spacing: self.flow_spacing(),
            },
        }
    }

    /// Done clears from the middle out for every look, its front already
    /// moving at the pulses' speed.
    fn arm_done(&mut self) {
        self.speed_at_done = 1.5 * self.pulse_speed();
        self.done_from = if self.stage == Stage::Processing {
            self.elapsed
        } else {
            0.0
        };
    }

    /// Sweep's beam strength `elapsed` into processing.
    fn process_head(&self, elapsed: f32) -> f32 {
        let pass = self.tuning.shimmer_pass.max(0.05);
        (2.2 + (PI * (elapsed / pass + 0.5)).sin().abs())
            * smoothstep(0.0, 0.14, elapsed)
            * self.tuning.shimmer
    }

    fn process_front(&self, elapsed: f32, width: f32) -> f32 {
        let pass = self.tuning.shimmer_pass.max(0.05);
        let position = 0.5 - 0.5 * (PI * (elapsed / pass + 0.5)).cos();
        -width / 2.0 + PASS_INSET + (width - 2.0 * PASS_INSET) * position
    }

    fn scan(&self, width: f32) -> Scan {
        let e = self.elapsed;
        let still = |helix: f32| Scan {
            helix,
            decay: 1.0,
            tail: 1.0,
            grid: 1.0,
            envelope: Envelope::Enter {
                reach: 1e4,
                head: 0.0,
                unfold: 1.0,
            },
        };
        match self.stage {
            Stage::Failed => still(1.0),
            _ if self.reduce_motion => still(1.0),
            // A crisp start shows the whole field at once: no sweep.
            Stage::Recording if self.crisp_start => still(1.0),
            Stage::Recording => Scan {
                helix: 1.0,
                decay: 1.0,
                tail: 1.0,
                grid: (e / 0.3).min(1.0),
                envelope: Envelope::Enter {
                    reach: (width / 2.0 + 12.0) * pass_position(e / ENTER),
                    head: 2.8 * (1.0 - smoothstep(0.08, ENTER, e)),
                    unfold: smoothstep(0.0, 0.1, e),
                },
            },
            Stage::Processing if self.tuning.processing != Processing::Sweep => {
                let enter = smoothstep(0.0, 0.35, e);
                Scan {
                    helix: 1.0 + (WORK_HELIX - 1.0) * enter,
                    decay: 1.0,
                    tail: 1.0,
                    grid: 1.0,
                    envelope: Envelope::Work {
                        working: self.working(e),
                        head: 2.5 * smoothstep(0.05, 0.3, e) * self.tuning.shimmer,
                        swell: 0.9 * enter,
                        half_width: width / 2.0,
                    },
                }
            }
            Stage::Done => {
                let target = width / 2.0 + 8.0;
                let front = hermite(0.0, self.speed_at_done, target, e / WIPE);
                // Sweep's ironed field stays flat and dark.
                let sweep = self.tuning.processing == Processing::Sweep;
                Scan {
                    helix: if sweep { 0.0 } else { WORK_HELIX },
                    decay: 1.0 - 0.6 * smoothstep(0.0, 0.12, e),
                    tail: 1.0 - smoothstep(0.0, 0.15, e),
                    grid: 1.0 - smoothstep(0.2, 0.4, e),
                    envelope: Envelope::Clear {
                        front,
                        head: 2.8 * smoothstep(0.0, 0.04, e) * (1.0 - smoothstep(0.22, 0.32, e)),
                        beam: if sweep && self.done_from > 0.0 {
                            self.process_head(self.done_from + e)
                                * (1.0 - smoothstep(0.0, BEAM_FADE, e))
                        } else {
                            0.0
                        },
                        beam_at: self.process_front(self.done_from + e, width),
                        field: if sweep { 0.0 } else { 1.0 },
                        working: self.working(self.done_from + e),
                        glow: if sweep { 0.0 } else { 2.5 }
                            * self.tuning.shimmer
                            * (1.0 - smoothstep(0.0, 0.18, e)),
                        swell: 0.9,
                        half_width: width / 2.0,
                    },
                }
            }
            Stage::Processing => {
                let iron = 1.0 - smoothstep(0.0, 0.28, e);
                let head = self.process_head(e);
                Scan {
                    helix: iron,
                    decay: 1.0,
                    tail: 1.0,
                    grid: 1.0,
                    envelope: Envelope::Process {
                        iron,
                        front: self.process_front(e, width),
                        head,
                    },
                }
            }
        }
    }

    /// Draws both traces into the dot field and decays the phosphor.
    fn beam(&mut self, hb: f32) {
        let (columns, rows) = (self.columns, self.rows);
        let sub = SAMPLES_PER_COLUMN;
        let samples = (columns - 1) * sub + 1;
        let pitch = self.tuning.spacing;
        let width = self.width.x.max(self.tuning.height);
        let scan = self.scan(width);
        self.grid = scan.grid;
        let mid = (rows as f32 - 1.0) / 2.0;
        let half = mid - 0.55;
        let breath = if self.reduce_motion {
            0.5
        } else {
            0.5 + 0.5 * (self.time * TAU / BREATH_PERIOD).sin()
        };
        let rest = (0.55 + 0.35 * breath) * (0.4 + 0.6 * self.live) * scan.helix;
        let half_width = width / 2.0;
        for k in 0..2 {
            let trace = &self.traces[k];
            let sign = if k == 0 { 1.0 } else { -1.0 };
            let ys = &mut self.ys[k];
            let brightness = &mut self.brightness[k];
            for s in 0..samples {
                let x = (s as f32 / sub as f32 - (columns as f32 - 1.0) / 2.0) * pitch + self.shift;
                if x.abs() > half_width {
                    ys[s] = mid;
                    brightness[s] = 0.0;
                    continue;
                }
                let (amplitude, bright, swell) = scan.at(x);
                let own = x.abs();
                let xn = (x + half_width) / width;
                let ends = smoothstep(-half_width + 3.0, -half_width + 17.0, x).min(smoothstep(
                    -half_width + 3.0,
                    -half_width + 17.0,
                    -x,
                ));
                let reach = 1.0 - 0.8 * smoothstep(14.0, half_width, own);
                let delay = own / self.tuning.history_speed;
                let a = trace.past(delay, 0);
                let mut spread = 0.0;
                for (c, (spatial, phase)) in SPATIAL.iter().zip(trace.phases).enumerate() {
                    spread += trace.past(delay, 1 + c) * (TAU * spatial * xn - phase).sin();
                }
                let helix = (rest + swell + half * 0.55 * a * reach)
                    * (TAU * self.tuning.helix_cycles * xn - self.carrier).sin();
                let y =
                    half * ((helix + half * 0.7 * spread * reach) / half).tanh() * ends * amplitude;
                ys[s] = mid - sign * y;
                let spatial = (0.3 + 0.7 * (a * 1.8).min(1.0)) * (0.45 + 0.55 * ends);
                brightness[s] = spatial * amplitude + 0.36 * (bright - amplitude).max(0.0);
            }
            for s in 0..samples {
                let slope =
                    (ys[(s + 1).min(samples - 1)] - ys[s.saturating_sub(1)]) * sub as f32 / 2.0;
                brightness[s] *= 1.0 - 0.55 + 0.55 / (1.0 + 0.22 * slope * slope).sqrt();
            }
        }

        let head_keep = (-hb / (PHOSPHOR_HEAD * scan.decay)).exp();
        let tail_keep = (-hb / (self.tuning.phosphor * scan.decay)).exp();
        let dx = 1.0 / sub as f32;
        for i in 0..columns {
            let s0 = i.saturating_sub(3) * sub;
            let s1 = ((i + 3) * sub).min(samples - 1);
            for j in 0..rows {
                let n = j * columns + i;
                let (mut now, mut total) = (0.0, 0.0);
                let mut lit = [0.0; 2];
                for (k, lit) in lit.iter_mut().enumerate() {
                    let ys = &self.ys[k];
                    let mut best = f32::MAX;
                    let mut nearest = i * sub;
                    for s in s0..s1 {
                        let ay = ys[s];
                        let dy = ys[s + 1] - ay;
                        let px = i as f32 - s as f32 * dx;
                        let py = j as f32 - ay;
                        let t = ((px * dx + py * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0);
                        let ex = px - t * dx;
                        let ey = py - t * dy;
                        let d2 = ex * ex + ey * ey;
                        if d2 < best {
                            best = d2;
                            nearest = s;
                        }
                    }
                    let brightness = self.brightness[k][nearest];
                    let on_beam = (-best / 0.25).exp();
                    let instant =
                        (on_beam + 0.5 * (-best.sqrt() / 0.8).exp()).min(1.2) * brightness;
                    let core = on_beam * brightness;
                    let head = &mut self.head[k][n];
                    *head = (*head * head_keep).max(core);
                    let tail = &mut self.tail[k][n];
                    *tail = (*tail * tail_keep).max(core);
                    let light = instant.max(*head).max(0.55 * scan.tail * *tail);
                    *lit = light;
                    now += instant;
                    total += light;
                }
                let power = 1.0 - (1.0 - lit[0].min(1.0)) * (1.0 - lit[1].min(1.0));
                self.dots[n] = [power.clamp(0.0, 1.0), (now / total.max(1e-4)).min(1.0)];
            }
        }
    }
}

/// Dot scope's colours for one frame, sRGB.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Palette {
    pub base: [f32; 3],
    pub core: [f32; 3],
    pub plate: [f32; 4],
    pub rim: [f32; 4],
    pub shadow: [f32; 4],
}

fn mix3(a: [f32; 3], b: [f32; 3], t: f32) -> [f32; 3] {
    [0, 1, 2].map(|i| a[i] + (b[i] - a[i]) * t)
}

fn saturate(color: [f32; 3], amount: f32) -> [f32; 3] {
    let luma = 0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2];
    color.map(|c| (luma + (c - luma) * amount).clamp(0.0, 1.0))
}

/// Warm pearl while recording, cooling to agent blue while processing, and
/// coral on failure.
pub fn palette(dark: bool, pose: &Pose, saturation: f32) -> Palette {
    let (you, you_core, agent, agent_core, coral, coral_core) = if dark {
        (
            [0.86, 0.83, 0.77],
            [0.98, 0.96, 0.92],
            [0.70, 0.78, 0.90],
            [0.92, 0.95, 1.0],
            [1.0, 0.38, 0.31],
            [1.0, 0.66, 0.6],
        )
    } else {
        (
            [0.62, 0.53, 0.40],
            [0.47, 0.38, 0.26],
            [0.40, 0.47, 0.58],
            [0.24, 0.31, 0.43],
            [0.9, 0.27, 0.21],
            [0.7, 0.18, 0.13],
        )
    };
    let base = mix3(mix3(you, agent, pose.cool), coral, pose.fail);
    let core = mix3(mix3(you_core, agent_core, pose.cool), coral_core, pose.fail);
    let (plate, rim, shadow) = if dark {
        (
            [17.0 / 255.0, 17.0 / 255.0, 20.0 / 255.0, 0.94],
            [1.0, 1.0, 1.0, 0.11],
            [0.0, 0.0, 0.0, 0.5],
        )
    } else {
        (
            [252.0 / 255.0, 251.0 / 255.0, 249.0 / 255.0, 0.96],
            [0.0, 0.0, 0.0, 0.09],
            [20.0 / 255.0, 24.0 / 255.0, 40.0 / 255.0, 0.2],
        )
    };
    Palette {
        base: saturate(base, saturation),
        core: saturate(core, saturation),
        plate,
        rim,
        shadow,
    }
}

// ---------------------------------------------------------------------------
// C ABI for the Python Tkinter pill (ctypes)
// ---------------------------------------------------------------------------

#[repr(C)]
pub struct ScopeHandle {
    inner: Scope,
    columns: usize,
    rows: usize,
}

#[no_mangle]
pub extern "C" fn freefall_scope_new() -> *mut ScopeHandle {
    let tuning = Tuning::default().clamped();
    let inner = Scope::new(tuning);
    let handle = Box::new(ScopeHandle {
        columns: inner.columns(),
        rows: inner.rows(),
        inner,
    });
    Box::into_raw(handle)
}

#[no_mangle]
pub extern "C" fn freefall_scope_free(ptr: *mut ScopeHandle) {
    if !ptr.is_null() {
        unsafe { drop(Box::from_raw(ptr)) };
    }
}

#[no_mangle]
pub extern "C" fn freefall_scope_columns(ptr: *const ScopeHandle) -> i32 {
    if ptr.is_null() { return 0; }
    unsafe { (*ptr).columns as i32 }
}

#[no_mangle]
pub extern "C" fn freefall_scope_rows(ptr: *const ScopeHandle) -> i32 {
    if ptr.is_null() { return 0; }
    unsafe { (*ptr).rows as i32 }
}

#[no_mangle]
pub extern "C" fn freefall_scope_restart(ptr: *mut ScopeHandle, reduce_motion: i32) {
    if ptr.is_null() { return; }
    unsafe { (*ptr).inner.restart(reduce_motion != 0) };
}

#[no_mangle]
pub extern "C" fn freefall_scope_set_processing(ptr: *mut ScopeHandle, mode: i32) {
    if ptr.is_null() { return; }
    let processing = match mode {
        0 => Processing::Sweep,
        2 => Processing::Pulse,
        _ => Processing::Flow,
    };
    unsafe {
        let scope = &mut (*ptr).inner;
        let mut tuning = scope.tuning();
        tuning.processing = processing;
        scope.tune(tuning);
    }
}

#[no_mangle]
pub extern "C" fn freefall_scope_set_tuning(
    ptr: *mut ScopeHandle,
    columns: i32,
    rows: i32,
    spacing: f32,
    width: f32,
    processing_width: f32,
    height: f32,
    braid_speed: f32,
    helix_cycles: f32,
    gain: f32,
    response: f32,
    release: f32,
    history_speed: f32,
    phosphor: f32,
    glow: f32,
    saturation: f32,
    shimmer_pass: f32,
    shimmer: f32,
) {
    if ptr.is_null() { return; }
    unsafe {
        let scope = &mut (*ptr).inner;
        let mut tuning = scope.tuning();
        tuning.columns = columns as f32;
        tuning.rows = rows as f32;
        tuning.spacing = spacing;
        tuning.width = width;
        tuning.processing_width = processing_width;
        tuning.height = height;
        tuning.braid_speed = braid_speed;
        tuning.helix_cycles = helix_cycles;
        tuning.gain = gain;
        tuning.response = response;
        tuning.release = release;
        tuning.history_speed = history_speed;
        tuning.phosphor = phosphor;
        tuning.glow = glow;
        tuning.saturation = saturation;
        tuning.shimmer_pass = shimmer_pass;
        tuning.shimmer = shimmer;
        tuning = tuning.clamped();
        scope.tune(tuning);
        (*ptr).columns = scope.columns();
        (*ptr).rows = scope.rows();
    }
}

/// stage: 0 recording, 1 processing, 2 done, 3 failed.
#[no_mangle]
pub extern "C" fn freefall_scope_advance(
    ptr: *mut ScopeHandle,
    dt: f32,
    stage_id: i32,
    loudness: f32,
    visible: i32,
    reduce_motion: i32,
) {
    if ptr.is_null() { return; }
    let stage = match stage_id {
        0 => Stage::Recording,
        1 => Stage::Processing,
        2 => Stage::Done,
        _ => Stage::Failed,
    };
    let frame = Frame {
        stage,
        visible: visible != 0,
        loudness,
        reduce_motion: reduce_motion != 0,
    };
    unsafe { (*ptr).inner.advance(dt, frame) };
}

/// Writes `2 * columns * rows` floats: [power, freshness] per dot, row by row.
#[no_mangle]
pub extern "C" fn freefall_scope_dots(ptr: *const ScopeHandle, out: *mut f32) -> i32 {
    if ptr.is_null() || out.is_null() { return 0; }
    unsafe {
        let scope = &(*ptr).inner;
        let dots = scope.dots();
        let mut i = 0usize;
        for d in dots {
            *out.add(i) = d[0];
            *out.add(i + 1) = d[1];
            i += 2;
        }
        dots.len() as i32
    }
}

/// Writes 15 floats: width, height, opacity, scale, softness, cool, fail,
/// glow, grid, live, reveal, level, clock, done, shift.
#[no_mangle]
pub extern "C" fn freefall_scope_pose(ptr: *const ScopeHandle, out: *mut f32) -> i32 {
    if ptr.is_null() || out.is_null() { return 0; }
    unsafe {
        let pose = (*ptr).inner.pose();
        let values = [
            pose.width, pose.height, pose.opacity, pose.scale, pose.softness,
            pose.cool, pose.fail, pose.glow, pose.grid, pose.live, pose.reveal,
            pose.level, pose.clock, pose.done, pose.shift,
        ];
        for (i, v) in values.iter().enumerate() {
            *out.add(i) = *v;
        }
        15
    }
}
// ---------------------------------------------------------------------------
// HUD renderer (pixel port of rune_hud.wgsl, stock dark plate, keyed output)
// ---------------------------------------------------------------------------

#[inline]
fn hud_sstep(edge0: f32, edge1: f32, x: f32) -> f32 {
    let t = ((x - edge0) / (edge1 - edge0)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

#[inline]
fn hud_coverage(dist: f32, soft: f32) -> f32 {
    hud_sstep(soft, -soft, dist)
}

#[inline]
fn hud_rounded_box(px: f32, py: f32, hx: f32, hy: f32, r: f32) -> f32 {
    let qx = px.abs() - hx + r;
    let qy = py.abs() - hy + r;
    let ox = qx.max(0.0);
    let oy = qy.max(0.0);
    (ox * ox + oy * oy).sqrt() + qx.max(qy).min(0.0) - r
}

#[inline]
fn hud_over(rgb: &mut [f32; 3], a: &mut f32, col: &[f32; 3], alpha_in: f32) {
    let alpha = alpha_in.clamp(0.0, 1.0);
    for k in 0..3 {
        rgb[k] = col[k] * alpha + rgb[k] * (1.0 - alpha);
    }
    *a = alpha + *a * (1.0 - alpha);
}

/// Renders the Hex Dot Scope HUD straight into RGB pixels composited over the
/// window's colour key (`key_rgb`), so Tk's `-transparentcolor` yields a seamless
/// pill with no dark box and no per-pixel alpha needed.
///
/// Returns a malloc'd buffer of `out_w * out_h * 3` bytes; free it with
/// `freefall_hud_free`.
#[no_mangle]
pub extern "C" fn freefall_hud_render(
    dots: *const f32,
    columns: i32,
    rows: i32,
    width: f32,
    height: f32,
    opacity: f32,
    scale_in: f32,
    softness: f32,
    pitch: f32,
    glow: f32,
    live: f32,
    cool: f32,
    grid: f32,
    shift: f32,
    base_rgb: *const f32,
    core_rgb: *const f32,
    plate: *const f32,
    rim: *const f32,
    ss: i32,
    key_rgb: *const f32,
    out_w: *mut i32,
    out_h: *mut i32,
) -> *mut u8 {
    if dots.is_null() || base_rgb.is_null() || core_rgb.is_null() || plate.is_null()
        || rim.is_null() || key_rgb.is_null() || out_w.is_null() || out_h.is_null()
    {
        return std::ptr::null_mut();
    }
    let ss = ss.max(1);
    let columns = columns.max(1) as usize;
    let rows = rows.max(1) as usize;
    let ss_f = ss as f32;
    let scale = scale_in.max(0.001);
    let half_w = width / 2.0;
    let half_h = height / 2.0;
    let radius = half_h;
    let pad_x = half_w + 18.0;
    let pad_y = half_h + 14.0;
    let img_w = ((2.0 * pad_x * ss_f).ceil() as i32).max(1);
    let img_h = ((2.0 * pad_y * ss_f).ceil() as i32).max(1);
    unsafe {
        *out_w = img_w;
        *out_h = img_h;
    }

    let backing_scale = 3.0f32;
    let pixel = 1.0 / (backing_scale * scale);
    let aa = pixel * 0.75 + softness.max(0.0) * 0.72;
    let edge_aa = aa;
    let (plate_c, plate_a, rim_c, rim_a, base_c, core_c, key_c) = unsafe {
        (
            [*plate.add(0), *plate.add(1), *plate.add(2)],
            *plate.add(3),
            [*rim.add(0), *rim.add(1), *rim.add(2)],
            *rim.add(3),
            [*base_rgb.add(0), *base_rgb.add(1), *base_rgb.add(2)],
            [*core_rgb.add(0), *core_rgb.add(1), *core_rgb.add(2)],
            [*key_rgb.add(0), *key_rgb.add(1), *key_rgb.add(2)],
        )
    };

    let reach = 34.0 + 20.0 * glow.max(0.0);
    let glow_strength = 0.3 * 0.55 * glow.min(1.0);
    let middle_c = [
        (base_c[0] + core_c[0]) / 2.0,
        (base_c[1] + core_c[1]) / 2.0,
        (base_c[2] + core_c[2]) / 2.0,
    ];

    // Pre-compute the per-dot state once per frame.
    let n_dots = columns * rows;
    let mut dot_cx = vec![0.0f32; n_dots];
    let mut dot_cy = vec![0.0f32; n_dots];
    let mut dot_r = vec![0.0f32; n_dots];
    let mut dot_a = vec![0.0f32; n_dots];
    let mut dot_pow = vec![0.0f32; n_dots];
    let mut dot_lit = vec![false; n_dots];
    let mut dot_col = vec![[0.0f32; 3]; n_dots];
    let presence = 0.5 + 0.5 * live.max(cool);
    let unlit = 0.07f32;
    let full = 0.96f32;
    let curve = 0.9f32;
    let halo = 0.132f32;
    let cx_off = (columns as f32 - 1.0) / 2.0;
    let cy_off = (rows as f32 - 1.0) / 2.0;
    for j in 0..rows {
        for i in 0..columns {
            let idx = j * columns + i;
            let power_v = unsafe { *dots.add(idx * 2) };
            let fresh_v = unsafe { *dots.add(idx * 2 + 1) };
            let cx = (i as f32 - cx_off) * pitch + shift;
            let cy = (j as f32 - cy_off) * pitch;
            let cap = -hud_rounded_box(cx, cy, half_w, half_h, radius);
            let mask = hud_sstep(1.4, 4.6, cap);
            dot_cx[idx] = cx;
            dot_cy[idx] = cy;
            if mask <= 0.0 {
                continue;
            }
            let power = power_v.max(1e-5);
            let fresh = fresh_v.max(0.0);
            let row = cy.abs() / half_h;
            let floor_a = unlit * (1.0 - 0.7 * hud_sstep(0.35, 0.95, row)) * presence * grid;
            let alpha = floor_a + (full - floor_a) * power.powf(curve * (1.4 + (1.0 - 1.4) * fresh));
            let dr = (0.25 + 0.17 * power.powf(0.6))
                * (1.0 + ((0.82 + (1.0 - 0.82) * fresh) - 1.0) * hud_sstep(0.03, 0.2, power))
                * pitch;
            let core = (power * power * 1.1).clamp(0.0, 0.9) * (0.3 + 0.7 * fresh);
            dot_r[idx] = dr;
            dot_a[idx] = alpha;
            dot_pow[idx] = power;
            dot_lit[idx] = power_v > 0.05;
            for k in 0..3 {
                dot_col[idx][k] = base_c[k] + (core_c[k] - base_c[k]) * core;
            }
        }
    }

    let _ = presence;
    let mut buf = vec![0u8; (img_w as usize) * (img_h as usize) * 3];
    for py in 0..img_h {
        let y = (py as f32 + 0.5) / ss_f - pad_y;
        for px in 0..img_w {
            let x = (px as f32 + 0.5) / ss_f - pad_x;
            let lx = x / scale;
            let ly = y / scale;

            let distance = hud_rounded_box(lx, ly, half_w, half_h, radius);
            let shape = hud_coverage(distance, edge_aa);

            let mut rgb = [0.0f32; 3];
            let mut a = 0.0f32;
            {
                let pa = (plate_a * shape).clamp(0.0, 1.0);
                for k in 0..3 {
                    rgb[k] = plate_c[k] * pa;
                }
                a = pa;
            }
            if rim_a > 0.0 {
                let ra = (rim_a * hud_coverage(distance.abs() - 0.3, aa)).clamp(0.0, 1.0);
                hud_over(&mut rgb, &mut a, &rim_c, ra);
            }
            if shape > 0.0 {
                if glow > 0.01 {
                    let from_center_len = (lx * lx + ly * ly).sqrt();
                    let t = (from_center_len / reach).clamp(0.0, 1.0);
                    let col = [
                        middle_c[0] + (base_c[0] - middle_c[0]) * t,
                        middle_c[1] + (base_c[1] - middle_c[1]) * t,
                        middle_c[2] + (base_c[2] - middle_c[2]) * t,
                    ];
                    hud_over(&mut rgb, &mut a, &col, glow_strength * (1.0 - t) * shape);
                }

                // Dots: nearest three-by-three neighbourhood.
                let i0 = ((lx - shift) / pitch + cx_off).round() as i32;
                let j0 = (ly / pitch + cy_off).round() as i32;
                for dj in -1i32..=1 {
                    let j = j0 + dj;
                    if j < 0 || j >= rows as i32 {
                        continue;
                    }
                    for di in -1i32..=1 {
                        let i = i0 + di;
                        if i < 0 || i >= columns as i32 {
                            continue;
                        }
                        let idx = (j as usize) * columns + (i as usize);
                        let cx = dot_cx[idx];
                        let cy = dot_cy[idx];
                        let cap = -hud_rounded_box(cx, cy, half_w, half_h, radius);
                        let mask = hud_sstep(1.4, 4.6, cap);
                        if mask <= 0.0 {
                            continue;
                        }
                        let m = mask * shape;
                        if m <= 0.0 {
                            continue;
                        }
                        let dx = lx - cx;
                        let dy = ly - cy;
                        let from_center = (dx * dx + dy * dy).sqrt();
                        if dot_lit[idx] {
                            let ha = halo
                                * dot_pow[idx]
                                * dot_pow[idx]
                                * mask
                                * shape
                                * hud_coverage(from_center - dot_r[idx] * 2.0, aa);
                            if ha > 0.0 {
                                hud_over(&mut rgb, &mut a, &dot_col[idx], ha);
                            }
                        }
                        let ca = dot_a[idx] * m * hud_coverage(from_center - dot_r[idx], aa);
                        if ca > 0.0 {
                            hud_over(&mut rgb, &mut a, &dot_col[idx], ca);
                        }
                    }
                }
            }

            // Apply opacity, composite over key, write.
            let op = opacity.clamp(0.0, 1.0);
            for k in 0..3 {
                rgb[k] = (rgb[k] * op).clamp(0.0, 1.0);
            }
            a = (a * op).clamp(0.0, 1.0);
            let off = ((py as usize) * (img_w as usize) + (px as usize)) * 3;
            if a <= 0.004 {
                buf[off] = (key_c[0] * 255.0).round() as u8;
                buf[off + 1] = (key_c[1] * 255.0).round() as u8;
                buf[off + 2] = (key_c[2] * 255.0).round() as u8;
            } else {
                for k in 0..3 {
                    let v = (rgb[k] + key_c[k] * (1.0 - a)).clamp(0.0, 1.0);
                    buf[off + k] = (v * 255.0).round() as u8;
                }
            }
        }
    }

    let boxed = buf.into_boxed_slice();
    let ptr = Box::into_raw(boxed) as *mut u8;
    ptr
}

#[no_mangle]
pub extern "C" fn freefall_hud_free(ptr: *mut u8, len: usize) {
    if ptr.is_null() {
        return;
    }
    unsafe {
        let slice = std::slice::from_raw_parts_mut(ptr, len);
        drop(Box::from_raw(slice as *mut [u8]));
    }
}
