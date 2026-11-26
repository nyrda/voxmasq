//! What the overlay shows, fed by the daemon's JSON lines and advanced every frame.

use std::collections::VecDeque;

use serde_json::Value;

pub const LEVEL_RATE: f64 = 25.0;
const HISTORY: usize = 96;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Hidden,
    Connecting,
    Recording,
    Flushing,
    Correcting,
    Draining,
    Done,
    Error,
}

impl State {
    pub fn parse(name: &str) -> State {
        match name {
            "connecting" => State::Connecting,
            "recording" => State::Recording,
            "flushing" => State::Flushing,
            "correcting" => State::Correcting,
            "draining" => State::Draining,
            "done" => State::Done,
            "error" => State::Error,
            _ => State::Hidden,
        }
    }

    pub fn busy(self) -> bool {
        matches!(self, State::Flushing | State::Correcting | State::Draining)
    }

    /// The recording has its outcome: the overlay only fades out from here.
    pub fn finished(self) -> bool {
        matches!(self, State::Done | State::Error)
    }
}

pub struct Model {
    pub state: State,
    pub message: String,
    pub changed: f64,
    queue: VecDeque<f64>,
    pub history: VecDeque<f64>,
    pub phase: f64,
    pub level: f64,
    /// Draft words with the time each one first appeared.
    pub words: Vec<Word>,
    pub loading: bool,
}

pub fn ease(current: f64, target: f64, dt: f64, speed: f64) -> f64 {
    target + (current - target) * (-speed * dt).exp()
}

impl Model {
    pub fn new() -> Model {
        Model {
            state: State::Hidden,
            message: String::new(),
            changed: 0.0,
            queue: VecDeque::new(),
            history: VecDeque::from(vec![0.0; HISTORY]),
            phase: 0.0,
            level: 0.0,
            words: Vec::new(),
            loading: false,
        }
    }

    pub fn handle(&mut self, message: &Value, now: f64) {
        let text = |key| message.get(key).and_then(Value::as_str).unwrap_or("");
        match text("type") {
            "state" => self.set_state(State::parse(text("state")), text("message"), now),
            "levels" => {
                if let Some(values) = message.get("values").and_then(Value::as_array) {
                    self.add_levels(values.iter().filter_map(Value::as_f64));
                }
            }
            "text" => self.set_text(text("text"), now),
            "loading" => {
                self.loading = message
                    .get("loading")
                    .and_then(Value::as_bool)
                    .unwrap_or(false)
            }
            _ => {}
        }
    }

    pub fn set_state(&mut self, state: State, message: &str, now: f64) {
        if state != self.state {
            self.changed = now;
            let starting = matches!(state, State::Connecting | State::Recording);
            if starting && matches!(self.state, State::Hidden | State::Done | State::Error) {
                self.words.clear();
                self.loading = false;
                self.history.iter_mut().for_each(|v| *v = 0.0);
                self.queue.clear();
            }
        }
        self.state = state;
        self.message = message.to_owned();
    }

    pub fn add_levels(&mut self, values: impl Iterator<Item = f64>) {
        self.queue.extend(values.map(|v| v.clamp(0.0, 1.0)));
        // Keep display latency bounded if the daemon delivers in bursts.
        while self.queue.len() > (LEVEL_RATE as usize) / 2 {
            let value = self.queue.pop_front().unwrap();
            self.push_history(value);
        }
    }

    fn push_history(&mut self, value: f64) {
        self.history.pop_front();
        self.history.push_back(value);
    }

    pub fn set_text(&mut self, text: &str, now: f64) {
        let mut kept = Vec::new();
        for (i, (text, gap)) in tokens(text).into_iter().enumerate() {
            let seen = match self.words.get(i) {
                Some(old) if old.text == text && old.gap == gap => old.seen,
                _ => now,
            };
            kept.push(Word { text, seen, gap });
        }
        self.words = kept;
    }

    pub fn tick(&mut self, dt: f64) {
        self.phase += dt * LEVEL_RATE;
        while self.phase >= 1.0 {
            self.phase -= 1.0;
            let value = match self.queue.pop_front() {
                Some(value) => value,
                None if self.state == State::Recording => self.history.back().unwrap() * 0.6,
                None => 0.0,
            };
            self.push_history(value);
        }
        let recent = self
            .history
            .iter()
            .rev()
            .take(3)
            .copied()
            .fold(0.0, f64::max);
        self.level = ease(self.level, recent, dt, 18.0);
    }

    /// Opacity of the whole pill: a short fade in, and a fade out after the outcome.
    pub fn alpha(&self, now: f64) -> f64 {
        let since = now - self.changed;
        match self.state {
            State::Hidden => 0.0,
            State::Done => (1.0 - (since - 0.9).max(0.0) / 0.35).max(0.0),
            State::Error => (1.0 - (since - 2.2).max(0.0) / 0.35).max(0.0),
            State::Connecting => (since / 0.16).min(1.0),
            _ => 1.0,
        }
    }
}

/// One unit of the ticker: a word, or one character of a script without spaces.
pub struct Word {
    pub text: String,
    /// When it first appeared, for its entrance.
    pub seen: f64,
    /// Whether a space separates it from the word before.
    pub gap: bool,
}

/// Chinese and Japanese characters, which are written without spaces.
fn unspaced(ch: char) -> bool {
    matches!(ch,
        '\u{3000}'..='\u{303f}' // CJK punctuation
        | '\u{3040}'..='\u{30ff}' // kana
        | '\u{31f0}'..='\u{31ff}'
        | '\u{3400}'..='\u{4dbf}' // Han
        | '\u{4e00}'..='\u{9fff}'
        | '\u{f900}'..='\u{faff}'
        | '\u{ff00}'..='\u{ffef}' // full-width forms
        | '\u{20000}'..='\u{3134f}')
}

/// Marks that belong to the character before them, such as variation selectors.
fn mark(ch: char) -> bool {
    matches!(ch,
        '\u{0300}'..='\u{036f}'
        | '\u{200d}'
        | '\u{3099}'..='\u{309a}'
        | '\u{fe00}'..='\u{fe0f}'
        | '\u{e0100}'..='\u{e01ef}')
}

/// Splits a draft at spaces, and Chinese and Japanese text per character, so
/// a revision that adds characters does not restart the ones already shown.
fn tokens(text: &str) -> Vec<(String, bool)> {
    let mut out: Vec<(String, bool)> = Vec::new();
    for chunk in text.split_whitespace() {
        let mut gap = true;
        let mut word = String::new();
        let mut after_unspaced = false;
        for ch in chunk.chars() {
            if unspaced(ch) {
                if !word.is_empty() {
                    out.push((std::mem::take(&mut word), gap));
                    gap = false;
                }
                out.push((ch.to_string(), gap));
                gap = false;
                after_unspaced = true;
            } else if mark(ch) && after_unspaced && word.is_empty() {
                out.last_mut().unwrap().0.push(ch);
            } else {
                word.push(ch);
                after_unspaced = false;
            }
        }
        if !word.is_empty() {
            out.push((word, gap));
        }
    }
    out
}

/// Synthetic speech for previews: a syllable-like envelope and timed words.
pub struct Script {
    fixed: Option<State>,
    rng: Rng,
    syllable: f64,
    target: f64,
    current: Option<State>,
    ticks: u64,
}

const SCRIPT_TEXT: &str = "Can you look at the recording pipeline and check why the output \
    drops the last word when I stop the dictation? I think the flush timeout is too short.";

impl Script {
    pub fn new(fixed: Option<State>) -> Script {
        Script {
            fixed,
            rng: Rng(0x9e37_79b9_7f4a_7c15),
            syllable: 0.0,
            target: 0.0,
            current: None,
            ticks: 0,
        }
    }

    /// Feeds the model everything due at time t, stepping levels at LEVEL_RATE.
    pub fn advance(&mut self, model: &mut Model, t: f64) {
        let phase = match self.fixed {
            None => t % 11.0,
            Some(_) => t.min(6.5),
        };
        let state = self.fixed.unwrap_or(if phase < 7.5 {
            State::Recording
        } else if phase < 9.2 {
            State::Correcting
        } else {
            State::Done
        });
        if self.current != Some(state) {
            self.current = Some(state);
            let message = match state {
                State::Done => "Pasted",
                State::Error => "Pasted uncorrected",
                _ => "",
            };
            model.set_state(state, message, t);
        }
        // A chosen outcome stays on screen instead of fading out.
        if self.fixed.is_some_and(State::finished) {
            model.changed = t;
        }
        while (self.ticks as f64) < t * LEVEL_RATE {
            self.ticks += 1;
            self.syllable -= 1.0 / LEVEL_RATE;
            if self.syllable <= 0.0 {
                self.syllable = self.rng.uniform(0.12, 0.28);
                self.target = if self.rng.next() < 0.12 {
                    0.0
                } else {
                    self.rng.uniform(0.35, 0.95)
                };
            }
            let value = if state == State::Recording {
                self.target * (0.75 + 0.25 * (self.ticks as f64 * 1.5).sin())
            } else {
                0.0
            };
            model.add_levels(std::iter::once(value));
        }
        let words: Vec<&str> = SCRIPT_TEXT.split(' ').collect();
        let shown = if state == State::Recording {
            (((phase - 0.4).max(0.0) * 2.6) as usize).min(words.len())
        } else {
            words.len()
        };
        model.set_text(&words[..shown].join(" "), t);
    }
}

/// A small deterministic generator, so previews look the same every run.
pub struct Rng(pub u64);

impl Rng {
    pub fn next(&mut self) -> f64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as f64 / (1u64 << 53) as f64
    }

    pub fn uniform(&mut self, low: f64, high: f64) -> f64 {
        low + (high - low) * self.next()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_new_recording_starts_from_a_clean_slate() {
        let mut model = Model::new();
        model.handle(&json!({"type": "state", "state": "recording"}), 0.0);
        model.handle(&json!({"type": "text", "text": "hello world"}), 0.0);
        model.handle(&json!({"type": "loading", "loading": true}), 0.0);
        model.handle(
            &json!({"type": "state", "state": "done", "message": "Pasted"}),
            1.0,
        );
        assert_eq!(model.words.len(), 2);
        model.handle(&json!({"type": "state", "state": "connecting"}), 2.0);
        assert!(model.words.is_empty());
        assert!(!model.loading);
    }

    #[test]
    fn revised_words_restart_their_entrance_but_kept_words_do_not() {
        let mut model = Model::new();
        model.set_text("one two", 1.0);
        model.set_text("one too three", 2.0);
        let seen: Vec<f64> = model.words.iter().map(|word| word.seen).collect();
        assert_eq!(seen, [1.0, 2.0, 2.0]);
    }

    #[test]
    fn chinese_and_japanese_are_split_per_character() {
        let mut model = Model::new();
        model.set_text("PipeWire模块 ok", 1.0);
        let words: Vec<(&str, bool)> = model
            .words
            .iter()
            .map(|w| (w.text.as_str(), w.gap))
            .collect();
        assert_eq!(
            words,
            [
                ("PipeWire", true),
                ("模", false),
                ("块", false),
                ("ok", true)
            ]
        );
        // A revision that adds characters keeps the entrance of those shown.
        model.set_text("我们今天", 2.0);
        model.set_text("我们今天在会议", 3.0);
        let seen: Vec<f64> = model.words.iter().map(|word| word.seen).collect();
        assert_eq!(seen, [2.0, 2.0, 2.0, 2.0, 3.0, 3.0, 3.0]);
    }

    #[test]
    fn the_outcome_fades_out_completely() {
        let mut model = Model::new();
        model.set_state(State::Done, "Pasted", 10.0);
        assert_eq!(model.alpha(10.5), 1.0);
        assert_eq!(model.alpha(11.3), 0.0);
        model.set_state(State::Error, "Dictation failed", 20.0);
        assert!(model.alpha(22.0) > 0.99);
        assert_eq!(model.alpha(22.6), 0.0);
    }
}
