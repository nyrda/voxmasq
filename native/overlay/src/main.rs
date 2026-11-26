//! voxmasq-overlay: the recording indicator, a small click-through layer surface.
//!
//! The daemon starts one for each recording and writes JSON lines to its stdin:
//! state changes, 25 Hz microphone levels, the live draft, and whether a local
//! model is loading. When stdin closes, the overlay fades out what it shows and
//! exits. Frames are drawn on the CPU into shared memory, so it loads no GPU
//! drivers.

mod fonts;
mod model;
mod paint;

use std::io::Read;
use std::process::ExitCode;
use std::time::{Duration, Instant};

use smithay_client_toolkit::compositor::{
    CompositorHandler, CompositorState, FrameCallbackData, Region,
};
use smithay_client_toolkit::dispatch2::Dispatch2;
use smithay_client_toolkit::output::{OutputHandler, OutputState};
use smithay_client_toolkit::reexports::calloop::generic::Generic;
use smithay_client_toolkit::reexports::calloop::timer::{TimeoutAction, Timer};
use smithay_client_toolkit::reexports::calloop::{EventLoop, Interest, Mode, PostAction};
use smithay_client_toolkit::reexports::calloop_wayland_source::WaylandSource;
use smithay_client_toolkit::reexports::client::globals::registry_queue_init;
use smithay_client_toolkit::reexports::client::protocol::{wl_output, wl_shm, wl_surface};
use smithay_client_toolkit::reexports::client::{Connection, Proxy, QueueHandle};
use smithay_client_toolkit::reexports::protocols::wp::fractional_scale::v1::client::{
    wp_fractional_scale_manager_v1::WpFractionalScaleManagerV1,
    wp_fractional_scale_v1::{self, WpFractionalScaleV1},
};
use smithay_client_toolkit::reexports::protocols::wp::viewporter::client::{
    wp_viewport::WpViewport, wp_viewporter::WpViewporter,
};
use smithay_client_toolkit::registry::{ProvidesRegistryState, RegistryState};
use smithay_client_toolkit::shell::WaylandSurface;
use smithay_client_toolkit::shell::wlr_layer::{
    Anchor, KeyboardInteractivity, Layer, LayerShell, LayerShellHandler, LayerSurface,
    LayerSurfaceConfigure,
};
use smithay_client_toolkit::shm::slot::{Buffer, SlotPool};
use smithay_client_toolkit::shm::{Shm, ShmHandler};
use smithay_client_toolkit::{delegate_dispatch2, delegate_registry, registry_handlers};
use tiny_skia::{Pixmap, PixmapPaint, Transform};

use model::{Model, Script, State};
use paint::{HEIGHT, Painter, SHADOW, Text, WIDTH, backdrop, surface_size};

const USAGE: &str = "usage: voxmasq-overlay [--position top|bottom] [--margin PX] [--demo]
       [--demo-state connecting|recording|correcting|done|error]
       [--render PNG [--frames] [--seconds S] [--backdrop dark|light]]

Shows the recording indicator, fed JSON lines on stdin. --demo plays synthetic
speech instead. --render draws a preview offscreen; with --frames, PNG must
hold %04d, as in frame-%04d.png, and gets one file per frame at 30 fps.";

struct Args {
    top: bool,
    margin: i32,
    demo: bool,
    demo_state: Option<State>,
    render: Option<String>,
    frames: bool,
    seconds: f64,
    light: bool,
}

fn parse_args() -> Result<Args, String> {
    let mut args = Args {
        top: false,
        margin: 48,
        demo: false,
        demo_state: None,
        render: None,
        frames: false,
        seconds: 4.5,
        light: false,
    };
    let mut argv = std::env::args().skip(1);
    while let Some(arg) = argv.next() {
        let mut value = |name: &str| argv.next().ok_or(format!("{name} needs a value"));
        match arg.as_str() {
            "--position" => match value("--position")?.as_str() {
                "top" => args.top = true,
                "bottom" => args.top = false,
                other => return Err(format!("unknown position {other:?}")),
            },
            "--margin" => {
                args.margin = value("--margin")?
                    .parse()
                    .map_err(|_| "--margin takes pixels")?
            }
            "--demo" => args.demo = true,
            "--demo-state" => {
                let name = value("--demo-state")?;
                match State::parse(&name) {
                    State::Hidden | State::Flushing | State::Draining => {
                        return Err(format!("unknown demo state {name:?}"));
                    }
                    state => args.demo_state = Some(state),
                }
            }
            "--render" => args.render = Some(value("--render")?),
            "--frames" => args.frames = true,
            "--seconds" => {
                args.seconds = value("--seconds")?
                    .parse()
                    .map_err(|_| "--seconds takes a number")?
            }
            "--backdrop" => match value("--backdrop")?.as_str() {
                "light" => args.light = true,
                "dark" => args.light = false,
                other => return Err(format!("unknown backdrop {other:?}")),
            },
            "-h" | "--help" => {
                println!("{USAGE}");
                std::process::exit(0);
            }
            other => return Err(format!("unknown argument {other:?}\n{USAGE}")),
        }
    }
    Ok(args)
}

/// Draws a preview over a stand-in backdrop, as one PNG or a series of frames.
fn render(args: &Args, path: &str, text: Text) -> Result<(), String> {
    if args.frames && !path.contains("%04d") {
        return Err(format!(
            "--frames needs %04d in the file name, not {path:?}"
        ));
    }
    let mut painter = Painter::new(text);
    let mut model = Model::new();
    let mut script = Script::new(args.demo_state);
    let (pad_x, pad_y, scale, fps) = (60.0, 34.0, 2.0, 30.0);
    let (width, height) = (WIDTH + 2.0 * pad_x, HEIGHT + 2.0 * pad_y);
    let count = (args.seconds * fps) as usize;
    for frame in 0..=count {
        let t = frame as f64 / fps;
        script.advance(&mut model, t);
        model.tick(1.0 / fps);
        if !args.frames && frame < count {
            continue;
        }
        let mut out = Pixmap::new((width * scale) as u32, (height * scale) as u32).unwrap();
        backdrop(
            &mut out,
            width,
            height,
            args.light,
            Transform::from_scale(scale, scale),
        );
        let pill = painter.render(&model, t, 1.0 / fps, scale);
        let (x, y) = (
            ((pad_x - SHADOW) * scale) as i32,
            ((pad_y - SHADOW) * scale) as i32,
        );
        out.draw_pixmap(
            x,
            y,
            pill.as_ref(),
            &PixmapPaint::default(),
            Transform::identity(),
            None,
        );
        let file = if args.frames {
            path.replace("%04d", &format!("{frame:04}"))
        } else {
            path.into()
        };
        out.save_png(&file).map_err(|e| format!("{file}: {e}"))?;
    }
    Ok(())
}

/// The mapped layer surface, present only while something is shown.
struct Surface {
    layer: LayerSurface,
    viewport: Option<WpViewport>,
    fractional: Option<WpFractionalScaleV1>,
    configured: bool,
    frame_pending: bool,
}

impl Drop for Surface {
    fn drop(&mut self) {
        if let Some(viewport) = self.viewport.take() {
            viewport.destroy();
        }
        if let Some(fractional) = self.fractional.take() {
            fractional.destroy();
        }
    }
}

struct App {
    registry: RegistryState,
    outputs: OutputState,
    compositor: CompositorState,
    layer_shell: LayerShell,
    shm: Shm,
    viewporter: Option<WpViewporter>,
    fractional_manager: Option<WpFractionalScaleManagerV1>,
    qh: QueueHandle<App>,
    pool: SlotPool,
    buffers: Vec<Buffer>,
    surface: Option<Surface>,
    integer_scale: i32,
    fractional_scale: Option<f32>,
    top: bool,
    margin: i32,
    model: Model,
    painter: Painter,
    script: Option<Script>,
    start: Instant,
    ticked: f64,
    drawn: f64,
    pending: Vec<u8>,
    input_closed: bool,
    exit: bool,
}

impl App {
    fn now(&self) -> f64 {
        self.start.elapsed().as_secs_f64()
    }

    fn scale(&self) -> f32 {
        match (&self.viewporter, self.fractional_scale) {
            (Some(_), Some(scale)) => scale,
            _ => self.integer_scale as f32,
        }
    }

    fn receive(&mut self, data: &[u8]) {
        self.pending.extend_from_slice(data);
        let now = self.now();
        while let Some(end) = self.pending.iter().position(|&b| b == b'\n') {
            let line: Vec<u8> = self.pending.drain(..=end).collect();
            if let Ok(message) = serde_json::from_slice::<serde_json::Value>(&line) {
                self.model.handle(&message, now);
            }
        }
        self.update();
    }

    /// No more updates: finish fading out an outcome, or hide right away.
    fn close_input(&mut self) {
        self.input_closed = true;
        if !self.model.state.finished() {
            self.model.set_state(State::Hidden, "", self.now());
        }
        self.update();
    }

    /// Advances the model and maps, unmaps, or exits to match it.
    fn update(&mut self) {
        let now = self.now();
        self.model.tick((now - self.ticked).min(0.1));
        self.ticked = now;
        if let Some(script) = &mut self.script {
            script.advance(&mut self.model, now);
        }
        if self.model.state.finished() && self.model.alpha(now) <= 0.0 {
            self.model.set_state(State::Hidden, "", now);
        }
        if self.model.state == State::Hidden {
            self.surface = None;
            self.buffers.clear();
            self.exit |= self.input_closed;
        } else if self.surface.is_none() {
            self.map();
        }
    }

    fn map(&mut self) {
        let qh = &self.qh;
        let wl_surface = self.compositor.create_surface(qh);
        let layer = self.layer_shell.create_layer_surface(
            qh,
            wl_surface,
            Layer::Overlay,
            Some("voxmasq"),
            None,
        );
        let margin = (self.margin - SHADOW as i32).max(0);
        if self.top {
            layer.set_anchor(Anchor::TOP);
            layer.set_margin(margin, 0, 0, 0);
        } else {
            layer.set_anchor(Anchor::BOTTOM);
            layer.set_margin(0, 0, margin, 0);
        }
        layer.set_keyboard_interactivity(KeyboardInteractivity::None);
        let (w, h) = surface_size();
        layer.set_size(w, h);
        // An empty input region lets every click through to the window below.
        if let Ok(region) = Region::new(&self.compositor) {
            layer
                .wl_surface()
                .set_input_region(Some(region.wl_region()));
        }
        let fractional = self
            .fractional_manager
            .as_ref()
            .filter(|_| self.viewporter.is_some())
            .map(|manager| manager.get_fractional_scale(layer.wl_surface(), qh, Fractional));
        let viewport = self.viewporter.as_ref().map(|viewporter| {
            let viewport = viewporter.get_viewport(layer.wl_surface(), qh, Silent);
            viewport.set_destination(w as i32, h as i32);
            viewport
        });
        layer.commit();
        self.surface = Some(Surface {
            layer,
            viewport,
            fractional,
            configured: false,
            frame_pending: false,
        });
    }

    fn draw(&mut self) {
        self.update();
        let scale = self.scale();
        let now = self.now();
        let Some(surface) = self.surface.as_mut() else {
            return;
        };
        if !surface.configured || surface.frame_pending {
            return;
        }
        let dt = (now - self.drawn).min(0.1);
        self.drawn = now;
        let pixmap = self.painter.render(&self.model, now, dt, scale);
        let (w, h) = (pixmap.width() as i32, pixmap.height() as i32);
        let stride = w * 4;
        let pool = &mut self.pool;
        self.buffers
            .retain(|b| b.height() == h && b.stride() == stride);
        let free = self.buffers.iter().position(|b| b.canvas(pool).is_some());
        let index = match free {
            Some(index) => index,
            None => {
                let Ok((buffer, _)) = pool.create_buffer(w, h, stride, wl_shm::Format::Argb8888)
                else {
                    return;
                };
                if self.buffers.len() >= 3 {
                    self.buffers.remove(0);
                }
                self.buffers.push(buffer);
                self.buffers.len() - 1
            }
        };
        let buffer = &self.buffers[index];
        let canvas = buffer.canvas(pool).unwrap();
        // tiny-skia keeps premultiplied RGBA; wl_shm's ARGB8888 is BGRA in memory.
        for (dst, src) in canvas
            .as_chunks_mut::<4>()
            .0
            .iter_mut()
            .zip(pixmap.data().as_chunks::<4>().0)
        {
            dst.copy_from_slice(&[src[2], src[1], src[0], src[3]]);
        }
        let wl_surface = surface.layer.wl_surface();
        if surface.viewport.is_some() {
            wl_surface.set_buffer_scale(1);
        } else {
            wl_surface.set_buffer_scale(self.integer_scale);
        }
        wl_surface.damage_buffer(0, 0, w, h);
        wl_surface.frame(&self.qh, FrameCallbackData(wl_surface.clone()));
        if buffer.attach_to(wl_surface).is_err() {
            return;
        }
        surface.frame_pending = true;
        surface.layer.commit();
    }
}

impl CompositorHandler for App {
    fn scale_factor_changed(
        &mut self,
        _: &Connection,
        _: &QueueHandle<Self>,
        _: &wl_surface::WlSurface,
        factor: i32,
    ) {
        self.integer_scale = factor.max(1);
    }

    fn transform_changed(
        &mut self,
        _: &Connection,
        _: &QueueHandle<Self>,
        _: &wl_surface::WlSurface,
        _: wl_output::Transform,
    ) {
    }

    fn frame(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_surface::WlSurface, _: u32) {
        if let Some(surface) = self.surface.as_mut() {
            surface.frame_pending = false;
        }
        self.draw();
    }

    fn surface_enter(
        &mut self,
        _: &Connection,
        _: &QueueHandle<Self>,
        _: &wl_surface::WlSurface,
        _: &wl_output::WlOutput,
    ) {
    }

    fn surface_leave(
        &mut self,
        _: &Connection,
        _: &QueueHandle<Self>,
        _: &wl_surface::WlSurface,
        _: &wl_output::WlOutput,
    ) {
    }
}

impl OutputHandler for App {
    fn output_state(&mut self) -> &mut OutputState {
        &mut self.outputs
    }
    fn new_output(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_output::WlOutput) {}
    fn update_output(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_output::WlOutput) {}
    fn output_destroyed(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_output::WlOutput) {}
}

impl LayerShellHandler for App {
    fn closed(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &LayerSurface) {
        self.exit = true;
    }

    fn configure(
        &mut self,
        _: &Connection,
        _: &QueueHandle<Self>,
        _: &LayerSurface,
        _: LayerSurfaceConfigure,
        _: u32,
    ) {
        if let Some(surface) = self.surface.as_mut() {
            surface.configured = true;
        }
        self.draw();
    }
}

impl ShmHandler for App {
    fn shm_state(&mut self) -> &mut Shm {
        &mut self.shm
    }
}

impl ProvidesRegistryState for App {
    fn registry(&mut self) -> &mut RegistryState {
        &mut self.registry
    }
    registry_handlers![OutputState];
}

/// User data for the fractional scale object, which reports the preferred scale.
struct Fractional;

impl Dispatch2<WpFractionalScaleV1, App> for Fractional {
    fn event(
        &self,
        app: &mut App,
        _: &WpFractionalScaleV1,
        event: wp_fractional_scale_v1::Event,
        _: &Connection,
        _: &QueueHandle<App>,
    ) {
        // A scale of zero would give an empty buffer, so it is ignored.
        if let wp_fractional_scale_v1::Event::PreferredScale { scale } = event
            && scale > 0
        {
            app.fractional_scale = Some(scale as f32 / 120.0);
        }
    }
}

/// User data for objects without events: the viewporter, viewports, and the
/// fractional scale manager.
struct Silent;

impl<I: Proxy> Dispatch2<I, App> for Silent {
    fn event(&self, _: &mut App, _: &I, _: I::Event, _: &Connection, _: &QueueHandle<App>) {}
}

delegate_registry!(App);
delegate_dispatch2!(App);

fn run(args: Args, text: Text) -> Result<(), String> {
    let connection =
        Connection::connect_to_env().map_err(|e| format!("no Wayland display: {e}"))?;
    let (globals, queue) = registry_queue_init(&connection).map_err(|e| e.to_string())?;
    let qh = queue.handle();
    let compositor = CompositorState::bind(&globals, &qh).map_err(|e| e.to_string())?;
    let layer_shell = LayerShell::bind(&globals, &qh)
        .map_err(|_| "the compositor does not support wlr-layer-shell")?;
    let shm = Shm::bind(&globals, &qh).map_err(|e| e.to_string())?;
    let (w, h) = Painter::buffer_size(1.0);
    let pool = SlotPool::new((w * h * 4 * 2) as usize, &shm).map_err(|e| e.to_string())?;
    let mut app = App {
        registry: RegistryState::new(&globals),
        outputs: OutputState::new(&globals, &qh),
        viewporter: globals.bind(&qh, 1..=1, Silent).ok(),
        fractional_manager: globals.bind(&qh, 1..=1, Silent).ok(),
        compositor,
        layer_shell,
        shm,
        qh: qh.clone(),
        pool,
        buffers: Vec::new(),
        surface: None,
        integer_scale: 1,
        fractional_scale: None,
        top: args.top,
        margin: args.margin,
        model: Model::new(),
        painter: Painter::new(text),
        script: args.demo.then(|| Script::new(args.demo_state)),
        start: Instant::now(),
        ticked: 0.0,
        drawn: 0.0,
        pending: Vec::new(),
        input_closed: false,
        exit: false,
    };

    let mut event_loop: EventLoop<App> = EventLoop::try_new().map_err(|e| e.to_string())?;
    let handle = event_loop.handle();
    WaylandSource::new(connection, queue)
        .insert(handle.clone())
        .map_err(|e| e.error.to_string())?;
    if !args.demo {
        let stdin = Generic::new(std::io::stdin(), Interest::READ, Mode::Level);
        handle
            .insert_source(stdin, |_, stdin, app: &mut App| {
                let mut buffer = [0u8; 65536];
                // SAFETY: reading does not replace or close the descriptor.
                match unsafe { stdin.get_mut() }.read(&mut buffer) {
                    Ok(0) => {
                        app.close_input();
                        Ok(PostAction::Remove)
                    }
                    Ok(n) => {
                        app.receive(&buffer[..n]);
                        Ok(PostAction::Continue)
                    }
                    Err(e) if e.kind() == std::io::ErrorKind::Interrupted => {
                        Ok(PostAction::Continue)
                    }
                    Err(_) => {
                        app.close_input();
                        Ok(PostAction::Remove)
                    }
                }
            })
            .map_err(|e| e.to_string())?;
    }
    // Frame callbacks drive drawing; this keeps fades and exits on time even
    // when the compositor sends none, such as on a powered-off output.
    let tick = Duration::from_millis(100);
    handle
        .insert_source(
            Timer::from_duration(Duration::ZERO),
            move |_, _, app: &mut App| {
                app.draw();
                TimeoutAction::ToDuration(tick)
            },
        )
        .map_err(|e| e.to_string())?;

    while !app.exit {
        event_loop
            .dispatch(None, &mut app)
            .map_err(|e| e.to_string())?;
    }
    Ok(())
}

fn main() -> ExitCode {
    let result = parse_args().and_then(|args| {
        let text = Text::new()?;
        match &args.render {
            Some(path) => render(&args, &path.clone(), text),
            None => run(args, text),
        }
    });
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("voxmasq-overlay: {error}");
            ExitCode::FAILURE
        }
    }
}
