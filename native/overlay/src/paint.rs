//! Draws the pill: a dark capsule with a pulsing dot, scrolling mirrored level
//! bars, and the live draft words or the current status.

use std::collections::HashMap;

use swash::scale::{Render, ScaleContext, Source};
use swash::shape::ShapeContext;
use swash::zeno::{Format, Vector};
use tiny_skia::{
    Color, FillRule, GradientStop, LinearGradient, Paint, Path, PathBuilder, Pixmap, Point, Shader,
    SpreadMode, Stroke, Transform,
};

use crate::fonts::{self, Face, Fallback};
use crate::model::{Model, State, ease};

pub const WIDTH: f32 = 380.0;
pub const HEIGHT: f32 = 44.0;
const RADIUS: f32 = 22.0;
/// Room around the card for its shadow.
pub const SHADOW: f32 = 14.0;
const FONT_SIZE: f32 = 14.0;
const FONT_WEIGHT: f32 = 500.0;
const WORD_CACHE: usize = 1024;
/// Shaped glyphs kept across cached words, about 512 KB.
const GLYPH_BUDGET: usize = 65_536;

/// The surface's size in logical pixels, shadow included.
pub fn surface_size() -> (u32, u32) {
    (
        (WIDTH + 2.0 * SHADOW) as u32,
        (HEIGHT + 2.0 * SHADOW) as u32,
    )
}

type Rgb = (f32, f32, f32);

fn accent(state: State) -> Rgb {
    match state {
        s if s.busy() => (0.62, 0.52, 1.0),
        State::Done => (0.36, 0.86, 0.56),
        State::Error => (1.0, 0.72, 0.3),
        _ => (1.0, 0.36, 0.38),
    }
}

fn label(model: &Model) -> &str {
    match model.state {
        State::Done | State::Error => &model.message,
        State::Connecting | State::Flushing if model.loading => "Loading model",
        State::Connecting => "Starting",
        State::Flushing => "Finishing",
        State::Correcting => "Correcting",
        State::Draining => "Pasting",
        _ => "",
    }
}

fn color(r: f32, g: f32, b: f32, a: f32) -> Color {
    Color::from_rgba(r, g, b, a.clamp(0.0, 1.0)).unwrap()
}

fn solid(c: Color) -> Paint<'static> {
    Paint {
        shader: Shader::SolidColor(c),
        anti_alias: true,
        ..Paint::default()
    }
}

fn rounded(x: f32, y: f32, w: f32, h: f32, r: f32) -> Option<Path> {
    let r = r.min(w / 2.0).min(h / 2.0).max(0.0);
    // Control point distance for a quarter circle made of one cubic.
    let k = r * 0.552_284_8;
    let mut pb = PathBuilder::new();
    pb.move_to(x + r, y);
    pb.line_to(x + w - r, y);
    pb.cubic_to(x + w - r + k, y, x + w, y + r - k, x + w, y + r);
    pb.line_to(x + w, y + h - r);
    pb.cubic_to(x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h);
    pb.line_to(x + r, y + h);
    pb.cubic_to(x + r - k, y + h, x, y + h - r + k, x, y + h - r);
    pb.line_to(x, y + r);
    pb.cubic_to(x, y + r - k, x + r - k, y, x + r, y);
    pb.close();
    pb.finish()
}

/// Piecewise linear interpolation between (position, value) stops.
fn ramp(stops: &[(f32, [f32; 4])], t: f32) -> [f32; 4] {
    let first = stops[0];
    if t <= first.0 {
        return first.1;
    }
    for pair in stops.windows(2) {
        let ((a, ca), (b, cb)) = (pair[0], pair[1]);
        if t <= b {
            let f = if b > a { (t - a) / (b - a) } else { 1.0 };
            return std::array::from_fn(|i| ca[i] + (cb[i] - ca[i]) * f);
        }
    }
    stops[stops.len() - 1].1
}

struct Shaped {
    /// Faces, glyph ids, and x and y offsets from the word's start, in logical
    /// pixels, with y pointing up as the shaper gives it.
    glyphs: Vec<(usize, u16, f32, f32)>,
    width: f32,
}

/// Inter, plus fallback faces for characters it lacks, shaped and rasterized
/// with swash and cached per word and glyph.
pub struct Text {
    /// Inter first, then fallback faces in the order they were needed.
    faces: Vec<Face>,
    fallback: Fallback,
    shaper: ShapeContext,
    scaler: ScaleContext,
    words: HashMap<String, Shaped>,
    /// Glyphs held by `words`.
    cached: usize,
    /// Glyph masks by face, id, pixel size, and quarter-pixel offset.
    glyphs: HashMap<(usize, u16, u32, u8, u8), swash::scale::image::Image>,
    ascent: f32,
    descent: f32,
}

impl Text {
    /// Text in the overlay's font, found as `fonts` describes.
    pub fn new() -> Result<Text, String> {
        let (inter, fallback) = fonts::primary(FONT_WEIGHT)?;
        let metrics = inter.font.metrics(&inter.coords).scale(FONT_SIZE);
        Ok(Text {
            faces: vec![inter],
            fallback,
            shaper: ShapeContext::new(),
            scaler: ScaleContext::new(),
            words: HashMap::new(),
            cached: 0,
            glyphs: HashMap::new(),
            ascent: metrics.ascent,
            descent: metrics.descent,
        })
    }

    fn shaped(&mut self, text: &str) -> &Shaped {
        if !self.words.contains_key(text) {
            // Revisions keep adding words, and a draft without spaces is one
            // long word that changes each time, so the cache starts over when
            // it holds too many words or glyphs.
            if self.words.len() >= WORD_CACHE || self.cached >= GLYPH_BUDGET {
                self.words.clear();
                self.cached = 0;
            }
            let mut glyphs = Vec::new();
            let mut x = 0.0;
            for (face, run) in self.runs(text) {
                let Face { font, coords } = &self.faces[face];
                let mut shaper = self
                    .shaper
                    .builder(*font)
                    .size(FONT_SIZE)
                    .normalized_coords(coords)
                    .build();
                shaper.add_str(run);
                shaper.shape_with(|cluster| {
                    for glyph in cluster.glyphs {
                        glyphs.push((face, glyph.id, x + glyph.x, glyph.y));
                        x += glyph.advance;
                    }
                });
            }
            self.cached += glyphs.len();
            self.words
                .insert(text.to_owned(), Shaped { glyphs, width: x });
        }
        &self.words[text]
    }

    /// Splits text into runs that one face draws: Inter where it can, else a
    /// fallback face. Characters no face has stay with Inter.
    fn runs<'a>(&mut self, text: &'a str) -> Vec<(usize, &'a str)> {
        let mut runs: Vec<(usize, &'a str)> = Vec::new();
        let mut start = 0;
        let mut current = 0;
        for (i, ch) in text.char_indices() {
            let face = if self.faces[0].has(ch) {
                0
            } else {
                self.fallback
                    .face(ch, &mut self.faces, FONT_WEIGHT)
                    .unwrap_or(0)
            };
            if i > 0 && face != current {
                runs.push((current, &text[start..i]));
                start = i;
            }
            current = face;
        }
        if start < text.len() {
            runs.push((current, &text[start..]));
        }
        runs
    }

    pub fn width(&mut self, text: &str) -> f32 {
        self.shaped(text).width
    }

    /// Top of a line box of height h centered in a band starting at y.
    fn centered(&self, y: f32, h: f32) -> f32 {
        y + (h - (self.ascent + self.descent)) / 2.0 + self.ascent
    }

    /// Draws text with its left edge at x and its baseline at y, in logical
    /// pixels. `paint` gives the premultiplied color at a device x, or none.
    fn draw(
        &mut self,
        pixmap: &mut Pixmap,
        text: &str,
        x: f32,
        y: f32,
        scale: f32,
        paint: &dyn Fn(f32) -> Option<[f32; 4]>,
    ) {
        let glyphs = self.shaped(text).glyphs.clone();
        let size = FONT_SIZE * scale;
        let size_key = (size * 64.0) as u32;
        let (pw, ph) = (pixmap.width() as i32, pixmap.height() as i32);
        let data = pixmap.data_mut();
        for (face, id, gx, gy) in glyphs {
            // Marks the shaper raises or lowers, such as stacked diacritics.
            let (px, py) = ((x + gx) * scale, (y - gy) * scale);
            let (fx, fy) = (
                (px.fract() * 4.0).floor() as u8,
                (py.fract() * 4.0).floor() as u8,
            );
            let key = (face, id, size_key, fx, fy);
            if !self.glyphs.contains_key(&key) {
                let Face { font, coords } = &self.faces[face];
                let mut scaler = self
                    .scaler
                    .builder(*font)
                    .size(size)
                    .hint(false)
                    .normalized_coords(coords)
                    .build();
                let image = Render::new(&[Source::Outline])
                    .format(Format::Alpha)
                    .offset(Vector::new(fx as f32 / 4.0, fy as f32 / 4.0))
                    .render(&mut scaler, id)
                    .unwrap_or_default();
                self.glyphs.insert(key, image);
            }
            let image = &self.glyphs[&key];
            let p = image.placement;
            let left = px.floor() as i32 + p.left;
            let top = py.floor() as i32 - p.top;
            for row in 0..p.height as i32 {
                let ty = top + row;
                if ty < 0 || ty >= ph {
                    continue;
                }
                for col in 0..p.width as i32 {
                    let tx = left + col;
                    if tx < 0 || tx >= pw {
                        continue;
                    }
                    let coverage = image.data[(row * p.width as i32 + col) as usize];
                    if coverage == 0 {
                        continue;
                    }
                    let Some(src) = paint(tx as f32 + 0.5) else {
                        continue;
                    };
                    let c = coverage as f32 / 255.0;
                    let i = ((ty * pw + tx) * 4) as usize;
                    let keep = 1.0 - src[3] * c;
                    for ch in 0..4 {
                        let value = src[ch] * c * 255.0 + data[i + ch] as f32 * keep;
                        data[i + ch] = value.round().clamp(0.0, 255.0) as u8;
                    }
                }
            }
        }
    }
}

fn premultiplied(c: [f32; 4]) -> [f32; 4] {
    [c[0] * c[3], c[1] * c[3], c[2] * c[3], c[3]]
}

pub struct Painter {
    text: Text,
    base: Option<(f32, Pixmap)>,
    frame: Option<Pixmap>,
    /// How far the ticker has scrolled its words to the left.
    offset: Option<f32>,
}

impl Painter {
    pub fn new(text: Text) -> Painter {
        Painter {
            text,
            base: None,
            frame: None,
            offset: None,
        }
    }

    /// Pixel size of the buffer at a scale, rounded as wp_fractional_scale_v1 asks.
    pub fn buffer_size(scale: f32) -> (u32, u32) {
        let (w, h) = surface_size();
        (
            (w as f32 * scale).round().max(1.0) as u32,
            (h as f32 * scale).round().max(1.0) as u32,
        )
    }

    /// The shadow and the card never change, so they are drawn once per scale.
    fn base(&mut self, scale: f32) -> &Pixmap {
        if self.base.as_ref().is_none_or(|(s, _)| *s != scale) {
            let (w, h) = Self::buffer_size(scale);
            let mut pixmap = Pixmap::new(w, h).unwrap();
            let t = Transform::from_scale(scale, scale).pre_translate(SHADOW, SHADOW);
            // A soft shadow separates the card from light and busy content.
            for i in (1..=SHADOW as i32).rev() {
                let i = i as f32;
                let path = rounded(-i, -i + 3.0, WIDTH + 2.0 * i, HEIGHT + 2.0 * i, RADIUS + i);
                let alpha = 0.022 * (1.0 - i / SHADOW);
                pixmap.fill_path(
                    &path.unwrap(),
                    &solid(color(0.0, 0.0, 0.0, alpha)),
                    FillRule::Winding,
                    t,
                    None,
                );
            }
            let card = rounded(0.5, 0.5, WIDTH - 1.0, HEIGHT - 1.0, RADIUS).unwrap();
            pixmap.fill_path(
                &card,
                &solid(color(0.08, 0.08, 0.1, 0.9)),
                FillRule::Winding,
                t,
                None,
            );
            let sheen = LinearGradient::new(
                Point::from_xy(0.0, 0.0),
                Point::from_xy(0.0, HEIGHT),
                vec![
                    GradientStop::new(0.0, color(1.0, 1.0, 1.0, 0.07)),
                    GradientStop::new(0.5, color(1.0, 1.0, 1.0, 0.0)),
                ],
                SpreadMode::Pad,
                Transform::identity(),
            )
            .unwrap();
            let paint = Paint {
                shader: sheen,
                anti_alias: true,
                ..Paint::default()
            };
            pixmap.fill_path(&card, &paint, FillRule::Winding, t, None);
            let stroke = Stroke {
                width: 1.0,
                ..Stroke::default()
            };
            pixmap.stroke_path(&card, &solid(color(1.0, 1.0, 1.0, 0.1)), &stroke, t, None);
            self.base = Some((scale, pixmap));
        }
        &self.base.as_ref().unwrap().1
    }

    /// Draws one frame at a buffer scale; `now` and `dt` are in seconds.
    pub fn render(&mut self, model: &Model, now: f64, dt: f64, scale: f32) -> &Pixmap {
        let base = self.base(scale).clone();
        let mut frame = match self.frame.take() {
            Some(frame) if frame.width() == base.width() && frame.height() == base.height() => {
                frame
            }
            _ => base.clone(),
        };
        frame.data_mut().copy_from_slice(base.data());
        let t = Transform::from_scale(scale, scale).pre_translate(SHADOW, SHADOW);
        let nowf = now as f32;
        let (r, g, b) = accent(model.state);
        let cy = HEIGHT / 2.0;
        let level = model.level as f32;

        if model.state == State::Recording {
            let halo = PathBuilder::from_circle(22.0, cy, 7.0 + 5.0 * level).unwrap();
            frame.fill_path(
                &halo,
                &solid(color(r, g, b, 0.18 + 0.25 * level)),
                FillRule::Winding,
                t,
                None,
            );
        }
        let pulse = 0.5 + 0.5 * (nowf * 3.2).sin();
        let dot_alpha = if model.state == State::Connecting {
            0.5 + 0.4 * pulse
        } else {
            0.95
        };
        let dot = PathBuilder::from_circle(22.0, cy, 4.5).unwrap();
        frame.fill_path(
            &dot,
            &solid(color(r, g, b, dot_alpha)),
            FillRule::Winding,
            t,
            None,
        );

        self.bars(&mut frame, model, t, nowf, (r, g, b));

        let (x, w) = (172.0, WIDTH - 172.0 - 18.0);
        let origin = (scale * SHADOW, scale);
        if model.state == State::Recording {
            self.ticker(&mut frame, model, x, w, dt as f32, nowf, origin);
        } else {
            self.status(&mut frame, model, x + 14.0, w - 14.0, nowf, t, origin);
        }

        let alpha = model.alpha(now) as f32;
        if alpha < 1.0 {
            for v in frame.data_mut() {
                *v = (*v as f32 * alpha).round() as u8;
            }
        }
        self.frame = Some(frame);
        self.frame.as_ref().unwrap()
    }

    fn bars(&self, pixmap: &mut Pixmap, model: &Model, t: Transform, now: f32, c: Rgb) {
        let (x, cy, w, max_h, count, bar_w) = (40.0, HEIGHT / 2.0, 118.0, 26.0, 20usize, 3.0);
        let gap = (w - count as f32 * bar_w) / (count - 1) as f32;
        let phase = model.phase as f32;
        let values = model.history.iter().skip(model.history.len() - count);
        for (i, value) in values.enumerate() {
            let fi = i as f32;
            let value = match model.state {
                State::Connecting => 0.08 + 0.06 * (now * 5.0 - fi * 0.5).sin(),
                s if s.busy() => 0.18 + 0.16 * (1.0 + (now * 6.0 - fi * 0.45).sin()) / 2.0,
                State::Done | State::Error => 0.06,
                _ => *value as f32,
            };
            let h = (value * max_h).max(bar_w);
            let bx = x + fi * (bar_w + gap) - phase * (bar_w + gap);
            let edge = 1.0f32
                .min((fi - phase + 1.0) / 4.0)
                .min((count as f32 - 1.0 - fi + phase) / 2.0 + 0.4)
                .max(0.0);
            let alpha = edge * (0.55 + 0.45 * (value * 1.6).min(1.0));
            if let Some(bar) = rounded(bx, cy - h / 2.0, bar_w, h, bar_w / 2.0) {
                pixmap.fill_path(
                    &bar,
                    &solid(color(c.0, c.1, c.2, alpha)),
                    FillRule::Winding,
                    t,
                    None,
                );
            }
        }
    }

    /// Draft words on one line, easing left as new ones arrive, faded at the edges.
    #[allow(clippy::too_many_arguments)]
    fn ticker(
        &mut self,
        pixmap: &mut Pixmap,
        model: &Model,
        x: f32,
        w: f32,
        dt: f32,
        now: f32,
        (shift, scale): (f32, f32),
    ) {
        let ink = [0.95, 0.95, 0.97, 0.95];
        let baseline = self.text.centered(SHADOW, HEIGHT);
        let (left, right) = (shift + x * scale, shift + (x + w) * scale);
        if model.words.is_empty() {
            let placeholder = if model.loading {
                "Loading model"
            } else {
                "Listening"
            };
            let c = premultiplied([ink[0], ink[1], ink[2], ink[3] * 0.55]);
            self.text
                .draw(pixmap, placeholder, SHADOW + x, baseline, scale, &|_| {
                    Some(c)
                });
            self.offset = None;
            return;
        }
        let space = self.text.width("a a") - 2.0 * self.text.width("a");
        let mut positions = Vec::with_capacity(model.words.len());
        let mut total = 0.0;
        for (i, word) in model.words.iter().enumerate() {
            if i > 0 && word.gap {
                total += space;
            }
            positions.push((word.text.as_str(), word.seen as f32, total));
            total += self.text.width(&word.text);
        }
        let target = if total > w { total - w } else { 0.0 };
        let offset = match self.offset {
            None => target,
            Some(offset) => ease(offset as f64, target as f64, dt as f64, 14.0) as f32,
        };
        self.offset = Some(offset);
        let edge = (36.0 / w.max(1.0)).min(0.28);
        let mut stops = Vec::with_capacity(4);
        if total > w || offset > 0.0 {
            stops.push((0.0, [0.0; 4]));
            stops.push((edge, [1.0; 4]));
        } else {
            stops.push((0.0, [1.0; 4]));
        }
        // Incoming words slide in from the right edge; fade them rather than clip.
        stops.push((1.0 - (14.0 / w.max(1.0)).min(0.1), [1.0; 4]));
        stops.push((1.0, [0.0; 4]));
        for (word, seen, start) in positions {
            let px = x + start - offset;
            let ww = self.text.width(word);
            if px + ww < x || px > x + w {
                continue;
            }
            let age = ((now - seen) / 0.22).clamp(0.0, 1.0);
            let c = premultiplied([ink[0], ink[1], ink[2], ink[3] * age]);
            let fade = |dx: f32| {
                if dx < left || dx >= right {
                    return None;
                }
                let m = ramp(&stops, (dx - left) / (right - left))[3];
                Some(c.map(|v| v * m))
            };
            let y = baseline + (1.0 - age) * 5.0;
            self.text.draw(pixmap, word, SHADOW + px, y, scale, &fade);
        }
    }

    /// The status label, with a highlight sweeping through it while work is pending.
    #[allow(clippy::too_many_arguments)]
    fn status(
        &mut self,
        pixmap: &mut Pixmap,
        model: &Model,
        x: f32,
        w: f32,
        now: f32,
        t: Transform,
        (shift, scale): (f32, f32),
    ) {
        let mut text = label(model).to_owned();
        // Long outcomes such as several applied instructions end in an ellipsis.
        if self.text.width(&text) > w {
            while !text.is_empty() && self.text.width(&format!("{text}…")) > w {
                text.pop();
            }
            text = format!("{}…", text.trim_end());
        }
        let tw = self.text.width(&text);
        let baseline = self.text.centered(SHADOW, HEIGHT);
        let (r, g, b) = accent(model.state);
        let changed = model.changed as f32;
        if model.state == State::Connecting || model.state.busy() {
            let p = ((now - changed) * 0.8).rem_euclid(1.0);
            let dim = [1.0, 1.0, 1.0, 0.55];
            let tint = [r * 0.3 + 0.7, g * 0.3 + 0.7, b * 0.3 + 0.7, 1.0];
            let stops = [
                (0.0, dim),
                ((p - 0.15).max(0.0), dim),
                (p, tint),
                ((p + 0.15).min(1.0), dim),
                (1.0, dim),
            ];
            let (start, end) = (shift + (x - 60.0) * scale, shift + (x + tw + 60.0) * scale);
            let shimmer = |dx: f32| Some(premultiplied(ramp(&stops, (dx - start) / (end - start))));
            self.text
                .draw(pixmap, &text, SHADOW + x, baseline, scale, &shimmer);
        } else {
            let c = premultiplied([0.94, 0.94, 0.96, 0.95]);
            self.text
                .draw(pixmap, &text, SHADOW + x, baseline, scale, &|_| Some(c));
        }
        if model.state == State::Done {
            let (cx, cy) = (x - 12.0, HEIGHT / 2.0);
            let mut pb = PathBuilder::new();
            pb.move_to(cx - 4.0, cy);
            pb.line_to(cx - 1.0, cy + 3.0);
            pb.line_to(cx + 4.0, cy - 3.0);
            let stroke = Stroke {
                width: 2.0,
                ..Stroke::default()
            };
            pixmap.stroke_path(
                &pb.finish().unwrap(),
                &solid(color(r, g, b, 1.0)),
                &stroke,
                t,
                None,
            );
        }
    }
}

/// Plain stand-ins for application content behind the overlay in previews.
pub fn backdrop(pixmap: &mut Pixmap, width: f32, height: f32, light: bool, t: Transform) {
    let mut rng = crate::model::Rng(0x2545_f491_4f6c_dd1d);
    if light {
        pixmap.fill(color(0.96, 0.96, 0.95, 1.0));
        for i in 0..(height / 22.0) as i32 {
            let w = rng.uniform(0.35, 0.92) as f32 * (width - 80.0);
            let a = if i % 7 != 0 { 0.55 } else { 0.85 };
            let line = rounded(40.0, 20.0 + i as f32 * 22.0, w, 7.0, 3.5).unwrap();
            pixmap.fill_path(
                &line,
                &solid(color(0.2, 0.22, 0.26, a)),
                FillRule::Winding,
                t,
                None,
            );
        }
        return;
    }
    pixmap.fill(color(0.11, 0.12, 0.15, 1.0));
    let colors = [
        (0.55, 0.75, 1.0),
        (0.8, 0.6, 1.0),
        (0.6, 0.9, 0.6),
        (0.95, 0.75, 0.45),
        (0.75, 0.78, 0.82),
    ];
    for i in 0..(height / 20.0) as i32 {
        let mut x = 40.0 + [0.0, 0.0, 24.0, 48.0][(rng.next() * 4.0) as usize];
        for _ in 0..1 + (rng.next() * 4.0) as usize {
            let w = rng.uniform(20.0, 110.0) as f32;
            if x + w > width - 30.0 {
                break;
            }
            let (r, g, b) = colors[(rng.next() * colors.len() as f64) as usize];
            let word = rounded(x, 18.0 + i as f32 * 20.0, w, 7.0, 3.5).unwrap();
            pixmap.fill_path(
                &word,
                &solid(color(r, g, b, 0.75)),
                FillRule::Winding,
                t,
                None,
            );
            x += w + 9.0;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_draft_without_spaces_keeps_the_word_cache_small() {
        let mut text = Text::new().unwrap();
        // Each revision of a draft without spaces is one new, long word.
        let draft = "abcdefghij".repeat(400);
        for end in 3000..3300 {
            text.width(&draft[..end]);
        }
        assert!(text.cached <= GLYPH_BUDGET + draft.len());
    }
}
