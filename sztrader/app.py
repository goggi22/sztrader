from __future__ import annotations

import json
import math
import queue
import threading
import tkinter as tk
import webbrowser
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, ttk

from sztrader.material import MaterialButton, MaterialSurface, draw_icon
from sztrader.source import Cancelled, OfficialSource, SourceError, demo_snapshots
from sztrader.storage import Journal
from sztrader.strategy import Policy, evaluate
from sztrader.theme import COLORS, apply_theme
from sztrader.winclient import inspect_game

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings.json"


def money(value):
    return f"{value:,.0f}".replace(",", " ")


def number(text):
    value = float(str(text).replace(" ", "").replace("\u00a0", "").replace(",", "."))
    if not math.isfinite(value):
        raise ValueError("Число должно быть конечным")
    return value


class TraderApp:
    def __init__(self, root):
        self.root = root
        self.root.title("SZ Trader · RU · Анализ и виртуальные покупки")
        self.root.geometry("1280x860")
        self.root.minsize(1020, 710)
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.game_busy = False
        self.looping = False
        self.next_scan = None
        self.rows = {}
        self.ocr_rows = {}
        self.round_errors = []
        self._scan_locked_widgets = []
        self.journal = Journal(ROOT / "data" / "journal.sqlite3")
        self.defaults = self._load_settings()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.after(100, self._drain)

    def _load_settings(self):
        try:
            settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
            return settings if isinstance(settings, dict) else {}
        except (OSError, ValueError):
            return {}

    def _entry(self, parent, label, key, default, row, column):
        parent.columnconfigure(column, weight=1, uniform="fields")
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.grid(row=row, column=column, sticky="ew", padx=(0, 12 if column < 2 else 0), pady=(0, 12))
        ttk.Label(frame, text=label, style="CardMuted.TLabel").pack(anchor="w")
        variable = tk.StringVar(value=str(self.defaults.get(key, default)))
        entry = ttk.Entry(self._field_container(frame), textvariable=variable, width=13, font=("Segoe UI", 11))
        entry.pack(fill="x")
        self._scan_locked_widgets.append((entry, "normal"))
        setattr(self, key, variable)

    @staticmethod
    def _field_container(parent):
        surface = MaterialSurface(parent, color=COLORS["field"], background=COLORS["surface"], radius=12, padding=(4, 1))
        surface.pack(fill="x", pady=(6, 0))
        return surface.body

    def _build(self):
        self.style = apply_theme(self.root)
        self.app_icon = tk.PhotoImage(master=self.root, width=32, height=32)
        self.app_icon.put(COLORS["accent"], to=(0, 0, 32, 32))
        for offset, glyph in ((5, ("11111", "10000", "10000", "11111", "00001", "00001", "11111")),
                              (17, ("11111", "00001", "00010", "00100", "01000", "10000", "11111"))):
            for y, row in enumerate(glyph):
                for x, pixel in enumerate(row):
                    if pixel == "1":
                        self.app_icon.put(COLORS["accent_text"], to=(offset + x * 2, 9 + y * 2, offset + x * 2 + 2, 11 + y * 2))
        self.root.iconphoto(True, self.app_icon)
        self._empty_states = {}
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(1, weight=1)
        sidebar = ttk.Frame(self.root, style="Side.TFrame", width=220)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.pack_propagate(False)
        brand = ttk.Frame(sidebar, style="Side.TFrame")
        brand.pack(fill="x", padx=18, pady=(28, 35))
        logo = MaterialSurface(brand, color=COLORS["accent"], background=COLORS["sidebar"], radius=16, padding=(11, 9))
        logo.pack(side="left")
        tk.Label(logo.body, text="SZ", background=COLORS["accent"], foreground=COLORS["accent_text"],
                 font=("Segoe UI Semibold", 15)).pack()
        brand_text = ttk.Frame(brand, style="Side.TFrame")
        brand_text.pack(side="left", padx=(12, 0))
        ttk.Label(brand_text, text="SZ Trader", style="Side.TLabel", font=("Segoe UI Semibold", 15)).pack(anchor="w")
        ttk.Label(brand_text, text="Рынок STALZONE", style="SideMuted.TLabel", font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))
        ttk.Label(sidebar, text="ВАШЕ ПРОСТРАНСТВО", style="SideMuted.TLabel", font=("Segoe UI Semibold", 8)).pack(anchor="w", padx=24, pady=(0, 12))
        self.nav_area = ttk.Frame(sidebar, style="Side.TFrame")
        self.nav_area.pack(fill="x", padx=12)
        side_footer = MaterialSurface(sidebar, color=COLORS["surface"], background=COLORS["sidebar"], radius=22, padding=16)
        side_footer.pack(side="bottom", fill="x", padx=16, pady=22)
        self._icon(side_footer.body, "check", COLORS["surface"], COLORS["positive"], size=24).pack(anchor="w", pady=(0, 9))
        ttk.Label(side_footer.body, text="Локальное приложение", style="CardTitle.TLabel", font=("Segoe UI Semibold", 9)).pack(anchor="w")
        ttk.Label(side_footer.body, text="STALZONE · RU\nАнализ без реальных сделок", style="CardMuted.TLabel",
                  font=("Segoe UI", 8), justify="left").pack(anchor="w", pady=(5, 0))

        main = ttk.Frame(self.root, padding=(28, 24))
        self.main = main
        main.grid(row=0, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(3, weight=1)
        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        header.columnconfigure(0, weight=1)
        self.page_title = tk.StringVar(value="Обзор лотов")
        self.page_subtitle = tk.StringVar(value="Наблюдение за рынком и оценка по истории продаж")
        ttk.Label(header, textvariable=self.page_title, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        subtitle = ttk.Label(header, textvariable=self.page_subtitle, style="Muted.TLabel")
        subtitle.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        self._wrap(subtitle)
        self.mode_badge = tk.StringVar(value="DEMO · ВИРТУАЛЬНО")
        badge = MaterialSurface(header, color=COLORS["primary_container"], radius=18, padding=(12, 7))
        badge.grid(row=0, column=1, padx=(12, 12))
        tk.Label(badge.body, textvariable=self.mode_badge, background=COLORS["primary_container"],
                 foreground=COLORS["on_primary_container"], font=("Segoe UI Semibold", 8)).pack()
        self.read_game_button = MaterialButton(header, text="Прочитать игру", icon="scan", variant="tonal", command=self._inspect_game)
        self.read_game_button.grid(row=0, column=2)
        notice_panel = MaterialSurface(main, color=COLORS["secondary_container"], radius=16, padding=(12, 7))
        self.notice_panel = notice_panel
        notice_panel.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        self._icon(notice_panel.body, "check", COLORS["secondary_container"], COLORS["on_secondary_container"], size=18).pack(side="left", padx=(0, 8))
        notice = tk.Label(notice_panel.body, text="Виртуальный режим · реальные сделки не выполняются.",
                          background=COLORS["secondary_container"], foreground=COLORS["on_secondary_container"], font=("Segoe UI", 9), anchor="w", justify="left")
        notice.pack(side="left", fill="x", expand=True)
        self._wrap(notice)
        metrics = ttk.Frame(main)
        self.metrics_panel = metrics
        metrics.grid(row=2, column=0, sticky="ew", pady=(0, 20))
        self.budget_display = tk.StringVar(value="—")
        self.invested_display = tk.StringVar(value="0 ₽")
        self.ocr_count = tk.StringVar(value="0")
        for column, (label, variable, description, icon, fill, foreground) in enumerate((
            ("Торговый бюджет", self.budget_display, "Задаётся в настройках", "wallet", "primary_container", "on_primary_container"),
            ("Виртуально вложено", self.invested_display, "Портфель выбранного режима", "invested", "green_container", "on_green_container"),
            ("Строки аукциона", self.ocr_count, "На последнем снимке OCR", "auction", "peach_container", "on_peach_container"),
        )):
            metrics.columnconfigure(column, weight=1, uniform="metrics")
            color, ink = COLORS[fill], COLORS[foreground]
            card = MaterialSurface(metrics, color=color, radius=24, padding=18)
            card.grid(row=0, column=column, sticky="nsew", padx=(0, 12 if column < 2 else 0))
            card_header = tk.Frame(card.body, background=color)
            card_header.pack(fill="x")
            tk.Label(card_header, text=label, background=color, foreground=ink, font=("Segoe UI", 9)).pack(side="left")
            self._icon(card_header, icon, color, ink, size=22).pack(side="right")
            value_label = tk.Label(card.body, textvariable=variable, background=color, foreground=ink, font=("Segoe UI Semibold", 25), anchor="w")
            value_label.pack(fill="x", pady=(9, 3))
            if column == 0:
                self.budget_value_label = value_label
            description_label = tk.Label(card.body, text=description, background=color, foreground=ink, font=("Segoe UI", 9), anchor="w", justify="left")
            description_label.pack(fill="x")
            self._wrap(description_label)

        self.compact_summary = tk.StringVar(value="")
        self.compact_metrics = MaterialSurface(main, color=COLORS["primary_container"], radius=18, padding=(14, 8))
        self.compact_metrics.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        self._icon(self.compact_metrics.body, "wallet", COLORS["primary_container"], COLORS["on_primary_container"], size=20).pack(side="left", padx=(0, 10))
        compact_label = tk.Label(self.compact_metrics.body, textvariable=self.compact_summary,
                                background=COLORS["primary_container"], foreground=COLORS["on_primary_container"], font=("Segoe UI", 10), anchor="w", justify="left")
        compact_label.pack(side="left", fill="x", expand=True)
        self._wrap(compact_label)
        self.compact_metrics.grid_remove()
        self._compact_layout = False

        self.notebook = ttk.Notebook(main, style="Workspace.TNotebook")
        self.notebook.grid(row=3, column=0, sticky="nsew")
        self.results_tab = ttk.Frame(self.notebook)
        self.ocr_tab = ttk.Frame(self.notebook)
        self.portfolio_tab = ttk.Frame(self.notebook)
        self.settings_tab = ttk.Frame(self.notebook)
        pages = ((self.results_tab, "Обзор лотов", "Наблюдение за рынком и оценка по истории продаж"),
                 (self.ocr_tab, "Аукцион OCR", "Названия и цены с экрана игры · без управления аккаунтом"),
                 (self.portfolio_tab, "Портфель", "Виртуальные позиции и учёт вложенного бюджета"),
                 (self.settings_tab, "Настройки", "Бюджет, ограничения, список предметов и доступ к API"))
        self._page_info = {}
        self.nav_buttons = {}
        for icon, (page, title, description) in zip(("dashboard", "auction", "portfolio", "settings"), pages):
            self.notebook.add(page, text=title)
            self._page_info[str(page)] = (title, description)
            button = MaterialButton(self.nav_area, text=title, icon=icon, variant="nav", anchor="w", height=52,
                                    background=COLORS["sidebar"], command=lambda target=page: self.notebook.select(target))
            button.pack(fill="x", pady=4)
            self.nav_buttons[str(page)] = button
        self.notebook.bind("<<NotebookTabChanged>>", self._navigation_changed)

        results = self.results_tab
        results.columnconfigure(0, weight=1)
        results.rowconfigure(1, weight=1)
        self.lot_count = tk.StringVar(value="НАЙДЕННЫЕ ЛОТЫ · 0")
        results_heading = ttk.Frame(results)
        results_heading.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self._icon(results_heading, "dashboard", COLORS["background"], COLORS["accent"], size=22).pack(side="left", padx=(0, 8))
        ttk.Label(results_heading, textvariable=self.lot_count, style="Section.TLabel").pack(side="left")
        results_area = ttk.Frame(results)
        results_area.grid(row=1, column=0, sticky="nsew")
        self.table = self._table(results_area, [
            ("name", "Предмет", 230), ("qty", "Шт.", 55), ("buy", "Выкуп лота", 115),
            ("target", "Продажа / шт.", 120), ("profit", "Расч. прибыль", 120),
            ("roi", "ROI", 72), ("daily", "Шт. / день", 95), ("reason", "Решение", 330),
        ])
        self.table.tag_configure("eligible", foreground=COLORS["on_green_container"])
        self.table.tag_configure("rejected", foreground=COLORS["muted"])
        self.table.bind("<<TreeviewSelect>>", self._selection)
        self._empty_state(self.table, "Пока нет результатов", "Нажми «Сканировать», чтобы получить лоты и оценку стратегии.")
        self.detail = tk.StringVar(value="Выбери лот в таблице, чтобы посмотреть основание решения.")
        self._detail_box(results, self.detail, height=2).grid(row=2, column=0, sticky="ew", pady=(10, 0))
        actions = ttk.Frame(results)
        actions.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        MaterialButton(actions, text="Виртуально купить", icon="check", variant="filled", command=self._manual_buy).pack(side="left")
        MaterialButton(actions, text="Скопировать название", icon="copy", variant="text", command=self._copy_name).pack(side="left", padx=8)

        self.ocr_tab.columnconfigure(0, weight=1)
        self.ocr_tab.rowconfigure(1, weight=1)
        self.ocr_status = tk.StringVar(value="Открой аукцион в игре и нажми «Прочитать игру» вверху справа.")
        ocr_status = ttk.Label(self.ocr_tab, textvariable=self.ocr_status, style="Muted.TLabel")
        ocr_status.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.ocr_status_label = ocr_status
        self._wrap(ocr_status)
        ocr_area = ttk.Frame(self.ocr_tab)
        ocr_area.grid(row=1, column=0, sticky="nsew")
        self.ocr_table = self._table(ocr_area, [
            ("name", "Название на экране", 340), ("bid", "Ставка, ₽", 110),
            ("buy", "Выкуп, ₽", 110), ("reason", "Проверка OCR", 460),
        ])
        self.ocr_table.configure(height=5)
        self.ocr_table.tag_configure("warning", foreground=COLORS["on_peach_container"])
        self.ocr_table.bind("<<TreeviewSelect>>", self._ocr_selection)
        self._empty_state(self.ocr_table, "Прочитаем игровой аукцион", "Окно игры должно быть развёрнуто. Строки появятся здесь после чтения.")
        self.ocr_detail = tk.StringVar(value="Выбери строку для просмотра исходного текста и расхождений.")
        self.ocr_detail_box = self._detail_box(self.ocr_tab, self.ocr_detail, height=2)
        self.ocr_detail_box.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.raw_toggle = MaterialButton(self.ocr_tab, text="Показать исходный текст OCR", icon="auction", variant="text", height=40, command=self._toggle_ocr_raw)
        self.raw_toggle.grid(row=3, column=0, sticky="w", pady=(4, 0))
        self.raw_panel = ttk.Frame(self.ocr_tab)
        self.raw_panel.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        self.ocr_raw = self._text_box(self.raw_panel, height=3, readonly=True)
        self.raw_panel.grid_remove()
        self._raw_visible = False

        portfolio = self.portfolio_tab
        portfolio.columnconfigure(0, weight=1)
        portfolio.rowconfigure(1, weight=1)
        portfolio_heading = ttk.Frame(portfolio)
        portfolio_heading.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self._icon(portfolio_heading, "portfolio", COLORS["background"], COLORS["accent"], size=22).pack(side="left", padx=(0, 8))
        ttk.Label(portfolio_heading, text="ВИРТУАЛЬНЫЕ ПОЗИЦИИ", style="Section.TLabel").pack(side="left")
        portfolio_area = ttk.Frame(portfolio)
        portfolio_area.grid(row=1, column=0, sticky="nsew")
        self.positions_table = self._table(portfolio_area, [
            ("date", "Виртуальная покупка", 180), ("name", "Предмет", 270),
            ("qty", "Шт.", 70), ("cost", "Вложено", 150), ("target", "Цель / шт.", 150),
        ])
        self._empty_state(self.positions_table, "Портфель пока пуст", "Здесь будут виртуальные позиции выбранного режима данных.")
        portfolio_note = ttk.Label(portfolio, text="Цель продажи — расчёт. Исчезновение лота не считается продажей.", style="Muted.TLabel")
        portfolio_note.grid(row=2, column=0, sticky="ew", pady=(12, 8))
        self._wrap(portfolio_note)
        MaterialButton(portfolio, text="Очистить виртуальный портфель", icon="refresh", variant="text", command=self._reset).grid(row=3, column=0, sticky="w")
        self._build_settings()

        controls = ttk.Frame(main)
        self.controls = controls
        controls.grid(row=4, column=0, sticky="ew", pady=(18, 0))
        self.scan_button = MaterialButton(controls, text="Сканировать", icon="scan", variant="filled", command=self._scan)
        self.scan_button.pack(side="left")
        self.loop_button = MaterialButton(controls, text="Мониторинг", icon="play", variant="tonal", command=self._start_loop)
        self.loop_button.pack(side="left", padx=8)
        self.stop_button = MaterialButton(controls, text="Стоп", icon="stop", variant="text", command=self._stop)
        self.stop_button.pack(side="left")
        self.auto_paper = tk.BooleanVar(value=False)
        self.auto_paper_check = ttk.Checkbutton(controls, text="Автовыкуп · виртуально", style="Pill.TCheckbutton",
                                                variable=self.auto_paper)
        self.auto_paper_check.pack(side="left", padx=(18, 0))
        self._scan_locked_widgets.append((self.auto_paper_check, "normal"))
        self.status = tk.StringVar(value="Готово. Демо работает без ключей. Реальные данные требуют доступа к API.")
        status_surface = MaterialSurface(main, color=COLORS["surface"], radius=16, padding=(12, 7))
        self.status_surface = status_surface
        status_surface.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        self.status_icon = self._icon(status_surface.body, "check", COLORS["surface"], COLORS["positive"], size=18)
        self.status_icon.pack(side="left", padx=(0, 8))
        status_label = ttk.Label(status_surface.body, textvariable=self.status, style="CardMuted.TLabel", font=("Segoe UI", 9))
        status_label.pack(side="left", fill="x", expand=True)
        self._wrap(status_label)
        self.source_mode.trace_add("write", lambda *_: self._source_changed())
        self.balance.trace_add("write", lambda *_: self._update_budget_summary())
        for variable in (self.budget_display, self.invested_display, self.ocr_count):
            variable.trace_add("write", lambda *_: self._update_compact_summary())
        main.bind("<Configure>", self._responsive_layout)
        self._update_budget_summary()
        self._refresh_portfolio()
        self._navigation_changed()

    @staticmethod
    def _wrap(label):
        label.configure(wraplength=500)
        label.bind("<Configure>", lambda event: label.configure(wraplength=max(160, event.width - 4)))

    @staticmethod
    def _icon(parent, name, background, foreground, size=20):
        icon = tk.Canvas(parent, width=size + 4, height=size + 4, background=background,
                         highlightthickness=0, borderwidth=0, takefocus=0)
        draw_icon(icon, name, 2, 2, size=size, color=foreground)
        return icon

    def _navigation_changed(self, _event=None):
        current = self.notebook.select()
        title, description = self._page_info.get(current, ("SZ Trader", ""))
        self.page_title.set(title)
        self.page_subtitle.set(description)
        for page, button in self.nav_buttons.items():
            button.state(["selected" if page == current else "!selected"])

    def _update_budget_summary(self):
        try:
            value = money(int(number(self.balance.get()))) + " ₽"
        except (ValueError, OverflowError):
            value = "—"
        self.budget_display.set(value)
        self.budget_value_label.configure(font=("Segoe UI Semibold", max(13, 21 - max(0, len(value) - 14))))

    def _update_compact_summary(self):
        self.compact_summary.set(f"Бюджет: {self.budget_display.get()}   ·   Виртуально: {self.invested_display.get()}   ·   OCR: {self.ocr_count.get()}")

    def _responsive_layout(self, event):
        compact = event.height < 800
        if compact == self._compact_layout:
            return
        self._compact_layout = compact
        if compact:
            self.main.configure(padding=(20, 12))
            self.header.grid_configure(pady=(0, 8))
            self.notice_panel.grid_configure(pady=(0, 8))
            self.metrics_panel.grid_remove()
            self.compact_metrics.grid_configure(pady=(0, 8))
            self.compact_metrics.grid()
            self.controls.grid_configure(pady=(9, 0))
            self.status_surface.grid_configure(pady=(6, 0))
            self.ocr_status_label.grid_configure(pady=(0, 6))
            self.ocr_detail_box.grid_configure(pady=(6, 0))
            self.ocr_raw.configure(height=2)
        else:
            self.main.configure(padding=(28, 24))
            self.header.grid_configure(pady=(0, 14))
            self.notice_panel.grid_configure(pady=(0, 16))
            self.compact_metrics.grid_remove()
            self.metrics_panel.grid_configure(pady=(0, 20))
            self.metrics_panel.grid()
            self.controls.grid_configure(pady=(18, 0))
            self.status_surface.grid_configure(pady=(12, 0))
            self.ocr_status_label.grid_configure(pady=(0, 12))
            self.ocr_detail_box.grid_configure(pady=(10, 0))
            self.ocr_raw.configure(height=3)

    def _settings_section(self, parent, title, description):
        panel = MaterialSurface(parent, color=COLORS["surface"], radius=22, padding=18)
        panel.pack(fill="x", pady=(0, 14))
        ttk.Label(panel.body, text=title, style="CardTitle.TLabel").pack(anchor="w")
        label = ttk.Label(panel.body, text=description, style="CardMuted.TLabel")
        label.pack(fill="x", pady=(5, 0))
        self._wrap(label)
        content = ttk.Frame(panel.body, style="Card.TFrame")
        content.pack(fill="x", pady=(14, 0))
        return content

    def _build_settings(self):
        page = self.settings_tab
        page.rowconfigure(0, weight=1)
        page.columnconfigure(0, weight=1)
        canvas = tk.Canvas(page, background=COLORS["background"], highlightthickness=0, yscrollincrement=24)
        self.settings_canvas = canvas
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        scroll.grid(row=0, column=1, sticky="ns", padx=(10, 0))
        canvas.configure(yscrollcommand=scroll.set)
        settings = ttk.Frame(canvas)
        window = canvas.create_window(0, 0, window=settings, anchor="nw")
        settings.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        self.root.bind("<MouseWheel>", self._scroll_settings, add="+")

        risk = self._settings_section(settings, "Бюджет и ограничения", "Параметры анализа и виртуальных покупок. Баланс задаётся вручную.")
        fields = (("Торговый бюджет, ₽", "balance", 1_000_000), ("Минимальный ROI, %", "roi", 15),
                  ("Минимальная прибыль, ₽", "profit", 1_000), ("Комиссия, % *", "fee", 5),
                  ("Резерв бюджета, %", "reserve", 25), ("На одну покупку, %", "trade", 10),
                  ("На один товар, %", "item_limit", 25), ("Запас к цене, %", "slippage", 3),
                  ("Интервал сканирования, сек.", "interval", 90))
        for index, (label, key, default) in enumerate(fields):
            self._entry(risk, label, key, default, index // 3, index % 3)
        warning = ttk.Label(risk, text="* Комиссия 5% — стартовая настройка. Проверь фактическую комиссию в игре.", style="CardMuted.TLabel")
        warning.grid(row=3, column=0, columnspan=3, sticky="ew")
        self._wrap(warning)

        source = self._settings_section(settings, "Источник данных", "Демо доступно без ключей. Для реального рынка выбери официальный API · RU.")
        self.source_mode = tk.StringVar(value="Демо")
        self.price_mode = tk.StringVar(value=self.defaults.get("price_mode", "Не проверено"))
        self.history_price_mode = tk.StringVar(value=self.defaults.get("history_price_mode", "Не проверено"))
        for column, (label, variable, values, attribute) in enumerate((
            ("Рыночные данные", self.source_mode, ("Демо", "Официальный API · RU"), "source_combo"),
            ("Цена лота в API", self.price_mode, ("Не проверено", "За весь лот", "За штуку"), "price_combo"),
            ("Цена в истории API", self.history_price_mode, ("Не проверено", "За весь лот", "За штуку"), "history_combo"),
        )):
            source.columnconfigure(column, weight=1, uniform="source")
            frame = ttk.Frame(source, style="Card.TFrame")
            frame.grid(row=0, column=column, sticky="ew", padx=(0, 12 if column < 2 else 0))
            ttk.Label(frame, text=label, style="CardMuted.TLabel").pack(anchor="w")
            combo = ttk.Combobox(self._field_container(frame), textvariable=variable, values=values, state="readonly", width=18, font=("Segoe UI", 10))
            combo.pack(fill="x")
            setattr(self, attribute, combo)
            self._scan_locked_widgets.append((combo, "readonly"))
        unit_note = ttk.Label(source, text="Единицы цен активных лотов и истории проверь отдельно до виртуальных покупок на реальных данных.", style="CardMuted.TLabel")
        unit_note.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self._wrap(unit_note)
        MaterialButton(source, text="Прочитать окно игры", icon="scan", variant="outlined", command=self._inspect_game).grid(row=2, column=0, columnspan=3, sticky="w", pady=(12, 0))

        watch = self._settings_section(settings, "Предметы для наблюдения", "ID предмета | название — по одному на строку, до 50 предметов.")
        self.watchlist = self._text_box(watch, height=5, monospace=True)
        self.watchlist.insert("1.0", self.defaults.get("watchlist", ""))
        self._scan_locked_widgets.append((self.watchlist, "normal"))
        MaterialButton(watch, text="Официальный каталог предметов", icon="dashboard", variant="tonal", command=lambda: webbrowser.open(
            "https://github.com/EXBO-Studio/stalzone-database/tree/main/ru/items")).pack(anchor="w", pady=(12, 0))

        auth = self._settings_section(settings, "Доступ к API", "Введи Bearer token или пару Client ID + Client Secret. Ключи не сохраняются на диск.")
        self.token = tk.StringVar(value="")
        self.client_id = tk.StringVar(value="")
        self.secret = tk.StringVar(value="")
        for column, (label, variable, secret) in enumerate((("Bearer token", self.token, True),
                                                          ("Client ID", self.client_id, False),
                                                          ("Client Secret", self.secret, True))):
            auth.columnconfigure(column, weight=1, uniform="auth")
            frame = ttk.Frame(auth, style="Card.TFrame")
            frame.grid(row=0, column=column, sticky="ew", padx=(0, 12 if column < 2 else 0))
            ttk.Label(frame, text=label, style="CardMuted.TLabel").pack(anchor="w")
            entry = ttk.Entry(self._field_container(frame), textvariable=variable, show="*" if secret else "", width=18, font=("Segoe UI", 10))
            entry.pack(fill="x")
            self._scan_locked_widgets.append((entry, "normal"))
        env_note = ttk.Label(auth, text="Также поддерживаются переменные STALZONE_TOKEN / STALZONE_CLIENT_ID / STALZONE_CLIENT_SECRET.", style="CardMuted.TLabel")
        env_note.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self._wrap(env_note)

    def _scroll_settings(self, event):
        if self.notebook.select() != str(self.settings_tab):
            return
        target = event.widget
        if hasattr(event, "x_root") and hasattr(event, "y_root"):
            pointed = self.root.winfo_containing(event.x_root, event.y_root)
            if pointed is not None:
                target = pointed
        if target is None or isinstance(target, (tk.Text, ttk.Combobox)):
            return
        ancestor = target
        while ancestor is not None and ancestor is not self.settings_canvas:
            ancestor = ancestor.master
        if ancestor is None:
            return
        if event.delta:
            steps = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
            self.settings_canvas.yview_scroll(steps, "units")
            return "break"

    @staticmethod
    def _text_box(parent, height=3, readonly=False, monospace=False):
        surface = MaterialSurface(parent, color=COLORS["field"], background=COLORS["surface"], radius=14, padding=(5, 3))
        surface.pack(fill="both", expand=True)
        holder = ttk.Frame(surface.body, style="Card.TFrame")
        holder.pack(fill="both", expand=True)
        text = tk.Text(holder, height=height, wrap="word", background=COLORS["field"], foreground=COLORS["text"],
                       insertbackground=COLORS["accent"], selectbackground=COLORS["selected"], selectforeground=COLORS["text"],
                       relief="flat", borderwidth=0, highlightthickness=1, highlightbackground=COLORS["border"],
                       highlightcolor=COLORS["accent"], padx=11, pady=9,
                       font=("Consolas" if monospace else "Segoe UI", 10), state="disabled" if readonly else "normal")
        text.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        return text

    def _detail_box(self, parent, variable, height):
        frame = ttk.Frame(parent, style="Card.TFrame")
        text = self._text_box(frame, height=height, readonly=True)

        def update(*_):
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", variable.get())
            text.configure(state="disabled")

        variable.trace_add("write", update)
        update()
        return frame

    def _empty_state(self, table, title, description):
        panel = ttk.Frame(table, style="Card.TFrame", padding=(18, 14))
        ttk.Label(panel, text=title, style="CardTitle.TLabel").pack()
        ttk.Label(panel, text=description, style="CardMuted.TLabel", wraplength=310, justify="center").pack(pady=(7, 0))
        self._empty_states[table] = panel
        self._sync_empty(table)

    def _sync_empty(self, table):
        panel = self._empty_states.get(table)
        if panel is not None:
            if table.get_children():
                panel.place_forget()
            else:
                panel.place(relx=0.5, rely=0.52, anchor="center")

    def _toggle_ocr_raw(self):
        self._raw_visible = not self._raw_visible
        if self._raw_visible:
            self.raw_panel.grid()
        else:
            self.raw_panel.grid_remove()
        self.raw_toggle.configure(text="Скрыть исходный текст OCR" if self._raw_visible else "Показать исходный текст OCR")

    def _set_scan_lock(self, locked):
        for widget, unlocked_state in self._scan_locked_widgets:
            widget.configure(state="disabled" if locked else unlocked_state)

    def _source_changed(self):
        if self.busy and hasattr(self, "round_region"):
            expected = "Демо" if self.round_region == "DEMO" else "Официальный API · RU"
            if self.source_mode.get() != expected:
                self.source_mode.set(expected)
                return
        self._refresh_portfolio()

    def _table(self, parent, columns):
        surface = MaterialSurface(parent, color=COLORS["surface"], radius=22, padding=1)
        surface.pack(fill="both", expand=True)
        holder = surface.body
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        table = ttk.Treeview(holder, columns=[c[0] for c in columns], show="headings", height=7)
        for key, label, width in columns:
            text_column = key in ("name", "reason", "date")
            table.heading(key, text=label, anchor="w" if text_column else "e")
            table.column(key, width=width, minwidth=140 if text_column else width,
                         stretch=text_column, anchor="w" if text_column else "e")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=table.yview)
        horizontal = ttk.Scrollbar(holder, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        table.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        table.tag_configure("stripe", background=COLORS["stripe"])
        return table

    def _region(self):
        return "DEMO" if self.source_mode.get() == "Демо" else "RU"

    def _policy(self):
        return Policy(balance=int(number(self.balance.get())), min_roi=number(self.roi.get()) / 100,
                      min_profit=int(number(self.profit.get())), fee_fraction=number(self.fee.get()) / 100,
                      reserve_fraction=number(self.reserve.get()) / 100,
                      max_trade_fraction=number(self.trade.get()) / 100,
                      max_item_fraction=number(self.item_limit.get()) / 100,
                      slippage_fraction=number(self.slippage.get()) / 100)

    def _save(self):
        keys = ("balance", "roi", "profit", "fee", "reserve", "trade", "item_limit", "slippage", "interval")
        result = {key: getattr(self, key).get() for key in keys}
        result.update(watchlist=self.watchlist.get("1.0", "end").strip(), price_mode=self.price_mode.get(),
                      history_price_mode=self.history_price_mode.get())
        temporary = SETTINGS.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(SETTINGS)

    def _items(self):
        result = {}
        for line in self.watchlist.get("1.0", "end").splitlines():
            if not line.strip():
                continue
            item_id, _, name = line.partition("|")
            item_id = item_id.strip()
            if not item_id or len(item_id) > 100 or any(c in item_id for c in "/\\?# "):
                raise ValueError("Проверь ID предмета в списке наблюдения")
            result[item_id] = name.strip() or item_id
        if not result or len(result) > 50:
            raise ValueError("Для API добавь от 1 до 50 предметов в список наблюдения")
        return list(result.items())

    def _scan(self):
        if self.busy:
            return
        if self.next_scan:
            self.root.after_cancel(self.next_scan)
            self.next_scan = None
        try:
            self.round_policy = self._policy()
            self.round_interval = int(number(self.interval.get()))
            if not 30 <= self.round_interval <= 86400:
                raise ValueError("Интервал должен быть от 30 до 86400 секунд")
            self.round_region = self._region()
            items = self._items() if self.round_region == "RU" else []
            self.round_units = {"Не проверено": "unverified", "За весь лот": "lot", "За штуку": "unit"}[self.price_mode.get()]
            self.round_history_units = {"Не проверено": "unverified", "За весь лот": "lot", "За штуку": "unit"}[self.history_price_mode.get()]
            self.round_auto_paper = self.auto_paper.get()
            self._save()
        except (ValueError, KeyError, OSError) as exc:
            messagebox.showerror("Проверь настройки", str(exc))
            self.looping = False
            return
        self.stop.clear()
        self.busy = True
        self.round_errors = []
        self.rows.clear()
        self.table.delete(*self.table.get_children())
        self.lot_count.set("НАЙДЕННЫЕ ЛОТЫ · 0")
        self._sync_empty(self.table)
        self.scan_button.configure(state="disabled")
        self._set_scan_lock(True)
        self.status.set("Сканирование… HTTP-запросы выполняются последовательно с ограничением частоты.")
        source = OfficialSource(self.stop, token=self.token.get().strip(), client_id=self.client_id.get().strip(),
                                client_secret=self.secret.get().strip())
        threading.Thread(target=self._worker, args=(source, items, self.round_region,
                         self.round_units, self.round_history_units), daemon=True).start()

    def _worker(self, source, items, region, units, history_units):
        try:
            if region == "DEMO":
                for snapshot in demo_snapshots():
                    if self.stop.is_set():
                        break
                    self.events.put(("snapshot", snapshot))
            else:
                for item_id, name in items:
                    if self.stop.is_set():
                        break
                    try:
                        self.events.put(("snapshot", source.fetch("RU", item_id, name, units,
                                                                  history_price_mode=history_units)))
                    except Cancelled:
                        break
                    except SourceError as exc:
                        self.events.put(("error", f"{name}: {exc}"))
                        break
        except Exception as exc:
            self.events.put(("error", f"Ошибка обработки: {type(exc).__name__}: {exc}"))
        finally:
            self.events.put(("done", None))

    def _decision(self, snapshot, lot, policy, region):
        spent, exposure = self.journal.portfolio(region)
        competitors = [other.buyout_price / other.quantity for other in snapshot.lots
                       if other.lot_id != lot.lot_id and other.variant == lot.variant
                       and other.buyout_price > 0 and other.quantity > 0]
        decision = evaluate(lot, snapshot.sales, policy, now=datetime.now(timezone.utc),
                            observed_at=snapshot.observed_at, available_balance=policy.balance - spent,
                            item_exposure=exposure.get(lot.item_id, 0), competing_unit_prices=competitors)
        extra = []
        if not snapshot.complete:
            extra.append(snapshot.note or "Неполная выборка API")
        if self.journal.has_position(region, lot.lot_id):
            extra.append("Этот отпечаток лота уже есть в виртуальном портфеле")
        return replace(decision, eligible=False, reasons=decision.reasons + tuple(extra)) if extra else decision

    def _receive(self, snapshot):
        if self._region() != self.round_region:
            self.round_errors.append("Режим источника изменён во время сканирования")
            self.stop.set()
            self.looping = False
            return
        for lot in sorted(snapshot.lots, key=lambda item: item.buyout_price):
            decision = self._decision(snapshot, lot, self.round_policy, self.round_region)
            self.journal.record(self.round_region, lot, decision, snapshot.observed_at)
            reason = "; ".join(decision.reasons) if not decision.eligible else "Подходит по настройкам"
            if self.round_auto_paper and not self.stop.is_set() and decision.eligible:
                bought = self.journal.paper_buy(self.round_region, lot, decision,
                                                self.round_policy.balance, self.round_policy.reserve_fraction)
                if bought:
                    reason = "ВИРТУАЛЬНО куплен"
            row = self.table.insert("", "end", values=(
                lot.name, lot.quantity, money(lot.buyout_price), money(decision.target_unit_price),
                money(decision.net_profit), f"{decision.roi:.1%}", f"{decision.daily_sales:.1f}", reason),
                tags=("eligible" if decision.eligible else "rejected", "stripe" if len(self.rows) % 2 else "plain"))
            self.rows[row] = (snapshot, lot, decision, self.round_region)
        self.lot_count.set(f"НАЙДЕННЫЕ ЛОТЫ · {len(self.rows)}")
        self._sync_empty(self.table)
        self._refresh_portfolio()

    def _drain(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "snapshot" and not self.stop.is_set():
                    self._receive(data)
                elif kind == "error":
                    self.round_errors.append(data)
                elif kind == "game":
                    self.game_busy = False
                    self._receive_game(data)
                elif kind == "game_error":
                    self.game_busy = False
                    self.ocr_status.set(str(data))
                    self.status.set(str(data))
                elif kind == "done":
                    self.busy = False
                    self.scan_button.configure(state="normal")
                    self._set_scan_lock(False)
                    if self.round_errors:
                        self.status.set(" | ".join(self.round_errors))
                        self.looping = False
                    elif self.stop.is_set():
                        self.status.set("Остановлено. Новые виртуальные покупки отключены.")
                    else:
                        self.status.set(f"{datetime.now():%H:%M:%S} · Обработано лотов: {len(self.rows)} · "
                                        f"Режим: {self.round_region}. Реальные сделки не выполнялись.")
                    if self.looping:
                        self.next_scan = self.root.after(self.round_interval * 1000, self._scan)
        except queue.Empty:
            pass
        except Exception as exc:
            error = f"Ошибка обработки результатов: {type(exc).__name__}: {exc}"
            self.round_errors.append(error)
            self.looping = False
            self.stop.set()
            self.busy = False
            self.scan_button.configure(state="normal")
            self._set_scan_lock(False)
            self.status.set(error)
        self.root.after(100, self._drain)

    def _start_loop(self):
        if self.busy:
            return
        self.looping = True
        self._scan()

    def _inspect_game(self):
        if self.game_busy:
            return
        self.game_busy = True
        self.notebook.select(self.ocr_tab)
        self.ocr_table.delete(*self.ocr_table.get_children())
        self.ocr_rows.clear()
        self.ocr_count.set("0")
        self._sync_empty(self.ocr_table)
        self.ocr_detail.set("Чтение нового снимка; предыдущие строки очищены.")
        self.ocr_raw.configure(state="normal")
        self.ocr_raw.delete("1.0", "end")
        self.ocr_raw.configure(state="disabled")
        self.ocr_status.set("Чтение окна STALZONE и увеличенной таблицы через Windows OCR…")
        self.status.set(self.ocr_status.get())

        def work():
            try:
                self.events.put(("game", inspect_game()))
            except Exception as exc:
                self.events.put(("game_error", f"Ошибка OCR: {type(exc).__name__}: {exc}"))

        threading.Thread(target=work, daemon=True).start()

    def _receive_game(self, data):
        found = "Аукцион распознан" if data["auction_visible"] else "Аукцион не распознан"
        balance = data.get("displayed_balance")
        rows = data.get("auction_rows", [])
        self.ocr_table.delete(*self.ocr_table.get_children())
        self.ocr_rows.clear()
        for index, row in enumerate(rows):
            item = self.ocr_table.insert("", "end", values=(
                row["name"] or "(название не прочитано)", money(row["bid"]) if row["bid"] is not None else "—",
                money(row["buyout"]) if row["buyout"] is not None else "—",
                "; ".join(row["warnings"]) or "Сверь название и цену с игрой",
            ), tags=("warning" if row["warnings"] else "plain", "stripe" if index % 2 else "plain"))
            self.ocr_rows[item] = row
        self.ocr_count.set(str(len(rows)))
        self._sync_empty(self.ocr_table)
        summary = (f"{found} · Строк: {len(rows)} · " +
                   (f"Баланс на экране: {money(balance)} ₽. " if balance is not None else "Баланс не распознан. ") +
                   "Названия и цены требуют сверки с игрой.")
        self.status.set(summary)
        if data.get("ocr_warnings"):
            summary += " " + "; ".join(data["ocr_warnings"])
        self.ocr_status.set(summary)
        self.ocr_detail.set("Выбери строку: ниже появятся исходные поля и вариант увеличенного OCR.")
        self.ocr_raw.configure(state="normal")
        self.ocr_raw.delete("1.0", "end")
        self.ocr_raw.insert("1.0", data.get("text", ""))
        self.ocr_raw.configure(state="disabled")

    def _ocr_selection(self, _event=None):
        selected = self.ocr_table.selection()
        row = self.ocr_rows.get(selected[0]) if selected else None
        if row:
            detail = (f"Исходное название: {row['raw_name'] or 'не прочитано'} · "
                      f"Ставка OCR: {row['raw_bid'] or '—'} · Выкуп OCR: {row['raw_buyout'] or '—'}")
            if row["name_alternative"]:
                detail += " · Увеличенный OCR: " + row["name_alternative"]
            evidence = row.get("enhanced_prices")
            if evidence:
                detail += (f" · Ставка увеличенного OCR: {evidence['raw_bid'] or '—'}"
                           f" · Выкуп увеличенного OCR: {evidence['raw_buyout'] or '—'}")
            self.ocr_detail.set(detail + " · " + "; ".join(row["warnings"]))

    def _stop(self):
        self.looping = False
        self.stop.set()
        if self.next_scan:
            self.root.after_cancel(self.next_scan)
            self.next_scan = None
        self.status.set("Остановка…" if self.busy else "Остановлено.")

    def _selected(self):
        selected = self.table.selection()
        return self.rows.get(selected[0]) if selected else None

    def _selection(self, _event=None):
        selected = self._selected()
        if selected:
            snapshot, lot, decision, region = selected
            self.detail.set(f"{region} · ID {lot.item_id} · Продаж в выборке: {decision.sample_count} · "
                            f"Оценка срока выхода: {decision.exit_days:.1f} дн. · "
                            f"Разброс: {decision.volatility:.1%} · " + "; ".join(decision.reasons) +
                            (" · " + snapshot.note if snapshot.note else ""))

    def _manual_buy(self):
        selected = self._selected()
        if not selected:
            return
        snapshot, lot, _, region = selected
        if region != self._region():
            messagebox.showinfo("Режим изменился", "Выполни новое сканирование в выбранном режиме.")
            return
        try:
            policy = self._policy()
            decision = self._decision(snapshot, lot, policy, region)
            if not decision.eligible:
                messagebox.showinfo("Покупка отклонена", "\n".join(decision.reasons))
                return
            bought = self.journal.paper_buy(region, lot, decision, policy.balance, policy.reserve_fraction)
            self.status.set("Записана виртуальная покупка." if bought else "Покупка уже учтена или превышает бюджет.")
            self._refresh_portfolio()
        except (ValueError, OSError) as exc:
            messagebox.showerror("Проверь настройки", str(exc))

    def _copy_name(self):
        selected = self._selected()
        if selected:
            self.root.clipboard_clear()
            self.root.clipboard_append(selected[1].name)

    def _refresh_portfolio(self):
        if not hasattr(self, "positions_table"):
            return
        self.positions_table.delete(*self.positions_table.get_children())
        positions = self.journal.positions(self._region())
        for index, position in enumerate(positions):
            self.positions_table.insert("", "end", values=(position["opened_at"][:19].replace("T", " "),
                position["name"], position["quantity"], money(position["cost"]), money(position["target_unit"])),
                tags=("stripe" if index % 2 else "plain",))
        self.invested_display.set(money(sum(position["cost"] for position in positions)) + " ₽")
        self.mode_badge.set(f"{self._region()} · ВИРТУАЛЬНО")
        self._sync_empty(self.positions_table)

    def _reset(self):
        if self.busy:
            messagebox.showinfo("Сканирование идёт", "Сначала останови сканирование.")
            return
        if messagebox.askyesno("Очистка симуляции", "Удалить виртуальные позиции текущего режима? История решений сохранится."):
            self.journal.reset_paper(self._region())
            self._refresh_portfolio()

    def _close(self):
        self._stop()
        try:
            self._save()
        except OSError:
            pass
        self.journal.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    TraderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
