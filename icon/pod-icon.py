#!/usr/bin/python3
"""pod's top-bar icon. Usage: pod-icon.py PATH_TO_POD

Shows what the service reports in its status file, and changes settings by
running `pod set`. Speaks the StatusNotifierItem and dbusmenu D-Bus protocols
directly, so it needs only PyGObject (python3-gi).
"""
import glob
import os
import re
import subprocess
import sys

from gi.repository import Gio, GLib

POD = sys.argv[1] if len(sys.argv) > 1 else "pod"
RUNDIR = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/pause-on-dictate-{os.getuid()}"
STATUS = os.path.join(RUNDIR, "pause-on-dictate.status")
# One per browser profile whose extension lets us choose pause or stop.
BROWSERS = os.path.join(glob.escape(RUNDIR), "pause-on-dictate-browsers", "*.mode.sock")
WATCHER = "org.kde.StatusNotifierWatcher"
ITEM_PATH, MENU_PATH = "/StatusNotifierItem", "/MenuBar"

XML = """<node>
<interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconThemePath" type="s" access="read"/>
  <property name="IconAccessibleDesc" type="s" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewIcon"/><signal name="NewTitle"/>
  <signal name="NewStatus"><arg type="s"/></signal>
</interface>
<interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/>
    <arg type="as" direction="in"/><arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
  <method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
    <arg type="a(ia{sv})" direction="out"/></method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/>
    <arg type="v" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/>
    <arg type="v" direction="in"/><arg type="u" direction="in"/></method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/>
    <arg type="ai" direction="out"/></method>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
</interface>
</node>"""

WHY = {"dictation": "dictating", "meet": "in a meeting"}
LABEL, SEP1, ON, ALL, MIC, START, NO_APPS, FIRST_APP = 1, 2, 3, 4, 5, 6, 7, 100
SEP2, MEET, MEET_PAUSE, MEET_STOP = 8, 9, 10, 11


def read_status():
    """The service's status as a dict, or {} when it is not running."""
    try:
        with open(STATUS) as f:
            return dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    except OSError:
        return {}


class Icon:
    def __init__(self, bus):
        self.bus = bus
        self.status = read_status()
        self.apps = []        # names of apps with sound right now
        self.ids = {}         # app name -> menu item id, stable while we run
        self.old_mic = "all"  # a hand-written MUTE_MIC list to go back to
        self.revision = 1
        self.shown = None
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        for path, iface in zip((ITEM_PATH, MENU_PATH), node.interfaces):
            bus.register_object(path, iface, self.on_call, self.on_get, None)
        # The panel may start later than us, or restart: register each time.
        Gio.bus_watch_name_on_connection(
            bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
            lambda *_: bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER,
                                "RegisterStatusNotifierItem",
                                GLib.Variant("(s)", (bus.get_unique_name(),)),
                                None, Gio.DBusCallFlags.NONE, -1, None, None),
            None)
        self.monitor = Gio.File.new_for_path(STATUS).monitor_file(
            Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.monitor.connect("changed", lambda *_: self.reload())
        self.load_apps()

    # -- state ------------------------------------------------------------
    def names(self):
        """MUTE_APPS as a list of lower-case names; [] for none and all."""
        value = self.status.get("MUTE_APPS", "none").lower()
        return [] if value in ("all", "none") else re.split(r"[ ,]+", value.strip(" ,"))

    def reload(self):
        self.status = read_status()
        self.changed()

    def load_apps(self):
        proc = Gio.Subprocess.new([POD, "list-apps"], Gio.SubprocessFlags.STDOUT_PIPE
                                  | Gio.SubprocessFlags.STDERR_SILENCE)

        def done(proc, result):
            _, out, _ = proc.communicate_utf8_finish(result)
            self.apps = (out or "").split()
            self.changed()
        proc.communicate_utf8_async(None, None, done)

    def changed(self):
        """Tell the panel, if anything it shows is different."""
        now = (self.icon(), self.items())
        if now == self.shown:
            return
        self.shown = now
        self.revision += 1
        self.emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                  GLib.Variant("(ui)", (self.revision, 0)))
        self.emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewIcon", None)

    def emit(self, path, iface, name, args):
        self.bus.emit_signal(None, path, iface, name, args)

    def icon(self):
        state = self.status.get("state")
        return f"pod-{state if state in ('ready', 'paused') else 'off'}-symbolic"

    def headline(self):
        state = self.status.get("state")
        if state == "paused":
            why = [WHY.get(w, w) for w in self.status.get("why", "").split()]
            return "Pod · Paused: " + ", ".join(why)
        return "Pod · " + {"ready": "Ready", "off": "Off"}.get(state, "Not running")

    # -- menu -------------------------------------------------------------
    def items(self):
        """The menu, as (id, properties) pairs."""
        def check(ident, label, ticked, enabled, kind="checkmark"):
            return ident, {"label": label, "enabled": enabled,
                           "toggle-type": kind, "toggle-state": int(ticked)}
        menu = [(LABEL, {"label": self.headline(), "enabled": False}),
                (SEP1, {"type": "separator"})]
        if not self.status:
            return menu + [(START, {"label": "Start"})]
        on = self.status.get("ENABLED") != "no"
        mute_all = self.status.get("MUTE_APPS", "").lower() == "all"
        names = self.names()
        menu += [check(ON, "On", on, True),
                 check(ALL, "Mute all apps", mute_all, on)]
        # Open apps, then chosen ones that are closed.
        apps = self.apps + [n for n in names if not any(n in a.lower() for a in self.apps)]
        for app in apps:
            ident = self.ids.setdefault(app, FIRST_APP + len(self.ids))
            ticked = mute_all or any(n in app.lower() for n in names)
            # "_" marks a shortcut letter in menu labels; double it.
            menu.append(check(ident, "\u2003" + app.replace("_", "__"), ticked, on and not mute_all))
        if not apps:
            menu.append((NO_APPS, {"label": "\u2003No apps playing", "enabled": False}))
        menu.append(check(MIC, "Mute mic while dictating",
                          self.status.get("MUTE_MIC", "none").lower() not in ("", "none"), on))
        if glob.glob(BROWSERS):
            stop = self.status.get("MEET_MODE") == "stop"
            menu += [(SEP2, {"type": "separator"}),
                     (MEET, {"label": "When I unmute in Meet", "enabled": False}),
                     check(MEET_PAUSE, "Pause music", not stop, on, "radio"),
                     check(MEET_STOP, "Stop music", stop, on, "radio")]
        return menu

    def click(self, ident):
        names = self.names()
        if ident == START:
            subprocess.Popen(["systemctl", "--user", "start", "pause-on-dictate"])
        elif ident == ON:
            self.set("ENABLED", "yes" if self.status.get("ENABLED") == "no" else "no")
        elif ident == ALL:
            # Turning "all" off keeps the apps in view ticked, to untick by hand.
            was_all = self.status.get("MUTE_APPS", "").lower() == "all"
            self.set("MUTE_APPS", " ".join(a.lower() for a in self.apps) or "none"
                     if was_all else "all")
        elif ident in (MEET_PAUSE, MEET_STOP):
            self.set("MEET_MODE", "stop" if ident == MEET_STOP else "pause")
        elif ident == MIC:
            mic = self.status.get("MUTE_MIC", "none")
            if mic.lower() in ("", "none"):
                self.set("MUTE_MIC", self.old_mic)
            else:
                self.old_mic = mic
                self.set("MUTE_MIC", "none")
        else:
            app = next((a for a, i in self.ids.items() if i == ident), None)
            if app is None:
                return
            left = [n for n in names if n not in app.lower()]
            if left == names:
                left.append(app.lower())
            self.set("MUTE_APPS", " ".join(left) or "none")

    def set(self, name, value):
        try:
            done = subprocess.run([POD, "set", name, value], timeout=5,
                                  stdout=subprocess.DEVNULL).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            done = False
        if done:
            self.status[name] = value    # the status file follows shortly
        else:
            print(f"could not set {name}={value}", file=sys.stderr, flush=True)
        self.shown = None                # panels tick items themselves: redraw
        self.changed()

    # -- D-Bus ------------------------------------------------------------
    @staticmethod
    def pack(props):
        kinds = {bool: "b", int: "i", str: "s"}
        return {k: GLib.Variant(kinds[type(v)], v) for k, v in props.items()}

    def on_get(self, _bus, _sender, _path, iface, name):
        if iface == "com.canonical.dbusmenu":
            return {"Version": GLib.Variant("u", 3),
                    "TextDirection": GLib.Variant("s", "ltr"),
                    "Status": GLib.Variant("s", "normal"),
                    "IconThemePath": GLib.Variant("as", [])}[name]
        return {"Category": GLib.Variant("s", "ApplicationStatus"),
                "Id": GLib.Variant("s", "pause-on-dictate"),
                "Title": GLib.Variant("s", "pod"),
                "Status": GLib.Variant("s", "Active"),
                "IconName": GLib.Variant("s", self.icon()),
                "IconThemePath": GLib.Variant("s", ""),
                "IconAccessibleDesc": GLib.Variant("s", self.headline()),
                "Menu": GLib.Variant("o", MENU_PATH),
                "ItemIsMenu": GLib.Variant("b", True)}[name]

    def on_call(self, _bus, _sender, _path, _iface, method, params, call):
        args, reply = params.unpack(), None
        if method == "GetLayout":
            children = []
            if args[0] == 0 and args[1] != 0:
                children = [GLib.Variant("(ia{sv}av)", (i, self.pack(p), []))
                            for i, p in self.items()]
            props = {"children-display": "submenu"} if args[0] == 0 else \
                dict(self.items()).get(args[0], {})
            reply = GLib.Variant("(u(ia{sv}av))",
                                 (self.revision, (args[0], self.pack(props), children)))
        elif method == "GetGroupProperties":
            reply = GLib.Variant("(a(ia{sv}))", (
                [(i, self.pack(p)) for i, p in self.items() if not args[0] or i in args[0]],))
        elif method == "GetProperty":
            value = self.pack(dict(self.items()).get(args[0], {})).get(args[1])
            if value is None:
                call.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", "no such property")
                return
            reply = GLib.Variant("(v)", (value,))
        elif method == "AboutToShow":
            self.load_apps()
            reply = GLib.Variant("(b)", (False,))
        elif method == "AboutToShowGroup":
            self.load_apps()
            reply = GLib.Variant("(aiai)", ([], []))
        elif method == "EventGroup":
            reply = GLib.Variant("(ai)", ([],))
        call.return_value(reply)
        events = [args] if method == "Event" else args[0] if method == "EventGroup" else []
        for event in events:
            if event[1] == "clicked":
                self.click(event[0])


if __name__ == "__main__":
    icon = Icon(Gio.bus_get_sync(Gio.BusType.SESSION))
    GLib.MainLoop().run()
