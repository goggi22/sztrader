from __future__ import annotations

import math
import re
from dataclasses import dataclass


_MONEY = re.compile(r"([0-9ОоOo]+(?:\s+[0-9ОоOo]+)*)\s*(?:руб(?:\.|ль|ля|лей)?|₽)", re.IGNORECASE)
_ZERO_LETTERS = str.maketrans("ОоOo", "0000")


def parse_money(text):
    match = _MONEY.fullmatch(text.strip())
    if not match or not re.search(r"[0-9]", match[1]):
        return None
    groups = match[1].translate(_ZERO_LETTERS).split()
    if len(groups) > 1 and (len(groups[0]) > 3 or any(len(part) != 3 for part in groups[1:])):
        return None
    digits = "".join(groups)
    return int(digits) if len(digits) <= 15 else None


def _words(result):
    words = []
    if not isinstance(result, dict) or not isinstance(result.get("lines"), list):
        return words
    for line in result["lines"]:
        if not isinstance(line, dict) or not isinstance(line.get("words"), list):
            continue
        for word in line["words"]:
            if not isinstance(word, dict):
                continue
            if not isinstance(word.get("text"), str) or not word["text"].strip():
                continue
            if not all(isinstance(word.get(key), (int, float)) and not isinstance(word[key], bool)
                       and math.isfinite(word[key]) for key in ("x", "y", "width", "height")):
                continue
            if word["width"] <= 0 or word["height"] <= 0:
                continue
            words.append(dict(word))
    return words


def _token(word):
    return word["text"].casefold().strip(" /|[]:;.,!▼▾")


def _center(word):
    return word["y"] + word["height"] / 2


@dataclass(frozen=True)
class AuctionLayout:
    left: float
    top: float
    right: float
    bottom: float
    bid_left: float
    buyout_left: float
    header_bottom: float


def find_auction_layout(result):
    words = _words(result)
    candidates = []
    for item in (word for word in words if _token(word) == "предмет"):
        height = item["height"]
        same_line = [word for word in words if abs(_center(word) - _center(item)) <= height * 0.65]
        bids = [word for word in same_line if _token(word) == "ставки" and word["x"] > item["x"]]
        buyouts = [word for word in same_line if _token(word) == "выкупа" and word["x"] > item["x"]]
        for bid in bids:
            for buyout in buyouts:
                if bid["x"] >= buyout["x"]:
                    continue
                bid_prices = [word for word in same_line if _token(word) == "цена"
                              and item["x"] < word["x"] < bid["x"]]
                buyout_prices = [word for word in same_line if _token(word) == "цена"
                                 and bid["x"] < word["x"] < buyout["x"]]
                if not bid_prices or not buyout_prices:
                    continue
                bid_start = max(word["x"] for word in bid_prices)
                buyout_start = max(word["x"] for word in buyout_prices)
                header_bottom = max(word["y"] + word["height"] for word in (item, bid, buyout))
                footers = [word["y"] for word in words if _token(word) in ("счет", "счёт")
                           and word["x"] >= item["x"] and word["y"] > header_bottom]
                candidates.append(AuctionLayout(
                    item["x"] - height * 0.3, item["y"] - height * 0.3,
                    buyout["x"] + buyout["width"] + height * 2,
                    min(footers) if footers else header_bottom + height * 30,
                    bid_start - height * 0.4,
                    (bid["x"] + bid["width"] + buyout_start) / 2,
                    header_bottom,
                ))
    return candidates[0] if len(candidates) == 1 else None


def _read_price(words, left, right, top=None, bottom=None):
    if not words:
        return None, "", False, False
    ordered = sorted(words, key=lambda word: word["x"])
    raw = " ".join(word["text"] for word in ordered)
    if any(word["x"] < left or word["x"] + word["width"] > right
           or (top is not None and word["y"] < top - word["height"] * 0.3)
           or (bottom is not None and word["y"] + word["height"] > bottom + word["height"] * 0.3)
           for word in ordered):
        return None, raw, False, True
    if raw.strip(" -—–−.") == "":
        return None, raw, False, False
    centers = [_center(word) for word in ordered]
    if max(centers) - min(centers) > max(word["height"] for word in ordered) * 0.8:
        return None, raw, False, False
    value = parse_money(raw)
    return value, raw, value is not None and any(letter in raw for letter in "ОоOo"), False


def _has_boundary_prefix(field_words, context, left):
    if not field_words:
        return False
    first = min(field_words, key=lambda word: word["x"])
    for word in context:
        if word["x"] + word["width"] > left or not re.fullmatch(r"[0-9ОоOo]+(?:\s+[0-9ОоOo]+)*", word["text"]):
            continue
        height = max(first["height"], word["height"])
        if (0 <= first["x"] - word["x"] - word["width"] <= height * 3
                and abs(_center(word) - _center(first)) <= height * 0.9):
            return True
    return False


def _price_columns(words, layout, top, bottom):
    def split(boundary):
        bid = [word for word in words if word["x"] < boundary
               and word["x"] + word["width"] > layout.bid_left]
        buyout = [word for word in words if word["x"] < layout.right
                  and word["x"] + word["width"] > boundary]
        return bid, buyout

    boundary = layout.buyout_left
    bid_words, buyout_words = split(boundary)
    crossing = [word for word in buyout_words if word["x"] < boundary]
    if len(crossing) != 1:
        return bid_words, buyout_words, boundary
    first = crossing[0]
    tolerance = min(first["height"] * 0.3, first["width"] * 0.5)
    if first["x"] <= layout.bid_left or boundary - first["x"] > tolerance:
        return bid_words, buyout_words, boundary

    # Reconcile a small header-boundary overlap only for unambiguous fields.
    candidate_bid, candidate_buyout = split(first["x"])
    ordered = sorted(candidate_buyout, key=lambda word: word["x"])
    if len(ordered) > 1:
        following = ordered[1]
        gap = following["x"] - first["x"] - first["width"]
        if not 0 <= gap <= min(first["height"], following["height"]):
            return bid_words, buyout_words, boundary
    buyout, _, _, _ = _read_price(candidate_buyout, first["x"], layout.right, top, bottom)
    bid, raw_bid, _, bid_boundary = _read_price(candidate_bid, layout.bid_left, first["x"], top, bottom)
    if buyout is None or bid_boundary or (bid is None and raw_bid.strip(" -—–−.")):
        return bid_words, buyout_words, boundary
    return candidate_bid, candidate_buyout, first["x"]


def _read_name(words):
    lines = []
    for word in sorted(words, key=_center):
        if not lines or abs(_center(word) - _center(lines[-1][0])) > min(word["height"], lines[-1][0]["height"]) * 0.7:
            lines.append([word])
        else:
            lines[-1].append(word)
    ordered = [word for line in lines for word in sorted(line, key=lambda word: word["x"])]
    raw = " ".join(word["text"] for word in ordered).strip()
    while ordered and ordered[0]["text"] in (",", ";", "|"):
        ordered.pop(0)
    while ordered and ordered[-1]["text"] in (",", ";", "|"):
        ordered.pop()
    return " ".join(word["text"] for word in ordered).strip(), raw


def parse_auction_rows(result, layout=None):
    layout = layout or find_auction_layout(result)
    if layout is None:
        return []
    words = [word for word in _words(result)
             if word["x"] + word["width"] > layout.left and word["x"] < layout.right
             and word["y"] + word["height"] > layout.header_bottom and word["y"] < layout.bottom]
    timers = sorted((word for word in words if word["x"] < layout.bid_left
                     and _token(word).startswith("остал")), key=_center)
    rows = []
    for index, timer in enumerate(timers):
        top = max(layout.header_bottom, timer["y"] - timer["height"] * 2.2)
        if index:
            previous = timers[index - 1]
            top = max(top, previous["y"] + previous["height"])
        bottom = timer["y"]
        if top >= bottom:
            continue
        row_words = [word for word in words if top <= _center(word) < bottom]
        price_context = [word for word in words if word["y"] < bottom and word["y"] + word["height"] > top]
        name_words = [word for word in row_words if layout.left <= word["x"] < layout.bid_left
                      and _center(word) < timer["y"] - timer["height"] * 0.15]
        name, raw_name = _read_name(name_words)
        warnings = []
        if not name or not any(letter.isalpha() for letter in name):
            name = ""
            warnings.append("Название не прочитано")
        bid_words, buyout_words, buyout_left = _price_columns(price_context, layout, top, bottom)
        bid, raw_bid, corrected_bid, bid_boundary = _read_price(bid_words, layout.bid_left, buyout_left, top, bottom)
        buyout, raw_buyout, corrected_buyout, buyout_boundary = _read_price(buyout_words, buyout_left, layout.right, top, bottom)
        if bid is not None and _has_boundary_prefix(bid_words, price_context, layout.bid_left):
            bid = None
            bid_boundary = True
        if buyout is not None and bid is None and _has_boundary_prefix(buyout_words, price_context, buyout_left):
            buyout = None
            buyout_boundary = True
        if bid is None and raw_bid and buyout is not None:
            combined, _, _, _ = _read_price(bid_words + buyout_words, layout.bid_left, layout.right)
            if combined is not None:
                buyout = None
                buyout_boundary = True
        truncated = (".." in name or "…" in name or name.endswith((".", "„"))
                     or name.count("«") != name.count("»")
                     or any(word["x"] + word["width"] >= layout.bid_left - timer["height"] * 0.5
                            for word in name_words))
        if bid_boundary or buyout_boundary:
            warnings.append("Цена пересекает границу колонок/строк или имеет неоднозначный префикс")
        if bid is None and raw_bid and raw_bid.strip(" -—–−."):
            warnings.append("Цена ставки не прочитана")
        if truncated:
            warnings.append("Название обрезано в игровом списке")
        if buyout is None:
            warnings.append("Цена выкупа не прочитана")
        elif buyout == 0:
            buyout = None
            warnings.append("Нулевая цена выкупа требует проверки")
        if corrected_bid or corrected_buyout:
            warnings.append("Буквы О/O заменены на 0 только в денежном поле")
        rows.append({"name": name, "raw_name": raw_name, "bid": bid, "buyout": buyout,
                     "raw_bid": raw_bid, "raw_buyout": raw_buyout,
                     "name_truncated": truncated, "warnings": warnings,
                     "y": _center(timer), "height": timer["height"], "top": top, "bottom": bottom})
    return rows


def has_unassigned_prices(result, layout, rows):
    if layout is None:
        return False
    words = _words(result)
    currency = [word for word in words if layout.bid_left <= word["x"] < layout.right
                and re.search(r"(?:руб(?:\.|ль|ля|лей)?|₽)$", word["text"], re.IGNORECASE)]
    for word in words:
        if not (layout.bid_left <= word["x"] < layout.right
                and layout.header_bottom <= _center(word) < layout.bottom):
            continue
        numeric_fragment = re.fullmatch(r"[0-9ОоOo]+", word["text"]) and any(
            abs(_center(word) - _center(unit)) <= max(word["height"], unit["height"]) * 1.2
            for unit in currency)
        if word in currency or numeric_fragment:
            if not any(row["top"] <= _center(word) < row["bottom"] for row in rows):
                return True
    return False


def restore_coordinates(result, left, top, scale):
    lines = []
    for line in result.get("lines", []):
        words = []
        for word in line.get("words", []):
            words.append(dict(word, x=left + word["x"] / scale, y=top + word["y"] / scale,
                              width=word["width"] / scale, height=word["height"] / scale))
        lines.append(dict(line, words=words))
    return dict(result, lines=lines)


def merge_auction_rows(original, enhanced):
    rows = []
    used = set()
    matches = [[j for j, other in enumerate(enhanced)
                if abs(other["y"] - raw["y"]) <= max(raw["height"], other["height"]) * 0.8]
               for raw in original]
    reverse_matches = [[i for i, candidates in enumerate(matches) if j in candidates]
                       for j in range(len(enhanced))]

    def evidence(source):
        return {field: source[field] for field in ("bid", "buyout", "raw_bid", "raw_buyout")}

    for index, raw in enumerate(original):
        row = dict(raw, raw_name=raw.get("raw_name", raw["name"]), name_alternative="", warnings=list(raw["warnings"]),
                   original_prices=evidence(raw), enhanced_prices=None,
                   price_status={field: "original_only" if raw[field] is not None else "missing" for field in ("bid", "buyout")})
        candidates = matches[index]
        if len(candidates) != 1 or len(reverse_matches[candidates[0]]) != 1:
            row["warnings"].append("Строка не подтверждена вторым проходом OCR")
        else:
            other_index = candidates[0]
            used.add(other_index)
            other = enhanced[other_index]
            row["enhanced_prices"] = evidence(other)
            row["warnings"].extend(other["warnings"])
            row["name_truncated"] = row["name_truncated"] or other["name_truncated"]
            if " ".join(raw["name"].casefold().split()) != " ".join(other["name"].casefold().split()):
                row["name_alternative"] = other["name"]
                row["warnings"].append("Проходы OCR по-разному прочитали название")
            if not raw["name"] and other["name"]:
                row["name"] = other["name"]
                row["warnings"].append("Название прочитано только увеличенным OCR")
            if row["name"]:
                row["warnings"] = [warning for warning in row["warnings"] if warning != "Название не прочитано"]
            for field in ("bid", "buyout"):
                first, second = raw[field], other[field]
                label = "выкупа" if field == "buyout" else "ставки"
                if first is not None and second is not None and first != second:
                    row[field] = None
                    row["price_status"][field] = "conflicting"
                    row["warnings"].append("Проходы OCR по-разному прочитали цену: "
                                           + ("выкуп" if field == "buyout" else "ставка"))
                elif first is None and second is not None:
                    row[field] = second
                    row["price_status"][field] = "enhanced_only"
                    row["warnings"].append(f"Цена {label} прочитана только увеличенным OCR")
                elif first is not None and second is None:
                    row["price_status"][field] = "original_only"
                    row["warnings"].append(f"Цена {label} прочитана только исходным OCR")
                elif first is not None:
                    row["price_status"][field] = "agreed"
            for field, label in (("bid", "ставки"), ("buyout", "выкупа")):
                if row[field] is not None:
                    row["warnings"] = [warning for warning in row["warnings"]
                                       if warning != f"Цена {label} не прочитана"]
        row["warnings"] = list(dict.fromkeys(row["warnings"]))
        rows.append(row)
    for index, other in enumerate(enhanced):
        if index in used:
            continue
        row = dict(other, raw_name="", name_alternative="", warnings=list(other["warnings"]),
                   original_prices=None, enhanced_prices=evidence(other),
                   price_status={field: "enhanced_only" if other[field] is not None else "missing" for field in ("bid", "buyout")})
        row["warnings"].append("Строка найдена только увеличенным OCR")
        rows.append(row)
    return sorted(rows, key=lambda row: row["y"])
