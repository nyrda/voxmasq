"""Teaching a word: the guided training of `voxmasq vocabulary teach`, in a dialog.

The dialog holds the daemon's private training session while it is open. The
user says the word three times and once in a sentence, taps the words that were
misheard in each take, and keeps the replacements that come of it. Nothing is
saved before the last step, and closing the dialog ends the session, which
cancels a recording and frees the daemon.
"""

import asyncio

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import client
from .. import vocabulary as vocab
from . import aio, strings, widgets

REPETITIONS = 3


class TeachDialog(Adw.Dialog):
    def __init__(self, window, store):
        super().__init__(title=strings.TEACH_TITLE, content_width=480, content_height=460)
        self.window, self.store = window, store
        self.session = None
        self.reader = None
        self.opening = None
        self.closed = False
        # A take cancelled by Skip, whose result is still to come and is not shown.
        self.cancelled = False
        self.target = ""
        self.step = 0
        self.text = ""
        self.marked = set()
        self.recording = False
        # Rules found so far: normalized source -> (source, sentence).
        self.found = {}

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.primary = widgets.button(strings.TEACH_START, self._primary, style="suggested-action")
        header.pack_end(self.primary)
        view.add_top_bar(header)
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT)
        self.pages.add_named(self._word_page(), "word")
        self.pages.add_named(self._take_page(), "take")
        self.pages.add_named(self._review_page(), "review")
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(self.pages)
        view.set_content(scrolled)
        self.set_child(view)
        self.connect("closed", lambda *_: aio.spawn(self._end()))
        self._check_word()

    # Pages

    def _box(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        return box

    def _word_page(self):
        box = self._box()
        intro = Gtk.Label(label=strings.TEACH_INTRO, wrap=True, xalign=0)
        intro.add_css_class("dim-label")
        box.append(intro)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        self.word = Adw.EntryRow(title=strings.TEACH_WORD)
        self.word.connect("changed", lambda *_: self._check_word())
        self.word.connect("entry-activated", lambda *_: self._primary())
        rows.append(self.word)
        box.append(rows)
        self.word_status = Gtk.Box(spacing=8, visible=False)
        self.word_spinner = Adw.Spinner()
        self.word_status.append(self.word_spinner)
        self.word_message = Gtk.Label(wrap=True, xalign=0, hexpand=True)
        self.word_status.append(self.word_message)
        box.append(self.word_status)
        return box

    def _take_page(self):
        box = self._box()
        self.counter = Gtk.Label(xalign=0)
        self.counter.add_css_class("dim-label")
        self.counter.add_css_class("caption")
        box.append(self.counter)
        self.say = Gtk.Label(wrap=True, xalign=0)
        self.say.add_css_class("title-3")
        box.append(self.say)
        self.record = widgets.button(strings.TEACH_RECORD, self._record, style="pill")
        self.record.set_halign(Gtk.Align.CENTER)
        box.append(self.record)
        self.state = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.state.add_css_class("dim-label")
        box.append(self.state)
        self.mark = widgets.caption(strings.TEACH_MARK)
        box.append(self.mark)
        self.words = Adw.WrapBox(child_spacing=6, line_spacing=6)
        box.append(self.words)
        self.preview = Gtk.Label(wrap=True, xalign=0, selectable=True)
        self.preview.add_css_class("final-text")
        box.append(self.preview)
        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        self.again = widgets.button(strings.TEACH_AGAIN, self._record)
        self.skip = widgets.button(strings.TEACH_SKIP, self._next)
        actions.append(self.again)
        actions.append(self.skip)
        box.append(actions)
        return box

    def _review_page(self):
        box = self._box()
        title = Gtk.Label(label=strings.TEACH_REVIEW, xalign=0, wrap=True)
        title.add_css_class("title-3")
        box.append(title)
        self.review = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.review.add_css_class("boxed-list")
        box.append(self.review)
        self.review_note = widgets.caption(strings.TEACH_NONE)
        box.append(self.review_note)
        return box

    # The word

    def _check_word(self):
        word = self.word.get_text().strip()
        valid = bool(word)
        if valid:
            try:
                vocab.validate({word: word})
            except ValueError:
                valid = False
        self.primary.set_sensitive(valid)

    def _primary(self):
        page = self.pages.get_visible_child_name()
        if page == "word":
            self._start()
        elif page == "take":
            self._use()
        else:
            self._save()

    def _start(self):
        self.target = self.word.get_text().strip()
        if not self.target or self.session is not None:
            return
        self.primary.set_sensitive(False)
        self.word_status.set_visible(True)
        self.word_spinner.set_visible(True)
        self.word_message.remove_css_class("error")
        self.word_message.set_label(strings.TEACH_CONNECTING)

        async def run():
            try:
                session = await client.training(self.store.config_path)
            except (client.Error, OSError) as error:
                self.word_spinner.set_visible(False)
                self.word_message.add_css_class("error")
                self.word_message.set_label(strings.TEACH_FAILED.format(error=aio.message(error)))
                self._check_word()
                return
            finally:
                self.opening = None
            if self.closed:
                # Closed while it opened: the daemon is freed at once.
                await session.close()
                return
            self.session = session
            self.reader = aio.spawn(self._read(), on_error=self._failed)
            self.word.set_sensitive(False)
            self.step = 0
            self._show_take()
            self.pages.set_visible_child_name("take")

        self.opening = aio.spawn(run(), on_error=self._failed)

    # Takes

    def _instruction(self):
        if self.step < REPETITIONS:
            return strings.TEACH_SAY.format(word=self.target)
        return strings.TEACH_SENTENCE.format(word=self.target)

    def _show_take(self):
        self.text = ""
        self.marked = set()
        self.recording = False
        self.counter.set_label(strings.TEACH_STEP.format(step=self.step + 1, steps=REPETITIONS + 1))
        self.say.set_label(self._instruction())
        self.record.set_label(strings.TEACH_RECORD)
        # The daemon takes no new recording before the skipped one ended.
        self.record.set_sensitive(not self.cancelled)
        self.record.set_visible(True)
        self.state.set_visible(False)
        self.mark.set_visible(False)
        widgets.clear(self.words)
        self.preview.set_visible(False)
        self.again.set_visible(False)
        self.skip.set_visible(True)
        self.primary.set_label(strings.TEACH_USE)
        self.primary.set_sensitive(False)

    def _record(self):
        if self.session is None:
            return
        if self.recording:
            self.record.set_sensitive(False)
            self.state.set_label(strings.TEACH_FINISHING)
            aio.spawn(self.session.stop(), on_error=self._failed)
            return
        self._show_take()
        self.recording = True
        self.record.set_sensitive(False)
        self.state.set_label(strings.TRY_STARTING)
        self.state.set_visible(True)
        aio.spawn(self.session.start(), on_error=self._failed)

    async def _read(self):
        while True:
            event = await self.session.next()
            if event.get("event") == "state" and self.recording:
                if event.get("state") == "recording":
                    self.record.set_label(strings.TEACH_STOP)
                    self.record.set_sensitive(True)
                    self.state.set_label(strings.TEACH_LISTENING)
            elif event.get("event") == "result" and self.cancelled:
                self.cancelled = False
                self.record.set_sensitive(True)
            elif event.get("event") == "result":
                self.recording = False
                if event.get("status") == "failed":
                    self._show_result("", event.get("message") or "")
                else:
                    self._show_result(event.get("text") or "", None)

    def _show_result(self, text, error):
        self.text = text
        self.record.set_visible(False)
        self.again.set_visible(True)
        widgets.clear(self.words)
        words = text.split()
        if error or not words:
            self.state.set_label(
                strings.TEACH_FAILED.format(error=error) if error else strings.TEACH_NOTHING
            )
            self.state.set_visible(True)
            return
        self.state.set_visible(False)
        self.mark.set_visible(True)
        for index, word in enumerate(words, 1):
            toggle = Gtk.ToggleButton(label=word)
            toggle.add_css_class("take-word")
            toggle.index = index
            toggle.connect("toggled", self._toggled)
            self.words.append(toggle)
        # A repetition is the word alone, so all of it is marked, as `a` marks it in the
        # terminal; in a sentence the user taps the misheard words.
        self._select(set(range(1, len(words) + 1)) if self.step < REPETITIONS else set())

    def _toggled(self, toggle):
        if getattr(self, "selecting", False):
            return
        self._select(vocab.marked_after(self.marked, toggle.index))

    def _select(self, marked):
        self.marked = marked
        self.selecting = True
        try:
            child = self.words.get_first_child()
            while child is not None:
                child.set_active(child.index in marked)
                child = child.get_next_sibling()
        finally:
            self.selecting = False
        self._preview()

    def _selection(self):
        """The marked source in the take, or None with the reason shown."""
        if not self.marked:
            return None
        try:
            start, end = vocab.span(self.text, f"{min(self.marked)}-{max(self.marked)}")
            source = self.text[start:end]
            vocab.validate({source: self.target})
        except ValueError:
            return None
        return source, start, end

    def _preview(self):
        selection = self._selection()
        self.primary.set_sensitive(False)
        self.preview.set_visible(selection is not None)
        if selection is None:
            return
        source, start, end = selection
        mapped = vocab.mapped_to(
            self.store.vocabulary.replacements if self.store.vocabulary else {}, source
        )
        if mapped is not None and mapped != self.target:
            self.preview.set_label(strings.TEACH_MAPPED.format(source=source, target=mapped))
            return
        if source == self.target:
            self.preview.set_label(strings.TEACH_SAME)
            return
        self.preview.set_label(
            strings.REPLACEMENT.format(source=source, target=self.target)
            + "\n"
            + self.text[:start]
            + self.target
            + self.text[end:]
        )
        self.primary.set_sensitive(True)

    def _use(self):
        selection = self._selection()
        if selection is None:
            return
        source = selection[0]
        self.found[vocab.normalized(source)] = (source, self.text)
        self._next()

    def _next(self):
        if self.recording and self.session is not None:
            self.recording = False
            self.cancelled = True
            aio.spawn(self.session.cancel(), on_error=self._failed)
        self.step += 1
        if self.step <= REPETITIONS:
            self._show_take()
            return
        self._show_review()

    # Review

    def _show_review(self):
        widgets.clear(self.review)
        self.checks = []
        for source, sentence in self.found.values():
            row = Adw.ActionRow(
                title=widgets.escape(strings.REPLACEMENT.format(source=source, target=self.target)),
                subtitle=widgets.escape(strings.TEACH_BROAD if vocab.broad(source) else sentence),
            )
            check = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER)
            check.source = source
            check.connect("toggled", lambda *_: self._check_review())
            row.add_prefix(check)
            row.set_activatable_widget(check)
            self.review.append(row)
            self.checks.append(check)
        self.review.set_visible(bool(self.checks))
        self.review_note.set_visible(not self.checks)
        self.primary.set_label(strings.SAVE if self.checks else strings.TEACH_DONE)
        self._check_review()
        self.pages.set_visible_child_name("review")
        # The daemon is free again while the user decides.
        aio.spawn(self._end())

    def _check_review(self):
        self.primary.set_sensitive(not self.checks or any(c.get_active() for c in self.checks))

    def _save(self):
        additions = {c.source: self.target for c in self.checks if c.get_active()}
        if not additions:
            self.close()
            return
        self.primary.set_sensitive(False)

        async def run():
            await self.store.write(vocab.update, self.store.vocabulary_path, additions)
            self.window.toast(
                strings.TEACH_SAVED_ONE
                if len(additions) == 1
                else strings.TEACH_SAVED.format(count=len(additions))
            )
            self.close()

        def failed(error):
            self.primary.set_sensitive(True)
            self.window.toast(aio.message(error))

        aio.spawn(run(), on_error=failed)

    # The session

    def _failed(self, error):
        if isinstance(error, asyncio.CancelledError):
            return
        self.recording = False
        if self.pages.get_visible_child_name() == "take":
            self._show_result("", aio.message(error))
            self.again.set_visible(False)
        else:
            self.window.toast(strings.TEACH_FAILED.format(error=aio.message(error)))

    async def _end(self):
        self.closed = True
        if self.opening is not None:
            self.opening.cancel()
        reader, self.reader = self.reader, None
        session, self.session = self.session, None
        if reader is not None:
            reader.cancel()
        if session is not None:
            await session.close()
