"""Recording indicator: a small, click-through Wayland layer surface.

Runs as its own process with GTK 4 and gtk4-layer-shell. The daemon writes JSON
lines to stdin: state changes, 25 Hz microphone levels, and the live transcript tail.
"""

import argparse
import ctypes
import json
import math
import os
import random
import sys
import time
from collections import deque


def load_layer_shell():
    """gtk4-layer-shell must load before libwayland-client, which GTK links, or it
    cannot hook GTK's Wayland surfaces. Loading it before gi imports GTK does that,
    as upstream's Python example shows; the Nix package preloads it instead."""
    for name in ("libgtk4-layer-shell.so.0", "libgtk4-layer-shell.so"):
        try:
            ctypes.CDLL(name)
            return
        except OSError:
            pass


load_layer_shell()

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("PangoCairo", "1.0")
import cairo
from gi.repository import GLib, Gtk, Pango, PangoCairo
from gi.repository import Gtk4LayerShell as Layer

LEVEL_RATE = 25
STYLES = ("pill", "wave", "orb", "caption")
LABELS = {
    "connecting": "Starting",
    "flushing": "Finishing",
    "correcting": "Correcting",
    "draining": "Pasting",
}
BUSY = {"flushing", "correcting", "draining"}


def rounded(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def ease(current, target, dt, speed):
    return target + (current - target) * math.exp(-speed * dt)


class Model:
    """Indicator state shared by every style."""

    def __init__(self):
        self.state = "hidden"
        self.message = ""
        self.changed = time.monotonic()
        self.queue = deque()
        self.history = deque([0.0] * 96, maxlen=96)
        self.phase = 0.0
        self.level = 0.0
        self.words = []
        self.loading = False

    def handle(self, message, now):
        kind = message.get("type")
        if kind == "state":
            self.set_state(message.get("state", "hidden"), message.get("message", ""), now)
        elif kind == "levels":
            self.add_levels(message.get("values", ()))
        elif kind == "text":
            self.set_text(message.get("text", ""), now)
        elif kind == "loading":
            self.loading = bool(message.get("loading"))

    def set_state(self, state, message="", now=None):
        if state != self.state:
            self.changed = time.monotonic() if now is None else now
            if state in {"connecting", "recording"} and self.state in {"hidden", "done", "error"}:
                self.words = []
                self.loading = False
                self.history.extend([0.0] * self.history.maxlen)
                self.queue.clear()
        self.state = state
        self.message = message

    def add_levels(self, values):
        self.queue.extend(max(0.0, min(1.0, float(v))) for v in values)
        # Keep display latency bounded if the daemon delivers in bursts.
        while len(self.queue) > LEVEL_RATE // 2:
            self.history.append(self.queue.popleft())

    def set_text(self, text, now):
        words = text.split()
        kept = []
        for i, word in enumerate(words):
            if i < len(self.words) and self.words[i][0] == word:
                kept.append(self.words[i])
            else:
                kept.append((word, now))
        self.words = kept

    def tick(self, dt):
        self.phase += dt * LEVEL_RATE
        while self.phase >= 1:
            self.phase -= 1
            if self.queue:
                self.history.append(self.queue.popleft())
            else:
                self.history.append(self.history[-1] * 0.6 if self.state == "recording" else 0.0)
        self.level = ease(self.level, max(list(self.history)[-3:]), dt, 18)


class Ticker:
    """Words laid out on one line, easing left as new words arrive."""

    def __init__(self, font, align="left"):
        self.font = Pango.FontDescription.from_string(font)
        self.align = align
        self.offset = None
        self.widths = {}

    def layout(self, cr, text):
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(self.font)
        layout.set_text(text, -1)
        return layout

    def width(self, cr, word):
        if word not in self.widths:
            self.widths[word] = self.layout(cr, word).get_pixel_size()[0]
        return self.widths[word]

    def draw(self, cr, model, x, y, w, h, dt, color, now, placeholder=""):
        if not model.words:
            if placeholder:
                layout = self.layout(cr, placeholder)
                tw, th = layout.get_pixel_size()
                tx = x if self.align == "left" else x + (w - tw) / 2
                cr.set_source_rgba(*color[:3], color[3] * 0.55)
                cr.move_to(tx, y + (h - th) / 2)
                PangoCairo.show_layout(cr, layout)
            self.offset = None
            return
        space = self.width(cr, "a a") - 2 * self.width(cr, "a")
        positions, total = [], 0
        for word, seen in model.words:
            positions.append((word, seen, total))
            total += self.width(cr, word) + space
        total -= space
        if total > w:
            target = total - w
        elif self.align == "center":
            target = -(w - total) / 2
        else:
            target = 0
        self.offset = target if self.offset is None else ease(self.offset, target, dt, 14)
        cr.save()
        cr.rectangle(x, y, w, h)
        cr.clip()
        cr.push_group()
        for word, seen, left in positions:
            px = x + left - self.offset
            ww = self.width(cr, word)
            if px + ww < x or px > x + w:
                continue
            age = min(1.0, (now - seen) / 0.22)
            layout = self.layout(cr, word)
            th = layout.get_pixel_size()[1]
            cr.set_source_rgba(*color[:3], color[3] * age)
            cr.move_to(px, y + (h - th) / 2 + (1 - age) * 5)
            PangoCairo.show_layout(cr, layout)
        cr.pop_group_to_source()
        fade = cairo.LinearGradient(x, 0, x + w, 0)
        edge = min(0.28, 36 / max(w, 1))
        if total > w or self.offset > 0:
            fade.add_color_stop_rgba(0, 0, 0, 0, 0)
            fade.add_color_stop_rgba(edge, 0, 0, 0, 1)
        else:
            fade.add_color_stop_rgba(0, 0, 0, 0, 1)
        # Incoming words slide in from the right edge; fade them rather than clip.
        fade.add_color_stop_rgba(1 - min(0.1, 14 / max(w, 1)), 0, 0, 0, 1)
        fade.add_color_stop_rgba(1, 0, 0, 0, 0)
        cr.mask(fade)
        cr.restore()


SHADOW = 14


class Style:
    width = 360
    height = 44
    radius = 22
    background = (0.08, 0.08, 0.1, 0.9)

    def __init__(self):
        self.ticker = Ticker("Sans Medium 10.5")

    def card(self, cr, alpha):
        # A soft shadow separates the card from light and busy content.
        for i in range(SHADOW, 0, -1):
            rounded(cr, -i, -i + 3, self.width + 2 * i, self.height + 2 * i, self.radius + i)
            cr.set_source_rgba(0, 0, 0, 0.022 * (1 - i / SHADOW) * alpha)
            cr.fill()
        rounded(cr, 0.5, 0.5, self.width - 1, self.height - 1, self.radius)
        cr.set_source_rgba(*self.background[:3], self.background[3] * alpha)
        cr.fill_preserve()
        sheen = cairo.LinearGradient(0, 0, 0, self.height)
        sheen.add_color_stop_rgba(0, 1, 1, 1, 0.07 * alpha)
        sheen.add_color_stop_rgba(0.5, 1, 1, 1, 0.0)
        cr.set_source(sheen)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.1 * alpha)
        cr.set_line_width(1)
        cr.stroke()

    @staticmethod
    def accent(model, now):
        if model.state in BUSY:
            return (0.62, 0.52, 1.0)
        if model.state == "done":
            return (0.36, 0.86, 0.56)
        if model.state == "error":
            return (1.0, 0.72, 0.3)
        return (1.0, 0.36, 0.38)

    def label(self, model):
        if model.state in {"done", "error"}:
            return model.message
        if model.loading and model.state in {"connecting", "flushing"}:
            return "Loading model"
        return LABELS.get(model.state, "")

    @staticmethod
    def placeholder(model):
        return "Loading model" if model.loading else "Listening"

    def draw_status(self, cr, model, x, y, w, h, now, align="left"):
        text = self.label(model)
        layout = self.ticker.layout(cr, text)
        tw, th = layout.get_pixel_size()
        tx = x if align == "left" else x + (w - tw) / 2
        r, g, b = self.accent(model, now)
        if model.state == "connecting" or model.state in BUSY:
            # A soft highlight sweeps through the label while work is pending.
            shimmer = cairo.LinearGradient(tx - 60, 0, tx + tw + 60, 0)
            p = ((now - model.changed) * 0.8) % 1
            shimmer.add_color_stop_rgba(0, 1, 1, 1, 0.55)
            shimmer.add_color_stop_rgba(max(0, p - 0.15), 1, 1, 1, 0.55)
            shimmer.add_color_stop_rgba(p, r * 0.3 + 0.7, g * 0.3 + 0.7, b * 0.3 + 0.7, 1)
            shimmer.add_color_stop_rgba(min(1, p + 0.15), 1, 1, 1, 0.55)
            shimmer.add_color_stop_rgba(1, 1, 1, 1, 0.55)
            cr.set_source(shimmer)
        else:
            cr.set_source_rgba(0.94, 0.94, 0.96, 0.95)
        cr.move_to(tx, y + (h - th) / 2)
        PangoCairo.show_layout(cr, layout)
        if model.state == "done":
            cx, cy = tx - 12, y + h / 2
            cr.set_source_rgb(r, g, b)
            cr.set_line_width(2)
            cr.move_to(cx - 4, cy)
            cr.line_to(cx - 1, cy + 3)
            cr.line_to(cx + 4, cy - 3)
            cr.stroke()

    def bars(self, cr, model, x, cy, w, max_h, count, bar_w, now, color):
        gap = (w - count * bar_w) / max(count - 1, 1)
        values = list(model.history)[-count:]
        for i, value in enumerate(values):
            if model.state == "connecting":
                value = 0.08 + 0.06 * math.sin(now * 5 - i * 0.5)
            elif model.state in BUSY:
                value = 0.18 + 0.16 * (1 + math.sin(now * 6 - i * 0.45)) / 2
            elif model.state in {"done", "error"}:
                value = 0.06
            h = max(bar_w, value * max_h)
            bx = x + i * (bar_w + gap) - model.phase * (bar_w + gap)
            edge = min(1.0, (i - model.phase + 1) / 4, (count - 1 - i + model.phase) / 2 + 0.4)
            cr.set_source_rgba(*color, max(0.0, edge) * (0.55 + 0.45 * min(1, value * 1.6)))
            rounded(cr, bx, cy - h / 2, bar_w, h, bar_w / 2)
            cr.fill()

    def alpha(self, model, now):
        if model.state == "done":
            return max(0.0, 1 - max(0.0, now - model.changed - 0.9) / 0.35)
        if model.state == "error":
            return max(0.0, 1 - max(0.0, now - model.changed - 2.2) / 0.35)
        return min(1.0, (now - model.changed) / 0.16) if model.state == "connecting" else 1.0


class Pill(Style):
    """Dark capsule: pulsing dot, scrolling mirrored bars, live words."""

    width, height, radius = 380, 44, 22

    def draw(self, cr, model, dt, now):
        alpha = self.alpha(model, now)
        cr.push_group()
        self.card(cr, 1)
        color = self.accent(model, now)
        cy = self.height / 2
        pulse = 0.5 + 0.5 * math.sin(now * 3.2)
        if model.state == "recording":
            cr.set_source_rgba(*color, 0.18 + 0.25 * model.level)
            cr.arc(22, cy, 7 + 5 * model.level, 0, 2 * math.pi)
            cr.fill()
        cr.set_source_rgba(*color, 0.95 if model.state != "connecting" else 0.5 + 0.4 * pulse)
        cr.arc(22, cy, 4.5, 0, 2 * math.pi)
        cr.fill()
        self.bars(cr, model, 40, cy, 118, 26, 20, 3, now, color)
        x, w = 172, self.width - 172 - 18
        if model.state == "recording":
            self.ticker.draw(
                cr,
                model,
                x,
                0,
                w,
                self.height,
                dt,
                (0.95, 0.95, 0.97, 0.95),
                now,
                self.placeholder(model),
            )
        else:
            self.draw_status(cr, model, x + 14, 0, w - 14, self.height, now)
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)


class Wave(Style):
    """Glass card: centered live words above a smooth gradient waveform."""

    width, height, radius = 420, 68, 18
    background = (0.07, 0.08, 0.11, 0.88)

    def __init__(self):
        super().__init__()
        self.ticker = Ticker("Sans Medium 10.5", align="center")

    def draw(self, cr, model, dt, now):
        alpha = self.alpha(model, now)
        cr.push_group()
        self.card(cr, 1)
        base = self.accent(model, now)
        top = 6, 34
        if model.state == "recording":
            self.ticker.draw(
                cr,
                model,
                22,
                top[0],
                self.width - 44,
                top[1] - top[0],
                dt,
                (0.96, 0.96, 0.98, 0.95),
                now,
                self.placeholder(model),
            )
        else:
            self.draw_status(cr, model, 22, top[0], self.width - 44, top[1] - top[0], now, "center")
        x0, x1, cy, amp = 20, self.width - 20, 50, 12
        values = list(model.history)[-64:]
        n = len(values)
        points = []
        for i in range(n):
            t = (i - model.phase) / (n - 1)
            v = values[i]
            if model.state == "connecting":
                v = 0.05
            elif model.state in BUSY:
                v = 0.25 + 0.2 * math.sin(now * 4 - t * 9)
            elif model.state in {"done", "error"}:
                v = 0.04
            envelope = math.sin(math.pi * max(0.0, min(1.0, t))) ** 0.6
            points.append((x0 + t * (x1 - x0), max(0.7, v * amp * envelope)))
        grad = cairo.LinearGradient(x0, 0, x1, 0)
        grad.add_color_stop_rgba(0, 0.35, 0.8, 1.0, 0.0)
        grad.add_color_stop_rgba(0.35, 0.35, 0.8, 1.0, 0.85)
        grad.add_color_stop_rgba(0.75, *base, 0.95)
        grad.add_color_stop_rgba(1, *base, 0.0)
        cr.move_to(points[0][0], cy)
        for px, h in points:
            cr.line_to(px, cy - h)
        for px, h in reversed(points):
            cr.line_to(px, cy + h)
        cr.close_path()
        cr.set_source(grad)
        cr.fill()
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)


class Orb(Style):
    """Compact capsule with a breathing orb and a ring of level spokes."""

    width, height, radius = 300, 48, 24

    def draw(self, cr, model, dt, now):
        alpha = self.alpha(model, now)
        cr.push_group()
        self.card(cr, 1)
        color = self.accent(model, now)
        cx, cy = 24, self.height / 2
        level = model.level
        if model.state in BUSY:
            level = 0.35 + 0.15 * math.sin(now * 5)
        values = list(model.history)[-24:]
        for i, value in enumerate(values):
            angle = i / len(values) * 2 * math.pi + now * (1.6 if model.state in BUSY else 0.4)
            if model.state in BUSY:
                value = 0.3 + 0.3 * math.sin(now * 6 + i)
            length = 2 + value * 7 if model.state == "recording" or model.state in BUSY else 1.5
            r0 = 11
            cr.set_source_rgba(*color, 0.35 + 0.5 * min(1, value * 1.5))
            cr.set_line_width(1.6)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(cx + math.cos(angle) * r0, cy + math.sin(angle) * r0)
            cr.line_to(cx + math.cos(angle) * (r0 + length), cy + math.sin(angle) * (r0 + length))
            cr.stroke()
        glow = cairo.RadialGradient(cx - 2, cy - 2, 1, cx, cy, 9)
        glow.add_color_stop_rgba(0, 1, 1, 1, 0.95)
        glow.add_color_stop_rgba(0.35, *color, 0.95)
        glow.add_color_stop_rgba(1, *[c * 0.55 for c in color], 0.9)
        cr.set_source(glow)
        cr.arc(cx, cy, 6.5 + 2.5 * level, 0, 2 * math.pi)
        cr.fill()
        x, w = 52, self.width - 52 - 18
        if model.state == "recording":
            self.ticker.draw(
                cr,
                model,
                x,
                0,
                w,
                self.height,
                dt,
                (0.95, 0.95, 0.97, 0.95),
                now,
                self.placeholder(model),
            )
        else:
            self.draw_status(cr, model, x + 14, 0, w - 14, self.height, now)
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)


class Caption(Style):
    """Subtitle card: live words on top, a fine level strip underneath."""

    width, height, radius = 400, 58, 14
    background = (0.06, 0.06, 0.08, 0.9)

    def __init__(self):
        super().__init__()
        self.ticker = Ticker("Sans 11", align="center")

    def draw(self, cr, model, dt, now):
        alpha = self.alpha(model, now)
        cr.push_group()
        self.card(cr, 1)
        color = self.accent(model, now)
        dot = 0.5 + 0.5 * math.sin(now * 3)
        cr.set_source_rgba(*color, 0.95 if model.state == "recording" else 0.4 + 0.5 * dot)
        cr.arc(20, 22, 3.5, 0, 2 * math.pi)
        cr.fill()
        if model.state == "recording":
            self.ticker.draw(
                cr,
                model,
                34,
                6,
                self.width - 68,
                32,
                dt,
                (0.97, 0.97, 0.98, 0.96),
                now,
                self.placeholder(model),
            )
        else:
            self.draw_status(cr, model, 34, 6, self.width - 68, 32, now, "center")
        self.bars(cr, model, 34, 45, self.width - 68, 10, 56, 2, now, color)
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)


STYLE_CLASSES = {"pill": Pill, "wave": Wave, "orb": Orb, "caption": Caption}


class Overlay:
    def __init__(self, app, style, position, margin, output=None):
        self.model = Model()
        self.style = STYLE_CLASSES[style]()
        self.last = time.monotonic()
        self.window = Gtk.Window(application=app)
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.set_default_size(self.style.width + 2 * SHADOW, self.style.height + 2 * SHADOW)
        css = Gtk.CssProvider()
        css.load_from_string("window { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(
            self.window.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        Layer.init_for_window(self.window)
        Layer.set_namespace(self.window, "voxmasq")
        Layer.set_layer(self.window, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(self.window, Layer.KeyboardMode.NONE)
        edge = Layer.Edge.TOP if position == "top" else Layer.Edge.BOTTOM
        Layer.set_anchor(self.window, edge, True)
        Layer.set_margin(self.window, edge, max(0, margin - SHADOW))
        if output is not None:
            monitors = self.window.get_display().get_monitors()
            for i in range(monitors.get_n_items()):
                if monitors.get_item(i).get_connector() == output:
                    Layer.set_monitor(self.window, monitors.get_item(i))
        area = Gtk.DrawingArea()
        area.set_content_width(self.style.width + 2 * SHADOW)
        area.set_content_height(self.style.height + 2 * SHADOW)
        area.set_draw_func(self.draw)
        self.area = area
        self.window.set_child(area)
        self.window.connect("realize", self.click_through)
        area.add_tick_callback(self.tick)

    def click_through(self, window):
        surface = window.get_surface()
        if surface is not None:
            surface.set_input_region(cairo.Region())

    def tick(self, widget, clock):
        now = time.monotonic()
        dt = min(0.1, now - self.last)
        self.last = now
        self.model.tick(dt)
        if self.model.state in {"done", "error"} and self.style.alpha(self.model, now) <= 0:
            self.model.set_state("hidden")
        visible = self.model.state != "hidden"
        if visible != self.window.get_visible():
            self.window.set_visible(visible)
        if visible:
            widget.queue_draw()
        return GLib.SOURCE_CONTINUE

    def draw(self, area, cr, width, height):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        now = time.monotonic()
        cr.translate(SHADOW, SHADOW)
        self.style.draw(cr, self.model, min(0.1, now - getattr(self, "drawn", now)), now)
        self.drawn = now

    def handle(self, message):
        self.model.handle(message, time.monotonic())
        if self.model.state != "hidden":
            self.window.set_visible(True)


class Script:
    """Synthetic speech for previews: syllable-like envelope and timed words."""

    TEXT = (
        "Can you look at the recording pipeline and check why the output drops the last "
        "word when I stop the dictation? I think the flush timeout is too short."
    )

    def __init__(self, fixed=None):
        self.fixed = fixed
        self.rng = random.Random(4)
        self.syllable = 0.0
        self.target = 0.0
        self.current = None
        self.ticks = 0

    def messages(self, t):
        """Messages due at time t, stepping the level source at LEVEL_RATE."""
        out = []
        phase = t % 11.0 if self.fixed is None else min(t, 6.5)
        state = self.fixed or (
            "recording" if phase < 7.5 else "correcting" if phase < 9.2 else "done"
        )
        if state != self.current:
            self.current = state
            message = {"done": "Pasted", "error": "Correction skipped"}.get(state, "")
            out.append({"type": "state", "state": state, "message": message})
        while self.ticks < t * LEVEL_RATE:
            self.ticks += 1
            self.syllable -= 1 / LEVEL_RATE
            if self.syllable <= 0:
                self.syllable = self.rng.uniform(0.12, 0.28)
                self.target = 0 if self.rng.random() < 0.12 else self.rng.uniform(0.35, 0.95)
            value = (
                self.target * (0.75 + 0.25 * math.sin(self.ticks * 1.5))
                if state == "recording"
                else 0
            )
            out.append({"type": "levels", "values": [value]})
        words = self.TEXT.split()
        shown = int(max(0.0, phase - 0.4) * 2.6) if state == "recording" else len(words)
        out.append({"type": "text", "text": " ".join(words[: min(shown, len(words))])})
        return out


def demo(overlay, fixed):
    script = Script(fixed)
    started = time.monotonic()

    def step():
        for message in script.messages(time.monotonic() - started):
            overlay.handle(message)
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(1000 // LEVEL_RATE, step)


def backdrop(cr, width, height, kind):
    """Plain stand-ins for application content behind the indicator."""
    rng = random.Random(9)
    if kind == "light":
        cr.set_source_rgb(0.96, 0.96, 0.95)
        cr.paint()
        for i in range(height // 22):
            w = rng.uniform(0.35, 0.92) * (width - 80)
            cr.set_source_rgba(0.2, 0.22, 0.26, 0.55 if i % 7 else 0.85)
            rounded(cr, 40, 20 + i * 22, w, 7, 3.5)
            cr.fill()
        return
    cr.set_source_rgb(0.11, 0.12, 0.15)
    cr.paint()
    colors = [
        (0.55, 0.75, 1.0),
        (0.8, 0.6, 1.0),
        (0.6, 0.9, 0.6),
        (0.95, 0.75, 0.45),
        (0.75, 0.78, 0.82),
    ]
    for i in range(height // 20):
        x = 40 + rng.choice((0, 0, 24, 48))
        for _ in range(rng.randint(1, 4)):
            w = rng.uniform(20, 110)
            if x + w > width - 30:
                break
            cr.set_source_rgba(*rng.choice(colors), 0.75)
            rounded(cr, x, 18 + i * 20, w, 7, 3.5)
            cr.fill()
            x += w + 9


def render(
    style_name, path, *, fixed=None, seconds=4.5, fps=30, kind="dark", frames=False, scale=2
):
    """Draw the indicator offscreen over a stand-in backdrop, as PNG frames or one PNG."""
    style = STYLE_CLASSES[style_name]()
    model = Model()
    script = Script(fixed)
    pad_x, pad_y = 60, 34
    width, height = style.width + 2 * pad_x, style.height + 2 * pad_y
    count = int(seconds * fps)
    for frame in range(count + 1):
        t = frame / fps
        for message in script.messages(t):
            model.handle(message, t)
        model.tick(1 / fps)
        if not frames and frame < count:
            continue
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * scale, height * scale)
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        backdrop(cr, width, height, kind)
        cr.translate(pad_x, pad_y)
        style.draw(cr, model, 1 / fps, t)
        surface.write_to_png(path % frame if frames else path)


def read_stdin(overlay, app):
    buffer = b""

    def ready(source, condition):
        nonlocal buffer
        data = os.read(sys.stdin.fileno(), 65536)
        if not data:
            app.quit()
            return GLib.SOURCE_REMOVE
        buffer += data
        *lines, buffer = buffer.split(b"\n")
        for line in lines:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                overlay.handle(message)
        return GLib.SOURCE_CONTINUE

    GLib.io_add_watch(GLib.IOChannel.unix_new(sys.stdin.fileno()), GLib.IO_IN | GLib.IO_HUP, ready)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="voxmasq-overlay")
    parser.add_argument("--style", choices=STYLES, default="pill")
    parser.add_argument("--position", choices=("top", "bottom"), default="bottom")
    parser.add_argument("--margin", type=int, default=48)
    parser.add_argument("--output")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument(
        "--demo-state", choices=("connecting", "recording", "correcting", "done", "error")
    )
    parser.add_argument("--render", metavar="PNG", help="Draw a preview offscreen instead")
    parser.add_argument(
        "--frames", action="store_true", help="With --render, write a %%04d frame series"
    )
    parser.add_argument("--seconds", type=float, default=4.5)
    parser.add_argument("--backdrop", choices=("dark", "light"), default="dark")
    args = parser.parse_args(argv)
    if args.render:
        render(
            args.style,
            args.render,
            fixed=args.demo_state,
            seconds=args.seconds,
            kind=args.backdrop,
            frames=args.frames,
        )
        return 0
    if not Layer.is_supported():
        print("voxmasq-overlay: the compositor does not support wlr-layer-shell", file=sys.stderr)
        return 1
    app = Gtk.Application(application_id=None)

    def activate(app):
        overlay = Overlay(app, args.style, args.position, args.margin, args.output)
        app.hold()
        if args.demo:
            demo(overlay, args.demo_state)
        else:
            read_stdin(overlay, app)

    app.connect("activate", activate)
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
