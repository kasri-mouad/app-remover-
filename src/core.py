"""Finding apps and working out what deleting one means. No GUI code here.
The root helper imports this too, so every safety rule lives in one place."""
import glob, os, re, shlex, shutil, subprocess

HOME = os.path.expanduser("~")
SELF = "app-remover"

SYSTEM_DIRS = ["/usr/share/applications", "/usr/local/share/applications",
               "/var/lib/flatpak/exports/share/applications",
               "/var/lib/snapd/desktop/applications"]


def app_dirs():
    return [HOME + "/.local/share/applications",
            HOME + "/.local/share/flatpak/exports/share/applications"] + SYSTEM_DIRS


# Packages that must never be removed: without them the system or desktop breaks.
PROTECTED = re.compile(r"^(?:" + "|".join([
    "apt", "dpkg", "bash", "dash", "coreutils", "sudo", "login", "passwd", "mount", "util-linux",
    "systemd.*", "init", "udev", "dbus.*", "libc6", "python3(\\.\\d+)?(-minimal)?", "python3-gi",
    "gir1\\.2-gtk-3\\.0", "libgtk-3-0(t64)?", "pkexec", "polkitd", "policykit-1.*",
    "linux-(image|generic|modules|firmware).*", "grub.*", "shim-signed", "initramfs-tools.*",
    "xorg", "xserver-.*", "lightdm.*", "slick-greeter", "network-manager", "gvfs(-daemons|-backends)?",
    "xfce4", "xfce4-session", "xfce4-panel", "xfce4-settings", "xfwm4", "xfdesktop4", "thunar",
    "xfconf", "cinnamon", "cinnamon-(session|settings-daemon|common|control-center)", "muffin",
    "nemo", "mate-(session-manager|panel|settings-daemon|control-center)", "marco", "caja",
    "gnome-shell", "gnome-session.*", "gnome-settings-daemon", "mintsystem", "mintupdate",
    "mint-common", "ubuntu-minimal", "mint-info.*", SELF]) + r")$")


def run(cmd, timeout=300):
    env = dict(os.environ, LC_ALL="C")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def inside(path, parent):
    return path.startswith(parent.rstrip("/") + "/")


def du(path):
    try:
        if not os.path.isdir(path) or os.path.islink(path):
            return os.lstat(path).st_size
    except OSError:
        return 0
    total = 0
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        for f in files + dirs:
            try:
                total += os.lstat(os.path.join(root, f)).st_blocks * 512
            except OSError:
                pass
    return total


def human(n):
    if n is None:
        return "Unknown"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000


def read_desktop(path):
    data, on = {}, False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    on = line == "[Desktop Entry]"
                elif on and "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    data[k.strip()] = v.strip()
    except OSError:
        return {}
    return data


def command_of(exec_line):
    """Return (program, arguments) from an Exec= line, skipping env / sh -c wrappers."""
    try:
        args = shlex.split(exec_line or "")
    except ValueError:
        args = (exec_line or "").split()
    args = [a for a in args if not a.startswith("%")]
    while args:
        base = os.path.basename(args[0])
        if base == "env" or "=" in base:
            args = args[1:]
        elif base in ("sh", "bash") and len(args) > 2 and args[1] == "-c":
            try:
                args = shlex.split(args[2])
            except ValueError:
                break
            while args and args[0] in ("exec", "cd"):
                args = args[2:] if args[0] == "cd" else args[1:]
            while args and args[0] in ("&&", ";"):
                args = args[1:]
        else:
            break
    return (args[0], args[1:]) if args else ("", [])


def resolve(program):
    if not program:
        return ""
    p = program if "/" in program else shutil.which(program) or ""
    return os.path.realpath(p) if p and os.path.exists(p) else ""


def install_roots():
    return ["/opt", HOME + "/.local/opt", HOME + "/Applications", HOME + "/applications",
            HOME + "/apps", HOME + "/.local/share"]


SHARED_NAMES = {"applications", "icons", "fonts", "themes", "flatpak", "Trash", "autostart",
                "keyrings", "mime", "sounds", "backgrounds", "bin", "lib", "share"}


def install_folder(exe):
    """The app's own folder, only if it is a sub-folder of a known install location."""
    for root in install_roots():
        if inside(exe, root):
            parts = exe[len(root) + 1:].split("/")
            if len(parts) > 1 and parts[0] not in SHARED_NAMES:
                return os.path.join(root, parts[0])
    return ""


def dpkg_owners(paths):
    owners = {}
    paths = [p for p in paths if p]
    for i in range(0, len(paths), 200):
        _, out, _ = run(["dpkg", "-S", "--"] + paths[i:i + 200])
        for line in out.splitlines():
            if line.startswith("diversion ") or ": " not in line:
                continue
            pkgs, path = line.split(": ", 1)
            owners[path] = pkgs.split(",")[0].strip()
    return owners


def dpkg_info():
    info = {}
    fmt = "${binary:Package}\t${Installed-Size}\t${Essential}\t${Priority}\t${Version}\n"
    _, out, _ = run(["dpkg-query", "-W", "-f", fmt])
    for line in out.splitlines():
        f = line.split("\t")
        if len(f) == 5:
            info[f[0]] = (int(f[1] or 0) * 1024, f[2] == "yes" or f[3] == "required", f[4])
    return info


def protected(pkg, info):
    return bool(PROTECTED.match(pkg.split(":")[0])) or info.get(pkg, (0, False, ""))[1]


def flatpak_ref(app_id, user):
    code, out, _ = run(["flatpak", "info", "--user" if user else "--system", "--show-ref", app_id])
    return out.strip() if code == 0 else ""


def scan(only=None):
    """List the apps shown in the menu. With `only` (a .desktop path), look at just that one."""
    desktop = set(filter(None, os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")))
    entries, overrides = {}, {}
    paths = [only] if only else [p for d in app_dirs()
                                 for p in sorted(glob.glob(d + "/**/*.desktop", recursive=True))]
    for path in paths:
        key = os.path.basename(path)
        if key in entries:
            # A personal copy of a system launcher: treat it as the same app.
            if inside(entries[key][0], HOME) and not inside(path, HOME):
                overrides[key] = entries[key][0]
                entries[key] = (path, {**read_desktop(path), **entries[key][1]})
            continue
        d = read_desktop(path)
        if d:
            entries[key] = (path, d)

    visible = []
    for key, (path, d) in entries.items():
        if d.get("Type", "Application") != "Application" or not d.get("Name"):
            continue
        if d.get("NoDisplay") == "true" or d.get("Hidden") == "true":
            continue
        only_in = set(filter(None, d.get("OnlyShowIn", "").split(";")))
        not_in = set(filter(None, d.get("NotShowIn", "").split(";")))
        if not only and desktop and ((only_in and not only_in & desktop) or not_in & desktop):
            continue
        visible.append((key, path, d))

    info = dpkg_info()
    owners = dpkg_owners([p for _, p, _ in visible])
    exes = {p: resolve(command_of(d.get("Exec"))[0]) for _, p, d in visible}
    exe_owners = dpkg_owners([e for p, e in exes.items() if p not in owners])

    apps = []
    for key, path, d in visible:
        program, args = command_of(d.get("Exec"))
        exe = exes[path]
        a = {"name": d["Name"], "comment": d.get("Comment", ""), "icon": d.get("Icon", ""),
             "desktop": path, "id": key[:-8], "exe": exe or program, "package": "",
             "folder": "", "size": None, "locked": "", "version": "", "note": "",
             "override": overrides.get(key, "")}
        if "/flatpak/exports/" in path:
            a["type"], a["package"] = "Flatpak", d.get("X-Flatpak", a["id"])
            a["user"] = inside(path, HOME)
            base = HOME + "/.local/share/flatpak" if a["user"] else "/var/lib/flatpak"
            a["folder"] = f"{base}/app/{a['package']}"
            a["size"] = du(a["folder"])
        elif path.startswith("/var/lib/snapd/"):
            a["type"] = "Snap"
            a["package"] = d.get("X-SnapInstanceName") or a["id"].split("_")[0]
            a["folder"] = "/snap/" + a["package"]
            a["size"] = sum(du(f) for f in glob.glob(f"/var/lib/snapd/snaps/{a['package']}_*.snap"))
            if re.match(r"^(snapd|core\d*|bare)$", a["package"]):
                a["locked"] = "It is part of the snap system."
        elif path in owners:
            pkg = owners[path]
            a["type"], a["package"] = "Deb (APT)", pkg
            a["size"], _, a["version"] = info.get(pkg, (None, False, ""))
            name = pkg.split(":")[0]
            for c in (f"/opt/{name}", f"/usr/lib/{name}", f"/usr/share/{name}"):
                if os.path.isdir(c):
                    a["folder"] = c
                    break
            else:
                a["folder"] = install_folder(exe) or os.path.dirname(exe or path)
            if protected(pkg, info):
                a["locked"] = ("This is App Remover itself. Remove it with: sudo apt purge app-remover"
                               if pkg == SELF else f"It belongs to “{pkg}”, which your system needs to work.")
        else:
            appimage = next((x for x in [exe, program] + args
                             if x.lower().endswith(".appimage") and os.path.isfile(x)), "")
            target = exe
            if os.path.basename(target).startswith(("python", "java", "node", "bash", "dash")):
                target = next((os.path.realpath(x) for x in args
                               if x.startswith("/") and os.path.isfile(x)), "")
            if appimage:
                a["type"], a["exe"] = "AppImage", appimage
                a["folder"], a["size"] = os.path.dirname(appimage), du(appimage)
            elif target and (install_folder(target)) and target not in exe_owners:
                a["type"], a["folder"] = "Manual install", install_folder(target)
                a["exe"], a["size"] = target, du(a["folder"])
            elif exe and exe not in exe_owners and inside(exe, HOME):
                a["type"], a["folder"] = "Manual install", os.path.dirname(exe)
                a["size"] = du(exe)
                a["note"] = "This folder is not a standard install location, so check it before ticking it."
            else:
                a["type"] = "Shortcut / web app"
                a["folder"], a["size"] = os.path.dirname(path), du(path)
                a["note"] = "Only the menu entry belongs to this app. The program it starts is kept."
        apps.append(a)
    return sorted(apps, key=lambda a: a["name"].lower())


# ---------------------------------------------------------------- what to delete

GENERIC = SHARED_NAMES | {"", "app", "apps", "python", "python3", "java", "node", "sh", "bash", "env",
    "wine", "flatpak", "snap", "run", "start", "launch", "launcher", "desktop", "client", "gtk-2.0",
    "gtk-3.0", "gtk-4.0", "dconf", "pulse", "systemd", "xfce4", "cinnamon", "mate", "menus", "ssh",
    "gnupg", "config", "cache", "local", "settings", "org", "com", "google", "mozilla", "user"}


def names_of(a):
    raw = [a["id"], a["package"].split(":")[0], os.path.basename(a["exe"]), a["name"]]
    if a["id"].count(".") >= 2:
        raw.append(a["id"].split(".")[-1])
    if a["type"] == "Shortcut / web app":
        return set()
    out = set()
    for n in raw:
        n = n.lower()
        for v in (n, n.replace(" ", "-"), n.replace(" ", ""), re.sub(r"(-stable|-bin|-esr|\.appimage)$", "", n)):
            if v not in GENERIC and len(v) > 2:
                out.add(v)
    return out


def user_files(a, others=()):
    """Personal settings/cache folders for this app: list of (path, tick_by_default)."""
    names = names_of(a)
    shared = set()
    for o in others:
        if o["desktop"] != a["desktop"] and (not a["package"] or o["package"] != a["package"]):
            shared |= names_of(o)
    found = {}
    for base in (".config", ".cache", ".local/share", ".local/state", ""):
        d = os.path.join(HOME, base)
        try:
            listing = os.listdir(d)
        except OSError:
            continue
        for item in listing:
            if not base and not item.startswith("."):
                continue
            key = (item if base else item[1:]).lower()
            if key in names:
                found[os.path.join(d, item)] = key not in shared
    extra = []
    if "firefox" in names:
        extra.append(HOME + "/.mozilla/firefox")
    if a["type"] == "Flatpak":
        extra.append(f"{HOME}/.var/app/{a['package']}")
    if a["type"] == "Snap":
        extra.append(f"{HOME}/snap/{a['package']}")
    extra.append(f"{HOME}/.config/autostart/{a['id']}.desktop")
    for p in extra:
        if os.path.exists(p):
            found[p] = True
    return sorted(found.items())


def app_files(a):
    """Files to delete for apps no package manager knows about."""
    out = []
    if a["type"] == "AppImage":
        out.append(a["exe"])
    elif a["type"] == "Manual install" and not a["note"]:
        out.append(a["folder"])
        for link in glob.glob("/usr/local/bin/*") + glob.glob(HOME + "/.local/bin/*"):
            if os.path.islink(link) and inside(os.path.realpath(link), a["folder"]):
                out.append(link)
    if a["type"] in ("AppImage", "Manual install", "Shortcut / web app"):
        out.append(a["desktop"])
    if a["override"]:
        out.append(a["override"])
    return out


def safe_to_delete(path, as_root):
    path = os.path.abspath(path)
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    if as_root:
        return any(inside(real, r) for r in ("/opt", "/usr/local/bin", "/usr/local/share",
                   "/usr/share/applications")) and real != "/usr/local/share/applications"
    keep = {HOME + "/" + x for x in (".config", ".cache", ".local", ".local/share", ".local/state",
            ".local/share/applications", ".var", ".var/app", ".mozilla", "snap", "Desktop",
            "Documents", "Downloads", "Pictures", "Music", "Videos", "Applications", "apps")}
    return inside(real, HOME) and real not in keep


def delete_path(path, as_root=False):
    if not os.path.lexists(path):
        return
    if not safe_to_delete(path, as_root):
        raise RuntimeError("Refused to delete protected location: " + path)
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def apt_simulate(*args):
    code, out, err = run(["apt-get", "-s", *args])
    if code != 0:
        raise RuntimeError(err.strip() or out.strip())
    return (set(re.findall(r"^(?:Remv|Purg) (\S+)", out, re.M)),
            re.findall(r"^Inst (\S+)", out, re.M))


def apt_plan(pkg, info=None):
    """Ask APT what purging would really do, without doing it.
    Includes dependencies that only this app needed, but not older leftovers."""
    info = info or dpkg_info()
    remove, install = apt_simulate("purge", "--", pkg)
    with_deps, _ = apt_simulate("purge", "--auto-remove", "--", pkg)
    already_unused, _ = apt_simulate("autoremove")
    orphans = {p for p in with_deps - remove - already_unused if not protected(p, info)}
    blocked = sorted(p for p in remove if protected(p, info))
    return sorted(remove | orphans), install, blocked
