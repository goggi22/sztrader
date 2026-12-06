from __future__ import annotations

import ctypes
import json
import math
import os
import re
import struct
import subprocess
import tempfile
from ctypes import wintypes as W
from dataclasses import dataclass
from pathlib import Path

from .auction_ocr import find_auction_layout, has_unassigned_prices, merge_auction_rows, parse_auction_rows, restore_coordinates


class ClientError(Exception):
    pass


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    pixels: bytes

    def enhance_text(self, scale=3):
        if type(scale) is not int or not 1 <= scale <= 4:
            raise ClientError("Масштаб OCR должен быть целым числом от 1 до 4")
        if max(self.width, self.height) * scale > 2500:
            raise ClientError("Увеличенная область OCR слишком большая")
        rows = []
        for y in range(self.height):
            row = bytearray()
            for x in range(self.width):
                offset = (y * self.width + x) * 4
                value = 255 - max(0, min(255, (max(self.pixels[offset:offset + 3]) - 32) * 255 // 160))
                row.extend(bytes((value, value, value, 255)) * scale)
            rows.append(bytes(row) * scale)
        return Frame(self.width * scale, self.height * scale, b"".join(rows))

    def crop(self, left, top, right, bottom):
        if not (0 <= left < right <= self.width and 0 <= top < bottom <= self.height):
            raise ClientError("Область OCR выходит за границы окна")
        pixels = b"".join(self.pixels[(y * self.width + left) * 4:(y * self.width + right) * 4]
                          for y in range(top, bottom))
        return Frame(right - left, bottom - top, pixels)

    def save_bmp(self, path):
        header = struct.pack("<2sIHHI", b"BM", 54 + len(self.pixels), 0, 0, 54)
        info = struct.pack("<IiiHHIIiiII", 40, self.width, -self.height, 1, 32,
                           0, len(self.pixels), 2835, 2835, 0, 0)
        Path(path).write_bytes(header + info + self.pixels)


def _apis():
    if os.name != "nt":
        raise ClientError("Подключение к игровому окну поддерживается только в Windows")
    user = ctypes.WinDLL("user32", use_last_error=True)
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    user.SetProcessDPIAware()
    signatures = [
        (user.FindWindowW, [W.LPCWSTR, W.LPCWSTR], W.HWND),
        (user.GetForegroundWindow, [], W.HWND),
        (user.GetWindowRect, [W.HWND, ctypes.POINTER(W.RECT)], W.BOOL),
        (user.GetWindowDC, [W.HWND], W.HDC),
        (user.PrintWindow, [W.HWND, W.HDC, W.UINT], W.BOOL),
        (user.ReleaseDC, [W.HWND, W.HDC], ctypes.c_int),
        (user.IsIconic, [W.HWND], W.BOOL),
        (gdi.CreateCompatibleDC, [W.HDC], W.HDC),
        (gdi.CreateCompatibleBitmap, [W.HDC, ctypes.c_int, ctypes.c_int], W.HBITMAP),
        (gdi.SelectObject, [W.HDC, W.HGDIOBJ], W.HGDIOBJ),
        (gdi.GetDIBits, [W.HDC, W.HBITMAP, W.UINT, W.UINT, W.LPVOID, W.LPVOID, W.UINT], ctypes.c_int),
        (gdi.DeleteObject, [W.HGDIOBJ], W.BOOL),
        (gdi.DeleteDC, [W.HDC], W.BOOL),
    ]
    for function, args, result in signatures:
        function.argtypes = args
        function.restype = result
    return user, gdi


def capture_game():
    user, gdi = _apis()
    handle = user.FindWindowW(None, "STALZONE")
    if not handle or user.IsIconic(handle):
        raise ClientError("Открой и разверни окно STALZONE")
    rect = W.RECT()
    if not user.GetWindowRect(handle, ctypes.byref(rect)):
        raise ClientError("Не удалось определить размер игрового окна")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if not (300 <= width <= 7680 and 300 <= height <= 4320):
        raise ClientError("Неожиданный размер игрового окна")
    source = user.GetWindowDC(handle)
    if not source:
        raise ClientError("Окно игры недоступно для чтения")
    dc = gdi.CreateCompatibleDC(source)
    bitmap = gdi.CreateCompatibleBitmap(source, width, height)
    previous = gdi.SelectObject(dc, bitmap)
    try:
        if not user.PrintWindow(handle, dc, 2):
            raise ClientError("Игра не предоставила изображение окна")
        info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, width * height * 4, 0, 0, 0, 0)
        info_buffer = ctypes.create_string_buffer(info)
        pixels = ctypes.create_string_buffer(width * height * 4)
        rows = gdi.GetDIBits(dc, bitmap, 0, height, pixels, info_buffer, 0)
        if rows != height:
            raise ClientError("Получен неполный снимок окна игры")
        return Frame(width, height, pixels.raw)
    finally:
        gdi.SelectObject(dc, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        user.ReleaseDC(handle, source)


def _validate_recognition(result):
    if not isinstance(result, dict) or not isinstance(result.get("text"), str) or not isinstance(result.get("lines"), list):
        raise ClientError("Windows OCR вернул некорректную структуру результата")
    for line in result["lines"]:
        if not isinstance(line, dict) or not isinstance(line.get("text"), str) or not isinstance(line.get("words"), list):
            raise ClientError("Windows OCR вернул некорректную строку")
        for word in line["words"]:
            if not isinstance(word, dict) or not isinstance(word.get("text"), str):
                raise ClientError("Windows OCR вернул некорректное слово")
            if not all(isinstance(word.get(key), (int, float)) and not isinstance(word[key], bool)
                       and math.isfinite(word[key]) for key in ("x", "y", "width", "height")):
                raise ClientError("Windows OCR вернул некорректные координаты")
            if word["width"] <= 0 or word["height"] <= 0 or word["x"] < 0 or word["y"] < 0:
                raise ClientError("Windows OCR вернул недопустимые границы слова")
    return result


def recognize(frame):
    folder = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "Temp" / "opencode"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sztrader-", dir=folder) as temp:
        image = Path(temp) / "window.bmp"
        frame.save_bmp(image)
        script = Path(__file__).with_name("windows_ocr.ps1")
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(script), "-ImagePath", str(image)], capture_output=True,
                encoding="utf-8-sig", errors="replace", timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ClientError("Windows OCR не ответил за 30 секунд") from None
        if result.returncode:
            raise ClientError("Windows OCR недоступен; проверь наличие русского языка распознавания")
        try:
            return _validate_recognition(json.loads(result.stdout))
        except ValueError:
            raise ClientError("Windows OCR вернул неожиданный ответ") from None


def inspect_game():
    frame = capture_game()
    result = recognize(frame)
    result.update(width=frame.width, height=frame.height)
    text = result.get("text", "").casefold()
    result["auction_visible"] = "аукцион" in text and "цен" in text and "выкуп" in text
    result["connection_lost"] = "связь потеряна" in text
    result["displayed_balance"] = extract_balance(text)
    result["ocr_warnings"] = []
    if result["connection_lost"]:
        result["ocr_warnings"].append("Обнаружен текст «Связь потеряна»; это может быть миникарта. Состояние соединения не установлено.")
    result["enhanced_ocr"] = False
    layout = find_auction_layout(result)
    original_rows = parse_auction_rows(result, layout) if layout else []
    unassigned = has_unassigned_prices(result, layout, original_rows)
    enhanced_rows = []
    if layout and result["auction_visible"]:
        left, top = max(0, int(layout.left)), max(0, int(layout.top))
        right, bottom = min(frame.width, int(layout.right)), min(frame.height, int(layout.bottom))
        scale = min(3, 2500 // max(right - left, bottom - top))
        try:
            if scale < 1:
                raise ClientError("Таблица слишком велика для увеличенного OCR")
            enhanced = recognize(frame.crop(left, top, right, bottom).enhance_text(scale))
            enhanced = restore_coordinates(enhanced, left, top, scale)
            enhanced_rows = parse_auction_rows(enhanced, layout)
            unassigned = unassigned or has_unassigned_prices(enhanced, layout, enhanced_rows)
            result["enhanced_ocr"] = True
        except ClientError as error:
            result["ocr_warnings"].append("Увеличенный OCR недоступен: " + str(error))
    result["auction_rows"] = merge_auction_rows(original_rows, enhanced_rows)
    if unassigned:
        result["ocr_warnings"].append("Есть цены, которые не удалось привязать к строке; список может быть неполным")
    if result["auction_visible"] and not result["auction_rows"]:
        result["ocr_warnings"].append("Не удалось надёжно выделить строки таблицы аукциона")
    return result


def extract_balance(text):
    matches = re.findall(r"сч[её]т\s*:\s*([0-9][0-9 \u00a0\u202f]*)\s*руб", text.casefold())
    amounts = {int(re.sub(r"\s", "", amount)) for amount in matches}
    return amounts.pop() if len(amounts) == 1 else None


if __name__ == "__main__":
    print(json.dumps(inspect_game(), ensure_ascii=True, indent=2))
