"""Instructions: the tables of instructions.toml, the shipped ones and the user's,
each opened in the editor, and a test that sends typed text through the
correction pass, as `voxmasq correct` does.
"""

import functools

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..config import DEFAULT_INSTRUCTIONS, load_files, restore_instructions
from . import aio, strings, widgets
from .correction import correct
from .editor import InstructionEditor
from .output import label


@functools.cache
def shipped():
    """The names of the instructions Voxmasq ships, read once."""
    return tuple(load_files(DEFAULT_INSTRUCTIONS))


def summary(entry):
    """How an instruction is said and what it does, in a line."""
    said = ", ".join(f"“{phrase}”" for phrase in entry.get("say", []))
    if said and entry.get("at") == "end":
        said = strings.INSTRUCTION_AT_END.format(phrases=said)
    if entry.get("always"):
        said = strings.INSTRUCTION_ALWAYS + (f", {said}" if said else "")
    does = []
    if entry.get("discard"):
        does.append(strings.INSTRUCTION_DOES["discard"])
    if "prompt" in entry:
        does.append(strings.INSTRUCTION_DOES["prompt"])
    if entry.get("paste_shortcut") and entry.get("insert", "paste") == "paste":
        does.append(strings.INSTRUCTION_PASTES_WITH.format(keys=label(entry["paste_shortcut"])))
    elif entry.get("insert"):
        does.append(strings.INSTRUCTION_DOES[entry["insert"]])
    if entry.get("before") or entry.get("after"):
        does.append(strings.INSTRUCTION_DOES["keys"])
    if entry.get("terms"):
        does.append(strings.INSTRUCTION_TERMS.format(terms=", ".join(entry["terms"])))
    return " · ".join([said or strings.INSTRUCTION_NOT_SPOKEN, *filter(None, [", ".join(does)])])


def matched(result):
    """The instructions a correction applied, with their slot values, in a line."""
    found = []
    for item in result.get("instructions") or []:
        slots = " · ".join(f"{slot} = {value}" for slot, value in (item.get("slots") or {}).items())
        found.append(
            strings.TEST_CHOSEN_SLOT.format(name=item["name"], slots=slots)
            if slots
            else item["name"]
        )
    if not found:
        return strings.TEST_NONE
    return strings.TEST_MATCHED.format(instructions=", ".join(found))


class InstructionsPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.shown = None
        self.testing = None

        self.list = Adw.PreferencesGroup(
            title=strings.INSTRUCTIONS, description=strings.INSTRUCTIONS_DETAIL
        )
        buttons = Gtk.Box(spacing=6)
        self.restore = widgets.button(strings.INSTRUCTION_RESTORE, self._restore, style="flat")
        buttons.append(self.restore)
        new = Gtk.Button(valign=Gtk.Align.CENTER)
        new.set_child(
            Adw.ButtonContent(icon_name="list-add-symbolic", label=strings.INSTRUCTION_NEW)
        )
        new.add_css_class("flat")
        new.connect("clicked", lambda *_: self._open(None))
        self.new = new
        buttons.append(new)
        self.list.set_header_suffix(buttons)
        self.add(self.list)
        self.rows = []

        test = Adw.PreferencesGroup(title=strings.TEST_TITLE, description=strings.TEST_HINT)
        self.add(test)
        self.test = Adw.EntryRow(title=strings.TEST_FIELD, show_apply_button=True)
        self.test.connect("apply", lambda *_: self._test())
        self.test.connect("entry-activated", lambda *_: self._test())
        test.add(self.test)
        self.test_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12, visible=False
        )
        status = Gtk.Box(spacing=8)
        self.spinner = Adw.Spinner(visible=False)
        status.append(self.spinner)
        self.matched = widgets.caption()
        self.matched.set_hexpand(True)
        status.append(self.matched)
        self.test_box.append(status)
        self.result = Gtk.Label(xalign=0, wrap=True, selectable=True, visible=False)
        self.result.add_css_class("final-text")
        self.test_box.append(self.result)
        self.detail = widgets.caption()
        self.detail.set_visible(False)
        self.test_box.append(self.detail)
        test.add(self.test_box)
        self.matched.set_visible(False)
        store.listen(self.update)

    def _open(self, name):
        if self.store.config is None:
            return
        InstructionEditor(self.window, self.store, name).present(self.window)

    def _restore(self):
        async def run():
            names = await self.store.write(restore_instructions, self.store.instructions_path)
            if names:
                self.window.toast(strings.INSTRUCTION_RESTORED.format(names=", ".join(names)))

        aio.spawn(run(), on_error=lambda e: self.window.toast(aio.message(e)))

    def _test(self):
        text = self.test.get_text().strip()
        if not text or self.testing is not None or self.store.config is None:
            return
        self.test_box.set_visible(True)
        self.spinner.set_visible(True)
        self.matched.set_label(strings.TEST_RUNNING)
        self.matched.set_visible(True)
        self.result.set_visible(False)
        self.detail.set_visible(False)

        async def run():
            try:
                result = await correct(self.store, text)
            except (ValueError, RuntimeError, OSError) as error:
                self.matched.set_label(strings.TEST_FAILED.format(error=aio.message(error)))
                return
            finally:
                self.testing = None
                self.spinner.set_visible(False)
            self.matched.set_label(matched(result))
            self.result.set_label(result.get("text") or strings.TRY_NOTHING)
            self.result.set_visible(True)
            lines = []
            mode = (result.get("delivery") or {}).get("mode")
            if mode:
                lines.append(
                    strings.TRY_WOULD.format(delivery=strings.TRY_DELIVERY.get(mode, mode))
                )
            if result.get("error"):
                lines.append(strings.TRY_CORRECTION_FAILED.format(error=result["error"]))
            self.detail.set_label("\n".join(lines))
            self.detail.set_visible(bool(lines))

        self.testing = aio.spawn(run(), on_error=lambda e: self.window.toast(aio.message(e)))

    def update(self, store):
        config = store.config
        editable = config is not None and store.config_error is None
        self.new.set_sensitive(editable)
        self.test.set_sensitive(config is not None)
        instructions = config.instructions if config is not None else {}
        missing = [name for name in shipped() if name not in instructions]
        self.restore.set_visible(editable and bool(missing))
        shown = (editable, [(name, summary(entry)) for name, entry in instructions.items()])
        if shown == self.shown:
            return
        self.shown = shown
        for row in self.rows:
            self.list.remove(row)
        self.rows = []
        if not editable:
            row = Adw.ActionRow(title=strings.INSTRUCTION_UNREADABLE)
            row.add_suffix(
                widgets.button(
                    strings.OPEN_FILE, lambda: widgets.launch_file(self, store.instructions_path)
                )
            )
            self.rows.append(row)
        for name, text in shown[1]:
            row = Adw.ActionRow(title=widgets.escape(name), subtitle=widgets.escape(text))
            row.set_activatable(editable)
            row.connect("activated", lambda *_, n=name: self._open(n))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            self.rows.append(row)
        for row in self.rows:
            self.list.add(row)
