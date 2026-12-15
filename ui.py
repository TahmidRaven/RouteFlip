"""Native, standard-library dashboard for RouteFlip.

Startup refresh is read-only; only explicit button actions change settings.
In demo mode all actions operate entirely on simulated state.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox
from typing import Any, Callable


_PALETTES = {
    "dark": {
        "bg": "#101412", "sidebar": "#141a17", "panel": "#1b231e",
        "raised": "#232e27", "border": "#344339", "text": "#f0f5f1",
        "muted": "#a7b9ac", "accent": "#8bdd9c", "accent_bg": "#223d2a",
        "button_text": "#102416", "warning": "#f1c67b", "error": "#ffb4ab",
    },
    "light": {
        "bg": "#f1f5f1", "sidebar": "#e6eee6", "panel": "#ffffff",
        "raised": "#eaf1eb", "border": "#c5d4c8", "text": "#192b20",
        "muted": "#4d6555", "accent": "#246d39", "accent_bg": "#deefdf",
        "button_text": "#ffffff", "warning": "#855400", "error": "#ad302a",
    },
}

_DEMO_DOMAINS = ("openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com")


class RouteFlipApp:
    """Tk view/controller; injected adapters own all system interaction."""

    def __init__(self, root: tk.Tk, backend: Any, relay: Any, *, demo: bool = False):
        self.root = root
        self.backend = backend
        self.relay = relay
        self.demo = demo
        self.theme = "dark"
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.closed = False
        self.installed: bool | None = True if demo else None
        self.pending_recovery = False
        self.live: dict | None = (
            {"mode": "ethernet", "adapter": "Ethernet", "openai_tunnels": 3,
             "other_tunnels": 1} if demo else None
        )
        self.last_checked = "Sample data only" if demo else "Not checked yet"
        self.notice = (
            "Demo preview. All controls are simulated; nothing on your computer changes."
            if demo else "Ready when you are. Refresh to check setup and relay status."
        )
        self.notice_error = False
        self.buttons: list[tk.Button] = []
        self.wrap_labels: list[tuple[tk.Label, int]] = []
        self.root.title("RouteFlip — OpenAI connection control" + (" [Demo]" if demo else ""))
        self.root.geometry("1080x760")
        self.root.minsize(940, 680)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Control-r>", lambda _event: self._refresh())
        self._build()
        self.poll_id = self.root.after(80, self._drain)
        if not self.demo:
            self.root.after_idle(self._refresh)

    def _label(self, parent, text, *, size=10, color="text", bold=False, wrap=0,
               bg=None, **kwargs):
        label = tk.Label(
            parent, text=text, font=("Segoe UI", size, "bold" if bold else "normal"),
            bg=bg or parent.cget("bg"), fg=self.c[color], anchor="w",
            justify="left", borderwidth=0, **kwargs,
        )
        if wrap:
            label.configure(wraplength=wrap)
        return label

    def _button(self, parent, text, command, *, primary=False):
        button = tk.Button(
            parent, text=text, command=command, font=("Segoe UI", 10, "bold"),
            bg=self.c["accent"] if primary else self.c["raised"],
            fg=self.c["button_text"] if primary else self.c["text"],
            activebackground=self.c["accent_bg"], activeforeground=self.c["accent"],
            disabledforeground=self.c["muted"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=self.c["border"],
            highlightcolor=self.c["accent"], padx=14, pady=9, cursor="hand2",
            takefocus=True,
        )
        self.buttons.append(button)
        return button

    def _panel(self, parent, **kwargs):
        return tk.Frame(parent, bg=self.c["panel"], highlightthickness=1,
                        highlightbackground=self.c["border"], **kwargs)

    def _build(self):
        self.c = _PALETTES[self.theme]
        for child in self.root.winfo_children():
            child.destroy()
        self.buttons = []
        self.wrap_labels = []
        self.root.configure(bg=self.c["bg"])
        shell = tk.Frame(self.root, bg=self.c["bg"])
        shell.pack(fill="both", expand=True)

        sidebar = tk.Frame(shell, bg=self.c["sidebar"], width=188)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        mark = tk.Canvas(sidebar, width=44, height=44, bg=self.c["sidebar"],
                         highlightthickness=0)
        mark.pack(anchor="w", padx=22, pady=(28, 8))
        mark.create_rectangle(2, 2, 42, 42, fill=self.c["accent_bg"], outline="")
        mark.create_line(10, 16, 33, 16, 27, 10, fill=self.c["accent"], width=2)
        mark.create_line(33, 28, 10, 28, 16, 34, fill=self.c["accent"], width=2)
        self._label(sidebar, "RouteFlip", size=20, bold=True).pack(anchor="w", padx=22)
        self._label(sidebar, "ONE SERVICE. YOUR CHOICE.", size=8,
                    color="muted").pack(anchor="w", padx=22, pady=(5, 30))
        nav = tk.Frame(sidebar, bg=self.c["accent_bg"])
        nav.pack(fill="x", padx=12)
        self._label(nav, "●   Connection", color="accent", bold=True,
                    padx=12, pady=12).pack(fill="x")
        self._label(sidebar, "OPENCODE / OPENAI", size=9, color="muted",
                    bold=True).pack(anchor="w", padx=22, pady=(26, 8))
        self._label(sidebar, "A local relay for the\nOpenAI connections\nused by OpenCode.",
                    color="muted", size=10).pack(anchor="w", padx=22)
        side_bottom = tk.Frame(sidebar, bg=self.c["sidebar"])
        side_bottom.pack(side="bottom", fill="x", padx=18, pady=22)
        self._label(side_bottom, "LOCAL CONTROL", size=8, color="accent",
                    bold=True).pack(anchor="w", pady=(0, 8))
        self._label(side_bottom, "No system-wide\nVPN switch.", color="muted").pack(anchor="w")
        self._button(side_bottom, "Light theme" if self.theme == "dark" else "Dark theme",
                     self._toggle_theme).pack(fill="x", pady=(20, 0))

        main = tk.Frame(shell, bg=self.c["bg"])
        main.pack(side="left", fill="both", expand=True, padx=26, pady=24)
        main.bind("<Configure>", self._resize)
        header = tk.Frame(main, bg=self.c["bg"])
        header.pack(fill="x", pady=(0, 17))
        title = tk.Frame(header, bg=self.c["bg"])
        title.pack(side="left")
        self._label(title, "Connection overview", size=23, bold=True).pack(anchor="w")
        self._label(title, "Choose how OpenCode reaches OpenAI.", color="muted").pack(
            anchor="w", pady=(3, 0))
        self._button(header, "Refresh", self._refresh).pack(side="right", padx=(8, 0))
        if self.demo:
            self._label(header, "DEMO", size=9, color="warning", bold=True).pack(side="right")

        hero = self._panel(main)
        hero.pack(fill="x")
        inner = tk.Frame(hero, bg=self.c["panel"])
        inner.pack(fill="x", padx=22, pady=18)
        topline = tk.Frame(inner, bg=self.c["panel"])
        topline.pack(fill="x")
        self._label(topline, "OPENAI CONNECTION", size=9, color="muted",
                    bold=True).pack(side="left")
        self.state_label = self._label(topline, "", size=9, bold=True)
        self.state_label.pack(side="right")
        self.route_title = self._label(inner, "", size=21, bold=True)
        self.route_title.pack(anchor="w", pady=(9, 3))
        self.route_detail = self._label(inner, "", color="muted", wrap=600)
        self.route_detail.pack(fill="x", anchor="w")
        self.wrap_labels.append((self.route_detail, 52))

        choices = tk.Frame(inner, bg=self.c["panel"])
        choices.pack(fill="x", pady=(17, 0))
        choices.columnconfigure((0, 1), weight=1, uniform="route")
        self.ethernet_button = self._button(
            choices, "Ethernet  ·  bypass VPN", lambda: self._choose("ethernet"))
        self.ethernet_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.vpn_button = self._button(
            choices, "VPN  ·  normal routing", lambda: self._choose("vpn"))
        self.vpn_button.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self._label(inner, "Switching interrupts in-flight OpenAI responses.", size=9,
                    color="muted").pack(anchor="w", pady=(10, 0))

        stats = tk.Frame(main, bg=self.c["bg"])
        stats.pack(fill="x", pady=12)
        stats.columnconfigure((0, 1, 2), weight=1, uniform="stats")
        self.stat_values = {}
        for index, (key, title_text) in enumerate(
            (("adapter", "BYPASS ADAPTER"), ("openai_tunnels", "OPENAI TUNNELS"),
             ("other_tunnels", "OTHER RELAY TUNNELS"))
        ):
            tile = self._panel(stats)
            tile.grid(row=0, column=index, sticky="nsew",
                      padx=(0 if index == 0 else 5, 0 if index == 2 else 5))
            self._label(tile, title_text, size=8, color="muted", bold=True).pack(
                anchor="w", padx=14, pady=(12, 3))
            value = self._label(tile, "—", size=18, bold=True)
            value.pack(anchor="w", padx=14, pady=(0, 12))
            self.stat_values[key] = value

        scope = self._panel(main)
        scope.pack(fill="x")
        scope_inner = tk.Frame(scope, bg=self.c["panel"])
        scope_inner.pack(fill="x", padx=18, pady=13)
        self._label(scope_inner, "A narrow scope. Not a new VPN.", size=11,
                    bold=True).pack(anchor="w")
        domains = _DEMO_DOMAINS if self.demo else tuple(getattr(self.relay, "DOMAINS", ()))
        # Native chips wrap at the actual available width, including on resize.
        chip_row = tk.Frame(scope_inner, bg=self.c["panel"], height=29)
        chip_row.pack(fill="x", pady=(9, 8))
        chips = [self._label(chip_row, domain, color="accent", size=9,
                             bg=self.c["accent_bg"], padx=9, pady=6)
                 for domain in (domains or ("OpenAI domains supplied by the relay",))]

        def layout_chips(event):
            x = y = 0
            height = 0
            for chip in chips:
                chip.configure(wraplength=max(120, event.width - 20))
                width, chip_height = chip.winfo_reqwidth(), chip.winfo_reqheight()
                if x and x + width > event.width:
                    x, y = 0, y + height + 5
                    height = 0
                chip.place(x=x, y=y)
                x += width + 6
                height = max(height, chip_height)
            chip_row.configure(height=y + height)

        chip_row.bind("<Configure>", layout_chips)
        scope_note = self._label(
            scope_inner,
            "Your VPN is left alone by design. RouteFlip does not change VPN settings, "
            "routes, firewall rules, DNS, or certificates. This is not a live VPN health check.",
            color="muted", size=9, wrap=620)
        scope_note.pack(fill="x")
        self.wrap_labels.append((scope_note, 44))

        footer = tk.Frame(main, bg=self.c["bg"])
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        action_row = tk.Frame(footer, bg=self.c["bg"])
        action_row.pack(fill="x")
        self.setup_button = self._button(action_row, "Set up RouteFlip", self._setup,
                                         primary=True)
        self.setup_button.pack(side="left")
        self.restore_button = self._button(action_row, "Restore original settings", self._restore)
        self.restore_button.pack(side="right")
        self.notice_label = self._label(footer, "", size=9, wrap=640)
        self.notice_label.pack(fill="x", pady=(10, 4))
        self.wrap_labels.append((self.notice_label, 0))
        self.checked_label = self._label(footer, "", color="muted", size=8)
        self.checked_label.pack(anchor="w")
        self._render()

    def _resize(self, event):
        for label, inset in self.wrap_labels:
            label.configure(wraplength=max(200, event.width - inset))

    def _toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self._build()

    def _render(self):
        mode = self.live.get("mode") if self.live else None
        known = not self.pending_recovery and self.installed is True and mode in ("ethernet", "vpn")
        if self.pending_recovery:
            title = "Finish restoring original settings"
            detail = "A recovery backup remains. Finish restoring before setting up RouteFlip again."
            state, color = "○  RECOVERY PENDING", "warning"
        elif known:
            title = "OpenAI via Ethernet" if mode == "ethernet" else "OpenAI via normal routing"
            detail = (
                "Matched OpenAI traffic uses the relay's Ethernet bypass. Other traffic uses normal routing."
                if mode == "ethernet" else
                "The OpenAI bypass is off. Your system decides the route; VPN connectivity is not verified."
            )
            state, color = ("●  DEMO" if self.demo else "●  RELAY CONNECTED"), "accent"
        elif self.installed is False:
            title, detail = "Make room for a better connection", "Set up the local relay for OpenCode, then choose your OpenAI connection."
            state, color = "○  NOT SET UP", "muted"
        elif self.installed:
            title, detail = "Relay status unavailable", "Setup is present. Refresh to check again, or explicitly start the local relay."
            state, color = "○  NOT CONNECTED", "warning"
        else:
            title, detail = "Your connection, on your terms", "Refresh to inspect existing setup, or set up RouteFlip with your permission."
            state, color = "○  NOT CHECKED", "muted"
        self.state_label.configure(text=state, fg=self.c[color])
        self.route_title.configure(text=title)
        self.route_detail.configure(text=detail)
        for key, label in self.stat_values.items():
            value = str(self.live.get(key, "—")) if known else "—"
            if key == "adapter" and len(value) > 20:
                value = value[:19] + "…"
            label.configure(text=value)
        for button, choice in ((self.ethernet_button, "ethernet"), (self.vpn_button, "vpn")):
            selected = known and mode == choice
            button.configure(
                bg=self.c["accent_bg"] if selected else self.c["raised"],
                fg=self.c["accent"] if selected else self.c["text"],
                highlightbackground=self.c["accent"] if selected else self.c["border"])
        self.setup_button.configure(
            text="Start local relay" if self.installed else "Set up RouteFlip")
        self.restore_button.configure(
            text="Finish restoring" if self.pending_recovery else "Restore original settings")
        self.notice_label.configure(text=self.notice,
                                    fg=self.c["error" if self.notice_error else "muted"])
        self.checked_label.configure(text=self.last_checked + "   ·   Ctrl+R to refresh")
        for button in self.buttons:
            button.configure(state="disabled" if self.busy else "normal")
        if not self.busy:
            for button in (self.ethernet_button, self.vpn_button):
                button.configure(state="normal" if known else "disabled")
            self.restore_button.configure(
                state="disabled" if self.installed is False and not self.pending_recovery else "normal")
            if self.pending_recovery:
                self.setup_button.configure(state="disabled")
            elif known:
                self.setup_button.configure(state="disabled", text="Relay ready" if not self.demo else "Demo relay ready")

    def _submit(self, label: str, operation: Callable, success: str):
        if self.busy or self.closed:
            return
        self.busy = True
        self.notice, self.notice_error = label, False
        self._render()

        def worker():
            try:
                self.events.put((True, operation(), success))
            except Exception as error:
                self.events.put((False, error, success))

        threading.Thread(target=worker, name="RouteFlip UI action", daemon=True).start()

    @staticmethod
    def _validate_status(status):
        if not isinstance(status, dict) or status.get("mode") not in ("ethernet", "vpn"):
            raise RuntimeError("The relay did not return a live connection status.")
        return status

    def _has_pending_recovery(self):
        """Optional read-only backend query; never inspect real files in demo."""
        if self.demo:
            return False
        check = getattr(self.backend, "has_pending_recovery", None)
        return bool(check()) if callable(check) else False

    def _snapshot(self):
        installed = self.backend.installed()
        if not isinstance(installed, bool):
            raise RuntimeError("The setup check did not return a valid installed state.")
        if not installed:
            return False, None, None, self._has_pending_recovery()
        try:
            return True, self._validate_status(self.relay.control()), None, False
        except Exception as error:
            # Preserve confirmed installation state even when the relay is down.
            return True, None, str(error), False

    def _refresh(self):
        if self.demo:
            self.notice = "Demo refreshed. These are sample connections, not live network measurements."
            self._render()
            return
        self._submit("Checking setup and local relay…", self._snapshot,
                     "Status refreshed. Tunnel counts describe this relay only.")

    def _setup(self):
        if self.busy or self.pending_recovery:
            return
        if self.demo:
            self.installed = True
            self.live = {"mode": "ethernet", "adapter": "Ethernet", "openai_tunnels": 3,
                         "other_tunnels": 1}
            self.notice = "Demo setup complete. No real settings changed."
            self._render()
            return
        if self.installed:
            if not messagebox.askokcancel(
                "Start local relay?",
                "Start RouteFlip's local relay now? This does not change your VPN or system routes.",
                parent=self.root):
                return
        elif not messagebox.askokcancel(
            "Set up RouteFlip for OpenCode?",
            "RouteFlip will configure OpenCode to use a local relay and start that relay at user login. "
            "OpenCode briefly reconnects; active OpenAI responses may be interrupted.\n\n"
            "It does not change VPN settings, system routes, firewall rules, DNS, or certificates. "
            "Only the configured OpenCode/OpenAI service is in scope, not every app.\n\n"
            "Restore original settings removes this setup and reconnects the service. Continue?",
            parent=self.root):
            return

        def operation():
            # Recheck inside the serialized worker; opening the window never installs.
            if not self.backend.installed():
                if self._has_pending_recovery():
                    return self._snapshot()
                self.backend.install()
            self.relay.start()
            return self._snapshot()

        self._submit("Starting the local OpenCode relay…", operation,
                     "Setup checked. OpenCode may need a moment to reconnect.")

    def _choose(self, mode):
        if self.busy or self.pending_recovery or not self.installed or not self.live:
            return
        if self.live.get("mode") == mode:
            return
        if not self.demo and not messagebox.askokcancel(
            "Switch OpenAI connection?",
            "This interrupts active OpenAI responses so new connections use the selected mode. "
            "Other applications and your VPN configuration are not changed. Continue?",
            parent=self.root):
            return
        if self.demo:
            self.live = dict(self.live, mode=mode)
            self.notice = "Demo selection updated. No traffic or settings changed."
            self._render()
            return

        def operation():
            status = self._validate_status(self.relay.control(mode))
            if status["mode"] != mode:
                raise RuntimeError("The relay did not confirm the requested connection mode. Refresh to check.")
            return True, status, None, False

        self._submit("Switching OpenAI connection…", operation,
                     "Connection mode confirmed. Retry any interrupted OpenAI response.")

    def _restore(self):
        if self.busy:
            return
        if not messagebox.askyesno(
            "Restore original settings?",
            ("Demo only: simulate removing RouteFlip? No real settings will change." if self.demo else
             "Remove RouteFlip's OpenCode setup and user-login relay startup, restoring the original "
             "settings? OpenCode briefly reconnects and active OpenAI responses may be interrupted. "
             "Your VPN configuration is not changed."),
            parent=self.root):
            return
        if self.demo:
            self.installed, self.live = False, None
            self.pending_recovery = False
            self.notice = "Demo restored. No real settings changed."
            self._render()
            return

        def operation():
            self.backend.uninstall()
            if self.backend.installed():
                raise RuntimeError("Setup is still present. Refresh to inspect it before retrying restore.")
            if self._has_pending_recovery():
                raise RuntimeError("A recovery backup remains. Use Finish restoring to retry.")
            return False, None, None, False

        self._submit("Restoring original OpenCode settings…", operation,
                     "Original settings restored. The service reconnects using its original configuration.")

    def _drain(self):
        if self.closed:
            return
        try:
            ok, result, success = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.last_checked = "Last checked " + datetime.now().strftime("%H:%M:%S")
            if ok:
                self.installed, self.live, warning, self.pending_recovery = result
                self.notice = (
                    "Finish restoring: a recovery backup remains. Restore must finish before setup can run again."
                    if self.pending_recovery else ("Relay unavailable: " + warning) if warning else success)
                self.notice_error = bool(warning) or self.pending_recovery
            else:
                # A failed action may have partly completed. Do not display the
                # previous live mode as confirmed until another explicit refresh.
                self.installed, self.live = None, None
                self.notice = f"Could not complete action: {result}. Refresh to check current state."
                self.notice_error = True
            self._render()
        self.poll_id = self.root.after(80, self._drain)

    def _close(self):
        if self.busy:
            messagebox.showinfo(
            "An action is still running",
            "Please wait for the current action before closing. This avoids interrupting setup or restore.",
            parent=self.root)
            return
        self.closed = True
        self.root.after_cancel(self.poll_id)
        self.root.destroy()


def run_app(backend, relay, *, demo=False):
    """Open the dashboard. Demo mode makes zero backend or relay calls."""
    root = tk.Tk()
    RouteFlipApp(root, backend, relay, demo=demo)
    root.mainloop()
