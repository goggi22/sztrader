"""Rounded Material 3 widgets using only Tk and its vector drawing primitives.

Surfaces participate in normal pack/grid geometry; put their content in ``body``.
Button widths are measured in pixels, and an explicit width is a minimum width.
``draw_icon`` takes the top-left corner of a square and returns its canvas IDs.
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont, ttk

from sztrader.theme import COLORS


ICON_NAMES = frozenset({
    "dashboard", "scan", "portfolio", "settings", "wallet", "invested",
    "auction", "copy", "play", "stop", "refresh", "check",
})


def _parent_background(parent):
    try:
        color = parent.cget("background")
        if color:
            return color
    except tk.TclError:
        pass
    if isinstance(parent, ttk.Widget):
        style = parent.cget("style") or parent.winfo_class()
        color = ttk.Style(parent).lookup(style, "background")
        if color:
            return color
    return COLORS["background"]


def _blend(base, overlay, opacity):
    first = tuple(int(base[index:index + 2], 16) for index in (1, 3, 5))
    second = tuple(int(overlay[index:index + 2], 16) for index in (1, 3, 5))
    return "#" + "".join(f"{round(a + (b - a) * opacity):02x}" for a, b in zip(first, second))


def _rounded_rect(canvas, left, top, right, bottom, radius, *, fill, outline="", width=1):
    """Draw exact circular corners without requiring an image or font asset."""
    radius = max(0, min(radius, (right - left) / 2, (bottom - top) / 2))
    if radius < 1:
        return (canvas.create_rectangle(left, top, right, bottom, fill=fill, outline=outline, width=width),)
    items = []
    if fill:
        items.append(canvas.create_rectangle(left + radius, top, right - radius, bottom, fill=fill, outline=""))
        items.append(canvas.create_rectangle(left, top + radius, right, bottom - radius, fill=fill, outline=""))
    corners = ((left, top, 90), (right - 2 * radius, top, 0),
               (right - 2 * radius, bottom - 2 * radius, 270), (left, bottom - 2 * radius, 180))
    for x, y, start in corners:
        if fill:
            items.append(canvas.create_arc(x, y, x + 2 * radius, y + 2 * radius, start=start,
                                           extent=90, fill=fill, outline="", style="pieslice"))
        if outline:
            items.append(canvas.create_arc(x, y, x + 2 * radius, y + 2 * radius, start=start,
                                           extent=90, outline=outline, width=width, style="arc"))
    if outline:
        for points in ((left + radius, top, right - radius, top),
                       (right, top + radius, right, bottom - radius),
                       (right - radius, bottom, left + radius, bottom),
                       (left, bottom - radius, left, top + radius)):
            items.append(canvas.create_line(*points, fill=outline, width=width))
    return tuple(items)


def draw_icon(canvas, name, x, y, size=20, color=None):
    """Draw an outlined icon in the square at top-left ``(x, y)``.

    ``size`` is the square's side in pixels. No font glyphs or image resources
    are used. The returned item IDs can be recolored, tagged, or deleted by the
    caller. Unknown names and nonpositive sizes raise ``ValueError``.
    """
    if name not in ICON_NAMES:
        raise ValueError(f"Unknown Material icon: {name!r}")
    if not math.isfinite(size) or size <= 0:
        raise ValueError("Icon size must be a positive finite number")
    color = color or COLORS["accent"]
    scale = size / 24
    stroke = max(1, 1.7 * scale)
    items = []

    def coords(points):
        return [origin + value * scale for index, value in enumerate(points)
                for origin in ((x if index % 2 == 0 else y),)]

    def line(*points):
        items.append(canvas.create_line(*coords(points), fill=color, width=stroke,
                                        capstyle="round", joinstyle="round"))

    def rect(left, top, right, bottom, radius=1.5):
        items.extend(_rounded_rect(canvas, x + left * scale, y + top * scale,
                                   x + right * scale, y + bottom * scale, radius * scale,
                                   fill="", outline=color, width=stroke))

    def oval(left, top, right, bottom):
        items.append(canvas.create_oval(*coords((left, top, right, bottom)), outline=color, width=stroke))

    if name == "dashboard":
        for bounds in ((3, 3, 10, 10), (14, 3, 21, 10), (3, 14, 10, 21), (14, 14, 21, 21)):
            rect(*bounds)
    elif name == "scan":
        for points in ((3, 8, 3, 3, 8, 3), (16, 3, 21, 3, 21, 8),
                       (21, 16, 21, 21, 16, 21), (8, 21, 3, 21, 3, 16)):
            line(*points)
        line(6, 12, 18, 12)
        line(8, 8, 16, 8)
        line(8, 16, 16, 16)
    elif name == "portfolio":
        line(8, 6, 8, 3, 16, 3, 16, 6)
        rect(3, 6, 21, 21, 2)
        line(3, 11, 9, 14, 15, 14, 21, 11)
        rect(10, 12, 14, 16, 0.6)
    elif name == "settings":
        points = []
        for index in range(32):
            angle = 2 * math.pi * index / 32 - math.pi / 8
            radius = 9.5 if index % 4 in (1, 2) else 7.5
            points.extend((12 + radius * math.cos(angle), 12 + radius * math.sin(angle)))
        line(*points, *points[:2])
        oval(8.5, 8.5, 15.5, 15.5)
    elif name == "wallet":
        rect(3, 6, 21, 21, 2)
        line(4, 6, 17, 3, 17, 6)
        rect(14, 11, 21, 16, 1)
        oval(16.5, 13, 17.5, 14)
    elif name == "invested":
        line(3, 21, 21, 21)
        rect(5, 13, 8, 18, 0.5)
        rect(11, 10, 14, 18, 0.5)
        rect(17, 7, 20, 18, 0.5)
        line(4, 9, 10, 4, 14, 6, 20, 2)
        line(16, 2, 20, 2, 20, 6)
    elif name == "auction":
        line(7, 3, 15, 11, 11, 15, 3, 7, 7, 3)
        line(5, 5, 13, 13)
        line(13, 11, 21, 19, 19, 21, 11, 13)
        rect(3, 19, 13, 22, 1)
    elif name == "copy":
        line(7, 16, 4, 16, 4, 3, 16, 3, 16, 6)
        rect(8, 7, 21, 21, 1.5)
    elif name == "play":
        line(7, 4, 21, 12, 7, 20, 7, 4)
    elif name == "stop":
        rect(5, 5, 19, 19, 2)
    elif name == "refresh":
        items.append(canvas.create_arc(*coords((4, 4, 20, 20)), start=40, extent=285,
                                       style="arc", outline=color, width=stroke))
        line(20, 3, 20, 9, 14, 9)
    elif name == "check":
        line(4, 12, 9, 17, 20, 6)
    return tuple(items)


def _padding(value, radius):
    if isinstance(value, int):
        values = (value,) * 4
    else:
        values = tuple(value)
        if len(values) == 1:
            values *= 4
        elif len(values) == 2:
            values = (values[0], values[1], values[0], values[1])
        elif len(values) != 4:
            raise ValueError("Padding must be an integer or a tuple of 1, 2, or 4 integers")
    if any(not isinstance(item, int) or item < 0 for item in values):
        raise ValueError("Padding values must be nonnegative integers")
    # Keep the rectangular content frame within the rounded outline even with
    # zero requested padding; no rectangular child can cover a rounded corner.
    inset = math.ceil(radius * (1 - 1 / math.sqrt(2)))
    return tuple(max(inset, item) for item in values)


class MaterialSurface(tk.Frame):
    """A rounded panel whose ``body`` drives its requested content size.

    Padding follows ttk's integer, (horizontal, vertical), or (left, top,
    right, bottom) convention. Very small padding is increased only enough to
    keep the content frame inside the circular corners. The background canvas
    is placed, not packed/gridded, so it never participates in size propagation.
    No timers or global event bindings are created.
    """

    def __init__(self, parent, *, color=None, background=None, radius=24, padding=16):
        if not math.isfinite(radius) or radius < 0:
            raise ValueError("Surface radius must be a nonnegative finite number")
        left, top, right, bottom = _padding(padding, radius)
        super().__init__(parent, background=background or _parent_background(parent),
                         borderwidth=0, highlightthickness=0)
        self.color = color or COLORS["surface"]
        self.radius = radius
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._canvas = tk.Canvas(self, background=self.cget("background"),
                                 borderwidth=0, highlightthickness=0, takefocus=0)
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, background=self.color, borderwidth=0, highlightthickness=0)
        self.body.grid(row=0, column=0, sticky="nsew", padx=(left, right), pady=(top, bottom))
        tk.Misc.lower(self._canvas)
        self._canvas.bind("<Configure>", self._redraw)

    def _redraw(self, event):
        self._canvas.delete("all")
        if event.width > 0 and event.height > 0:
            _rounded_rect(self._canvas, 0, 0, event.width, event.height, self.radius, fill=self.color)


class MaterialButton(tk.Canvas):
    """A focusable pill button with ttk-compatible selection and disabled state.

    ``width`` is an optional minimum pixel width, never a character count.
    Heights are explicit pixels. Configure text, command, state, font, icon,
    variant, anchor, width, height, or background after construction as needed.
    Space invokes on release; Return invokes on press without key-repeat calls.
    All interaction bindings are local to this widget.
    """

    _VARIANTS = frozenset({"filled", "tonal", "text", "outlined", "nav"})
    _STATES = ("active", "disabled", "focus", "pressed", "selected", "background",
               "readonly", "alternate", "invalid")
    _CUSTOM = frozenset({"text", "command", "state", "variant", "icon", "width",
                         "height", "anchor", "background", "bg", "font"})

    def __init__(self, parent, *, text="", command=None, variant="filled", icon=None,
                 width=None, height=44, anchor="center", background=None, font=None):
        self._states = set()
        self._pointer_down = False
        self._hovered = False
        self._key_down = None
        self._text = ""
        self._command = None
        self._variant = "filled"
        self._icon = None
        self._minimum_width = None
        self._height = 44
        self._anchor = "center"
        self._font_spec = font or ("Segoe UI Semibold", 10)
        self._font = tkfont.Font(root=parent, font=self._font_spec)
        super().__init__(parent, background=background or _parent_background(parent),
                         borderwidth=0, highlightthickness=0, takefocus=1, cursor="hand2")
        self.configure(text=text, command=command, variant=variant, icon=icon,
                       width=width, height=height, anchor=anchor)
        self.bind("<Configure>", self._redraw)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._mouse_press)
        self.bind("<ButtonRelease-1>", self._mouse_release)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<KeyPress-space>", self._key_press)
        self.bind("<KeyRelease-space>", self._key_release)
        self.bind("<KeyPress-Return>", self._key_press)
        self.bind("<KeyRelease-Return>", self._key_release)
        self.bind("<KeyPress-KP_Enter>", self._key_press)
        self.bind("<KeyRelease-KP_Enter>", self._key_release)
        self.bind("<Escape>", self._cancel_press)

    def configure(self, cnf=None, **kwargs):
        if isinstance(cnf, str):
            if cnf in self._CUSTOM:
                return (cnf, cnf, cnf.title(), "", self.cget(cnf))
            return super().configure(cnf)
        if cnf is not None:
            kwargs = {**cnf, **kwargs}
        if not kwargs:
            options = super().configure()
            for name in self._CUSTOM - {"bg"}:
                options[name] = (name, name, name.title(), "", self.cget(name))
            return options
        custom = {name: value for name, value in kwargs.items() if name in self._CUSTOM}
        regular = {name: value for name, value in kwargs.items() if name not in self._CUSTOM}
        if "variant" in custom and custom["variant"] not in self._VARIANTS:
            raise ValueError(f"Unknown button variant: {custom['variant']!r}")
        if "icon" in custom and custom["icon"] is not None and custom["icon"] not in ICON_NAMES:
            raise ValueError(f"Unknown Material icon: {custom['icon']!r}")
        if "command" in custom and custom["command"] is not None and not callable(custom["command"]):
            raise TypeError("Button command must be callable or None")
        if "state" in custom and custom["state"] not in ("normal", "disabled"):
            raise ValueError("Button state must be 'normal' or 'disabled'")
        if "anchor" in custom and custom["anchor"] not in ("center", "w", "e", "n", "s", "nw", "ne", "sw", "se"):
            raise ValueError("Button anchor must be a Tk compass direction or 'center'")
        for name in ("width", "height"):
            value = custom.get(name)
            if name in custom and not (name == "width" and value is None):
                if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"Button {name} must be a positive finite pixel count")
        if "text" in custom:
            self._text = str(custom["text"])
        for name in ("command", "variant", "icon", "anchor"):
            if name in custom:
                setattr(self, "_" + name, custom[name])
        if "width" in custom:
            self._minimum_width = custom["width"]
        if "height" in custom:
            self._height = round(custom["height"])
        if "font" in custom:
            self._font_spec = custom["font"] or ("Segoe UI Semibold", 10)
            self._font = tkfont.Font(root=self, font=self._font_spec)
        for name in ("background", "bg"):
            if name in custom:
                regular["background"] = custom[name] or _parent_background(self.master)
        if "state" in custom:
            if custom["state"] == "disabled":
                self._states.add("disabled")
            else:
                self._states.discard("disabled")
        if "disabled" in self._states:
            self._clear_press()
            self._states.discard("active")
        elif self._hovered:
            self._states.add("active")
        regular["takefocus"] = 0 if "disabled" in self._states else 1
        regular["cursor"] = "arrow" if "disabled" in self._states else "hand2"
        natural = self._content_width() + (40 if self._text else 26)
        regular["width"] = max(44, natural, self._minimum_width or 0)
        regular["height"] = self._height
        super().configure(**regular)
        self._redraw()

    config = configure

    def cget(self, key):
        if key == "state":
            return "disabled" if "disabled" in self._states else "normal"
        if key == "font":
            return self._font_spec
        if key in ("text", "command", "variant", "icon", "anchor"):
            return getattr(self, "_" + key)
        return super().cget(key)

    def state(self, statespec=None):
        """Return current ttk states, or apply states and return an undo spec."""
        if statespec is None:
            return tuple(name for name in self._STATES if name in self._states)
        if isinstance(statespec, str):
            statespec = statespec.split()
        statespec = tuple(statespec)
        if any(value.lstrip("!") not in self._STATES for value in statespec):
            raise ValueError("Unsupported button state")
        changed = []
        for value in statespec:
            name = value.lstrip("!")
            enabled = not value.startswith("!")
            previous = name in self._states
            if previous != enabled:
                changed.append(name if previous else "!" + name)
                if enabled:
                    self._states.add(name)
                else:
                    self._states.discard(name)
        self.configure(state=self.cget("state"))
        return tuple(changed)

    def instate(self, statespec, callback=None, *args, **kwargs):
        if isinstance(statespec, str):
            statespec = statespec.split()
        matches = all((value.lstrip("!") in self._states) != value.startswith("!") for value in statespec)
        if matches and callback is not None:
            return callback(*args, **kwargs)
        return matches

    def invoke(self):
        if "disabled" not in self._states and self._command is not None:
            return self._command()
        return None

    def _content_width(self):
        text_width = max((self._font.measure(line) for line in self._text.splitlines()), default=0)
        return text_width + (20 + (10 if self._text else 0) if self._icon else 0)

    def _colors(self):
        c = COLORS
        background = super().cget("background")
        outline = ""
        if self._variant == "filled":
            fill, foreground = c["accent"], c["accent_text"]
        elif self._variant == "tonal":
            fill, foreground = c["secondary_container"], c["on_secondary_container"]
        elif self._variant == "nav":
            if "selected" in self._states:
                fill, foreground = c["primary_container"], c["on_primary_container"]
            else:
                fill, foreground = background, c["muted"]
        else:
            fill, foreground = background, c["accent"]
            if self._variant == "outlined":
                outline = c["outline"]
        if "disabled" in self._states:
            fill = c["raised"] if self._variant in ("filled", "tonal") else background
            foreground = c["quiet"]
            outline = c["border"] if outline else ""
        elif "pressed" in self._states:
            fill = _blend(fill, c["text"], 0.13) if fill.startswith("#") and len(fill) == 7 else c["raised"]
        elif "active" in self._states:
            fill = _blend(fill, c["text"], 0.07) if fill.startswith("#") and len(fill) == 7 else c["raised"]
        return fill, foreground, outline

    def _redraw(self, _event=None):
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1:
            width = float(super().cget("width"))
        if height <= 1:
            height = self._height
        self.delete("all")
        fill, foreground, outline = self._colors()
        radius = max(0, (height - 6) / 2)
        if "focus" in self._states and "disabled" not in self._states:
            _rounded_rect(self, 1, 1, width - 1, height - 1, radius + 2,
                          fill="", outline=COLORS["accent"], width=2)
        _rounded_rect(self, 3, 3, width - 3, height - 3, radius,
                      fill=fill, outline=outline, width=1)
        content_width = self._content_width()
        if "w" in self._anchor:
            left = 20
        elif "e" in self._anchor and self._anchor != "center":
            left = width - 20 - content_width
        else:
            left = (width - content_width) / 2
        if self._icon:
            draw_icon(self, self._icon, left, (height - 20) / 2, size=20, color=foreground)
            left += 20 + (10 if self._text else 0)
        if self._text:
            self.create_text(left, height / 2, text=self._text, fill=foreground,
                             font=self._font, anchor="w")

    def _inside(self, x, y):
        width, height = self.winfo_width(), self.winfo_height()
        if not (3 <= x <= width - 3 and 3 <= y <= height - 3):
            return False
        radius = max(0, (height - 6) / 2)
        center_x = min(max(x, 3 + radius), width - 3 - radius)
        return (x - center_x) ** 2 + (y - height / 2) ** 2 <= radius ** 2

    def _enter(self, _event):
        self._hovered = True
        if "disabled" not in self._states:
            self._states.add("active")
            if self._pointer_down:
                self._states.add("pressed")
        self._redraw()

    def _leave(self, _event):
        self._hovered = False
        self._states.discard("active")
        if self._pointer_down:
            self._states.discard("pressed")
        self._redraw()

    def _mouse_press(self, event):
        if "disabled" not in self._states and self._inside(event.x, event.y):
            self.focus_set()
            self._pointer_down = True
            self._states.add("pressed")
            self._redraw()
        return "break"

    def _mouse_release(self, event):
        invoke = self._pointer_down and self._inside(event.x, event.y)
        self._pointer_down = False
        self._states.discard("pressed")
        self._redraw()
        if invoke:
            self.invoke()
        return "break"

    def _focus_in(self, _event):
        self._states.add("focus")
        self._redraw()

    def _focus_out(self, _event):
        self._states.discard("focus")
        self._clear_press()
        self._redraw()

    def _key_press(self, event):
        if "disabled" not in self._states and self._key_down is None:
            self._key_down = event.keysym
            self._states.add("pressed")
            self._redraw()
            if event.keysym in ("Return", "KP_Enter"):
                self.invoke()
        return "break"

    def _key_release(self, event):
        invoke = self._key_down == "space" and event.keysym == "space"
        self._key_down = None
        self._states.discard("pressed")
        self._redraw()
        if invoke:
            self.invoke()
        return "break"

    def _clear_press(self):
        self._pointer_down = False
        self._key_down = None
        self._states.discard("pressed")

    def _cancel_press(self, _event=None):
        self._clear_press()
        self._redraw()
        return "break"
