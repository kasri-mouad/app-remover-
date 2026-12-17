#!/usr/bin/python3
"""App Remover: list installed apps, see their details, delete them completely."""
import os, subprocess, sys, threading

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk, GdkPixbuf, Pango
import core

HELPER = os.path.join(os.path.dirname(os.path.realpath(__file__)), "helper")
CSS = b"""
.title { font-size: 20px; font-weight: bold; }
.dim { opacity: 0.65; }
.warn { padding: 10px; border-radius: 6px; background: alpha(#e5a50a, 0.18); }
list row { padding: 6px 10px; }
"""


def icon_image(name, px):
    theme = Gtk.IconTheme.get_default()
    pix = None
    try:
        if name.startswith("/"):
            pix = GdkPixbuf.Pixbuf.new_from_file_at_size(name, px, px)
        elif name:
            pix = theme.load_icon(name.rsplit(".png", 1)[0], px, Gtk.IconLookupFlags.FORCE_SIZE)
    except GLib.Error:
        pass
    if pix is None:
        try:
            pix = theme.load_icon("application-x-executable", px, Gtk.IconLookupFlags.FORCE_SIZE)
        except GLib.Error:
            return Gtk.Image.new_from_icon_name("image-missing", Gtk.IconSize.DIALOG)
    return Gtk.Image.new_from_pixbuf(pix)


def label(text, style=None, wrap=True, select=False):
    w = Gtk.Label(label=text, xalign=0, selectable=select)
    if wrap:
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(48)
    if style:
        w.get_style_context().add_class(style)
    return w


def as_root(*args):
    code, out, err = core.run(["pkexec", HELPER, *args], timeout=1800)
    if code in (126, 127):
        raise RuntimeError("Password not accepted or cancelled. Nothing was deleted.")
    if code != 0:
        raise RuntimeError((err or out).strip()[-1500:])


def remove_app(a, files):
    """Uninstall first; personal files are only touched if that worked."""
    t = a["type"]
    if t == "Deb (APT)":
        as_root("remove-deb", a["package"])
    elif t == "Snap":
        as_root("remove-snap", a["package"])
    elif t == "Flatpak":
        ref = core.flatpak_ref(a["package"], a["user"]) or a["package"]
        if a["user"]:
            code, out, err = core.run(["flatpak", "uninstall", "--user", "-y", "--noninteractive", ref], 1800)
            if code != 0:
                raise RuntimeError(err or out)
        else:
            as_root("remove-flatpak", ref)
    own = core.app_files(a)
    if any(not core.inside(f, core.HOME) for f in own):
        as_root("remove-manual", a["desktop"])
    for f in [f for f in own if core.inside(f, core.HOME)] + files:
        core.delete_path(f)


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="App Remover")
        self.set_default_size(980, 640)
        self.set_icon_name("app-remover")
        self.apps = []

        bar = Gtk.HeaderBar(title="App Remover", show_close_button=True)
        self.set_titlebar(bar)
        self.refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.refresh_btn.set_tooltip_text("Reload the list")
        self.refresh_btn.connect("clicked", lambda *_: self.load())
        bar.pack_start(self.refresh_btn)
        self.spinner = Gtk.Spinner()
        bar.pack_end(self.spinner)

        paned = Gtk.Paned()
        paned.set_position(400)
        self.add(paned)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, border_width=8)
        self.search = Gtk.SearchEntry(placeholder_text="Search apps")
        self.search.connect("search-changed", lambda *_: self.filter())
        self.kind = Gtk.ComboBoxText()
        for k in ("All types", "Deb (APT)", "Flatpak", "Snap", "AppImage", "Manual install", "Shortcut / web app"):
            self.kind.append_text(k)
        self.kind.set_active(0)
        self.kind.connect("changed", lambda *_: self.filter())
        self.sort = Gtk.ComboBoxText()
        self.sort.append_text("Sort by name")
        self.sort.append_text("Biggest first")
        self.sort.set_active(0)
        self.sort.connect("changed", lambda *_: self.listbox.invalidate_sort())
        options = Gtk.Box(spacing=6, homogeneous=True)
        options.add(self.kind)
        options.add(self.sort)
        self.listbox = Gtk.ListBox()
        self.listbox.set_filter_func(self.matches)
        self.listbox.set_sort_func(self.order)
        self.listbox.connect("row-selected", lambda _, row: self.show_app(row.app if row else None))
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroll.add(self.listbox)
        self.count = label("", "dim")
        for w in (self.search, options, scroll, self.count):
            left.add(w)
        paned.pack1(left, False, False)
        right = Gtk.ScrolledWindow()
        self.detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, border_width=24)
        right.add(self.detail)
        paned.pack2(right, True, False)
        self.load()

    def busy(self, work, done):
        """Run slow work in the background; done(result, error) runs on the GUI thread."""
        self.spinner.start()
        self.set_sensitive(False)

        def finish(result, error):
            self.spinner.stop()
            self.set_sensitive(True)
            done(result, error)

        def target():
            try:
                GLib.idle_add(finish, work(), None)
            except Exception as e:
                GLib.idle_add(finish, None, e)
        threading.Thread(target=target, daemon=True).start()

    def load(self):
        self.count.set_text("Looking for apps…")

        def done(apps, error):
            if error:
                return self.message("Could not list apps", str(error))
            self.apps = apps
            for row in self.listbox.get_children():
                row.destroy()
            for a in apps:
                row = Gtk.ListBoxRow()
                row.app = a
                box = Gtk.Box(spacing=10)
                box.add(icon_image(a["icon"], 32))
                text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                name = Gtk.Label(label=a["name"], xalign=0, ellipsize=Pango.EllipsizeMode.END)
                sub = a["type"] + ("  •  system" if a["locked"] else "")
                text.add(name)
                text.add(label(sub, "dim", wrap=False))
                box.pack_start(text, True, True, 0)
                box.pack_end(label(core.human(a["size"]), "dim", wrap=False), False, False, 0)
                row.add(box)
                row.show_all()
                self.listbox.add(row)
            self.filter()
            self.show_app(None)
        self.busy(core.scan, done)

    def matches(self, row):
        a, q = row.app, self.search.get_text().lower()
        kind = self.kind.get_active_text()
        return (q in (a["name"] + " " + a["package"] + " " + a["comment"]).lower()
                and kind in ("All types", a["type"]))

    def order(self, one, two):
        if self.sort.get_active() == 1:
            x, y = two.app["size"] or 0, one.app["size"] or 0
        else:
            x, y = one.app["name"].lower(), two.app["name"].lower()
        return (x > y) - (x < y)

    def filter(self):
        self.listbox.invalidate_filter()
        shown = sum(self.matches(r) for r in self.listbox.get_children())
        self.count.set_text(f"{shown} of {len(self.apps)} apps")

    def show_app(self, a):
        for w in self.detail.get_children():
            w.destroy()
        if a is None:
            self.detail.add(label("Select an app to see its details.", "dim"))
            self.detail.show_all()
            return
        head = Gtk.Box(spacing=16)
        head.add(icon_image(a["icon"], 64))
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        titles.add(label(a["name"], "title"))
        titles.add(label(a["comment"], "dim"))
        head.add(titles)
        self.detail.add(head)

        grid = Gtk.Grid(column_spacing=18, row_spacing=10)
        rows = [("App name", a["name"]), ("Folder path", a["folder"]), ("Size", core.human(a["size"])),
                ("Package type", a["type"]), ("Package name", a["package"]), ("Version", a["version"]),
                ("Program", a["exe"]), ("Menu file", a["desktop"])]
        for i, (k, v) in enumerate((k, v) for k, v in rows if v):
            key = label(k, "dim", wrap=False)
            key.set_valign(Gtk.Align.START)
            grid.attach(key, 0, i, 1, 1)
            grid.attach(label(v, select=True), 1, i, 1, 1)
        self.detail.add(grid)
        for text in (a["note"], a["locked"] and "Delete is turned off. " + a["locked"]):
            if text:
                self.detail.add(label(text, "warn"))

        buttons = Gtk.Box(spacing=10)
        open_btn = Gtk.Button(label="Open folder")
        open_btn.set_sensitive(os.path.isdir(a["folder"]))
        open_btn.connect("clicked", lambda *_: subprocess.Popen(["xdg-open", a["folder"]]))
        delete = Gtk.Button(label="Delete")
        delete.get_style_context().add_class("destructive-action")
        delete.set_sensitive(not a["locked"])
        delete.connect("clicked", lambda *_: self.prepare(a))
        buttons.add(open_btn)
        buttons.pack_end(delete, False, False, 0)
        self.detail.add(buttons)
        self.detail.show_all()

    def prepare(self, a):
        def work():
            plan = core.apt_plan(a["package"]) if a["type"] == "Deb (APT)" else ([], [], [])
            data = [(p, tick, core.du(p)) for p, tick in core.user_files(a, self.apps)]
            return plan, data

        def done(result, error):
            if error:
                return self.message("Could not check this app", str(error))
            (remove, install, blocked), data = result
            if blocked:
                return self.message("Not deleted: it would break your system",
                                    "Deleting this would also remove:\n" + ", ".join(blocked))
            self.confirm(a, remove, install, data)
        self.busy(work, done)

    def confirm(self, a, remove, install, data):
        d = Gtk.Dialog(title="Confirm delete", transient_for=self, modal=True)
        d.set_default_size(560, 460)
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = d.add_button("Delete permanently", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("destructive-action")
        d.set_default_response(Gtk.ResponseType.CANCEL)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, border_width=16)
        box.add(label(f"Delete {a['name']}?", "title"))
        box.add(label("This cannot be undone. Nothing goes to the Trash."))

        also = [o["name"] for o in self.apps if o["desktop"] != a["desktop"] and (
            (a["package"] and o["package"] == a["package"] and o["type"] == a["type"]) or
            (a["type"] == "Manual install" and not a["note"] and o["folder"] == a["folder"]))]
        if also:
            box.add(label("These apps are part of it and will go too: " + ", ".join(also), "warn"))
        if remove:
            box.add(label("Packages that will be removed:\n" + ", ".join(remove),
                          "warn" if len(remove) > 1 else None))
        if install:
            box.add(label("Packages APT will install as replacements:\n" + ", ".join(install), "warn"))
        own = core.app_files(a)
        if own:
            box.add(label("App files:\n" + "\n".join(own), select=True))

        checks = []
        if a["type"] == "Manual install" and a["note"] and a["folder"] != core.HOME:
            data = data + [(a["folder"], False, core.du(a["folder"]))]
        if data:
            box.add(label("Your settings, saved data and cache (untick to keep):"))
            for path, tick, size in data:
                c = Gtk.CheckButton()
                c.add(label(f"{path}  ({core.human(size)})"))
                c.set_active(tick)
                box.add(c)
                checks.append((c, path))
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(box)
        d.get_content_area().add(scroll)
        d.show_all()
        answer = d.run()
        files = [p for c, p in checks if c.get_active()]
        d.destroy()
        if answer != Gtk.ResponseType.OK:
            return

        def done(_, error):
            if error:
                self.message("Delete did not finish", str(error))
            else:
                self.message(f"{a['name']} was deleted", "")
            self.load()
        self.busy(lambda: remove_app(a, files), done)

    def message(self, title, body):
        d = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.OK, text=title)
        d.format_secondary_text(body)
        d.run()
        d.destroy()


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.appremover")

    def do_activate(self):
        if self.get_active_window():
            return self.get_active_window().present()
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Window(self).show_all()


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Run App Remover as your normal user; it asks for your password when needed.")
    App().run(sys.argv)
