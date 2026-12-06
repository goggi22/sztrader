from tkinter import ttk


COLORS = {
    "background": "#f8f7fc",
    "sidebar": "#f2eef8",
    "surface": "#ffffff",
    "raised": "#f0edf6",
    "field": "#f6f3fa",
    "border": "#ded8e6",
    "text": "#221f29",
    "muted": "#726c7c",
    "quiet": "#8c8596",
    "accent": "#6750a4",
    "accent_hover": "#5b4596",
    "accent_text": "#ffffff",
    "positive": "#286344",
    "selected": "#eaddff",
    "stripe": "#faf8fe",
    "primary_container": "#eaddff",
    "on_primary_container": "#321b55",
    "secondary_container": "#e8def8",
    "on_secondary_container": "#4a405b",
    "green_container": "#e0f2e7",
    "on_green_container": "#24543a",
    "peach_container": "#ffe9dc",
    "on_peach_container": "#754b36",
    "surface_container": "#f1edf7",
    "surface_container_high": "#ece6f2",
    "outline": "#797282",
}


def apply_theme(root):
    """Apply the light Material palette, retaining the existing ttk style names."""
    c = COLORS
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=c["background"])
    root.option_add("*TCombobox*Listbox.background", c["field"])
    root.option_add("*TCombobox*Listbox.foreground", c["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", c["primary_container"])
    root.option_add("*TCombobox*Listbox.selectForeground", c["on_primary_container"])
    root.option_add("*TCombobox*Listbox.font", ("Segoe UI", 10))
    style.configure(".", background=c["background"], foreground=c["text"], font=("Segoe UI", 10))
    for prefix, background in (("", c["background"]), ("Card.", c["surface"]),
                               ("Side.", c["sidebar"]), ("Raised.", c["raised"])):
        style.configure(prefix + "TFrame", background=background)
        style.configure(prefix + "TLabel", background=background, foreground=c["text"])
    style.configure("Muted.TLabel", foreground=c["muted"])
    style.configure("CardMuted.TLabel", background=c["surface"], foreground=c["muted"])
    style.configure("SideMuted.TLabel", background=c["sidebar"], foreground=c["muted"])
    style.configure("Title.TLabel", font=("Segoe UI Semibold", 24))
    style.configure("Section.TLabel", font=("Segoe UI Semibold", 11))
    style.configure("CardTitle.TLabel", background=c["surface"], font=("Segoe UI Semibold", 11))
    style.configure("Metric.TLabel", background=c["surface"], font=("Segoe UI Semibold", 24))
    style.configure("MetricLabel.TLabel", background=c["surface"], foreground=c["muted"], font=("Segoe UI", 9))
    style.configure("Badge.TLabel", background=c["primary_container"], foreground=c["on_primary_container"],
                    padding=(12, 6), font=("Segoe UI Semibold", 9))
    style.configure("Notice.TLabel", foreground=c["accent"], font=("Segoe UI", 9))
    style.configure("TButton", background=c["secondary_container"], foreground=c["on_secondary_container"],
                    bordercolor=c["secondary_container"], lightcolor=c["secondary_container"],
                    darkcolor=c["secondary_container"], borderwidth=0, relief="flat",
                    padding=(15, 10), font=("Segoe UI Semibold", 10), focuscolor=c["accent"])
    style.map("TButton", background=[("disabled", c["raised"]), ("pressed", "#d2c5e8"), ("active", "#ded3ee")],
              foreground=[("disabled", c["quiet"])], bordercolor=[("focus", c["accent"])])
    style.configure("Accent.TButton", background=c["accent"], foreground=c["accent_text"],
                    bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"])
    style.map("Accent.TButton", background=[("disabled", c["raised"]), ("pressed", "#503b87"), ("active", c["accent_hover"])],
              foreground=[("disabled", c["muted"]), ("!disabled", c["accent_text"])],
              bordercolor=[("disabled", c["border"]), ("!disabled", c["accent"])])
    style.configure("Quiet.TButton", background=c["background"], borderwidth=0, foreground=c["accent"], padding=(10, 8))
    style.map("Quiet.TButton", background=[("disabled", c["background"]), ("pressed", c["secondary_container"]),
                                          ("active", c["raised"])], foreground=[("disabled", c["quiet"]), ("active", c["accent"])])
    style.configure("Nav.TButton", background=c["sidebar"], foreground=c["muted"], anchor="w",
                    borderwidth=0, padding=(14, 13), font=("Segoe UI Semibold", 10))
    style.map("Nav.TButton", background=[("disabled", c["sidebar"]), ("selected", c["primary_container"]),
                                        ("active", c["secondary_container"])],
              foreground=[("disabled", c["quiet"]), ("selected", c["on_primary_container"]), ("active", c["text"])])
    style.configure("TEntry", fieldbackground=c["field"], foreground=c["text"], bordercolor=c["border"],
                    lightcolor=c["border"], darkcolor=c["border"], padding=(10, 8), insertcolor=c["accent"])
    style.map("TEntry", bordercolor=[("disabled", c["border"]), ("focus", c["accent"])],
              fieldbackground=[("disabled", c["raised"])], foreground=[("disabled", c["quiet"])])
    style.configure("TCombobox", fieldbackground=c["field"], foreground=c["text"], arrowcolor=c["muted"],
                    background=c["field"], bordercolor=c["border"], lightcolor=c["border"], darkcolor=c["border"],
                    padding=(9, 7), arrowsize=13)
    style.map("TCombobox", fieldbackground=[("disabled", c["raised"]), ("readonly", c["field"])],
              foreground=[("disabled", c["quiet"]), ("readonly", c["text"])],
              arrowcolor=[("disabled", c["quiet"]), ("active", c["accent"])],
              bordercolor=[("disabled", c["border"]), ("focus", c["accent"])],
              selectbackground=[("readonly", c["field"])], selectforeground=[("readonly", c["text"])])
    style.configure("TCheckbutton", padding=(0, 6), indicatorbackground=c["field"],
                    indicatorforeground=c["accent_text"], bordercolor=c["border"], focuscolor=c["accent"])
    style.map("TCheckbutton", background=[("active", c["background"])],
              foreground=[("disabled", c["quiet"])],
              indicatorbackground=[("disabled", c["raised"]), ("selected", c["accent"])],
              indicatorforeground=[("disabled", c["quiet"])],
              bordercolor=[("disabled", c["border"]), ("selected", c["accent"]), ("active", c["accent"])])
    for prefix, background in (("Card.", c["surface"]), ("Side.", c["sidebar"])):
        style.configure(prefix + "TCheckbutton", background=background)
        style.map(prefix + "TCheckbutton", background=[("active", background)])
    style.configure("Workspace.TNotebook", borderwidth=0, background=c["background"], tabmargins=0,
                    bordercolor=c["background"], lightcolor=c["background"], darkcolor=c["background"])
    style.layout("Workspace.TNotebook.Tab", [])
    style.configure("Treeview", background=c["surface"], fieldbackground=c["surface"], foreground=c["text"],
                    rowheight=38, borderwidth=0, relief="flat", font=("Segoe UI", 10),
                    bordercolor=c["surface"], lightcolor=c["surface"], darkcolor=c["surface"])
    style.map("Treeview", background=[("selected", c["selected"])], foreground=[("selected", c["on_primary_container"])])
    style.configure("Treeview.Heading", background=c["raised"], foreground=c["muted"],
                    padding=(12, 11), borderwidth=0, relief="flat", font=("Segoe UI Semibold", 9))
    style.map("Treeview.Heading", background=[("pressed", c["secondary_container"]), ("active", c["surface_container_high"])],
              foreground=[("active", c["text"])])
    style.configure("TScrollbar", background=c["border"], troughcolor=c["surface"],
                    bordercolor=c["surface"], lightcolor=c["border"], darkcolor=c["border"],
                    arrowcolor=c["muted"], arrowsize=11, width=11, borderwidth=0, relief="flat", gripcount=0)
    style.map("TScrollbar", background=[("active", c["quiet"]), ("pressed", c["muted"])])
    for direction, sticky in (("Vertical", "ns"), ("Horizontal", "ew")):
        style.layout(direction + ".TScrollbar", [
            (direction + ".Scrollbar.trough", {"sticky": "nswe", "children": [
                (direction + ".Scrollbar.thumb", {"expand": "1", "sticky": sticky})
            ]})
        ])
    style.configure("TSeparator", background=c["border"])
    return style
