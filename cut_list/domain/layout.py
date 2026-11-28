"""矩形板件排布：毫米整数、锯缝、纹向、不等高货架与可复核校验。

纯规则，不导入 Web、数据库或模型 SDK。页面、CLI、CSV 和打印图纸都调用 ``run()``。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from ._base import DomainError, finish, list_section, table_section

UNIT_TO_MM = {"mm": Decimal("1"), "cm": Decimal("10"), "m": Decimal("1000"), "in": Decimal("25.4")}
SIZE_RE = r"(\d+(?:\.\d+)?)\s*(mm|cm|m|in)?"


def parse_mm(value: Any, default_unit: str, field_name: str, allow_zero: bool = False) -> int:
    """把 ``600``、``60cm``、``0.6m`` 统一成整数毫米。"""
    text = str(value or "").strip().lower()
    if not text:
        raise DomainError(f"{field_name} 不能为空")
    import re

    matched = re.fullmatch(SIZE_RE, text)
    if not matched:
        raise DomainError(f"{field_name} 不是可识别的尺寸：{text}（示例 600、600mm、60cm）")
    unit = matched.group(2) or default_unit
    if unit not in UNIT_TO_MM:
        raise DomainError(f"{field_name} 的单位不支持：{unit}")
    try:
        millimetres = Decimal(matched.group(1)) * UNIT_TO_MM[unit]
    except InvalidOperation as exc:
        raise DomainError(f"{field_name} 不是有效数字：{text}") from exc
    rounded = int(millimetres.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if rounded < 0 or (rounded == 0 and not allow_zero):
        raise DomainError(f"{field_name} 必须大于 0：{text}")
    return rounded


def parse_qty(value: Any, field_name: str, maximum: int = 999) -> int:
    text = str(value or "").strip()
    if not text.isdigit():
        raise DomainError(f"{field_name} 必须是正整数：{text or '空'}")
    number = int(text)
    if not 1 <= number <= maximum:
        raise DomainError(f"{field_name} 必须在 1–{maximum}：{text}")
    return number


def parse_rows(text: str, kind: str) -> list[dict[str, str]]:
    """读取板件或板材 CSV，保留行号用于可纠正错误。"""
    raw = str(text or "").strip()
    if not raw:
        raise DomainError("板件清单为空" if kind == "parts" else "板材清单为空")
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames:
        raise DomainError("清单缺少表头")
    names = {(name or "").strip().lower() for name in reader.fieldnames}
    if kind == "parts":
        required = {"part", "w", "h", "qty", "grain"}
    else:
        required = {"sheet", "w", "h", "qty"}
    missing = sorted(required - names)
    if missing:
        raise DomainError(f"清单缺少列：{', '.join(missing)}")
    out: list[dict[str, str]] = []
    for index, row in enumerate(reader, start=2):
        clean = {(key or "").strip().lower(): (value or "").strip() for key, value in row.items()}
        if not any(clean.values()):
            continue
        clean["_line"] = str(index)
        out.append(clean)
    if not out:
        raise DomainError("清单没有数据行")
    return out


@dataclass
class PartSpec:
    name: str
    width_mm: int
    height_mm: int
    qty: int
    grain: str
    line: int
    original_w: str
    original_h: str


@dataclass
class StockSpec:
    name: str
    width_mm: int
    height_mm: int
    qty: int
    line: int


@dataclass
class Shelf:
    y: int
    height: int
    x: int = 0


@dataclass
class SheetBin:
    name: str
    width: int
    height: int
    placements: list[dict[str, Any]] = field(default_factory=list)
    shelves: list[Shelf] = field(default_factory=list)

    @property
    def used_bottom(self) -> int:
        if not self.shelves:
            return 0
        return max(shelf.y + shelf.height for shelf in self.shelves)


def _orientation_options(part: PartSpec) -> list[tuple[int, int, bool]]:
    options = [(part.width_mm, part.height_mm, False)]
    if part.grain == "N" and part.width_mm != part.height_mm:
        options.append((part.height_mm, part.width_mm, True))
    return options


def _try_place(sheet: SheetBin, part: PartSpec, kerf: int, tag: str) -> dict[str, Any] | None:
    for width, height, rotated in _orientation_options(part):
        if width > sheet.width or height > sheet.height:
            continue
        for shelf in sheet.shelves:
            if height <= shelf.height and shelf.x + width <= sheet.width:
                x, y = shelf.x, shelf.y
                shelf.x += width + kerf
                placement = _placement(sheet, part, tag, x, y, width, height, rotated)
                sheet.placements.append(placement)
                return placement
        y = sheet.used_bottom + (kerf if sheet.shelves else 0)
        if y + height <= sheet.height:
            shelf = Shelf(y=y, height=height)
            sheet.shelves.append(shelf)
            shelf.x = width + kerf
            placement = _placement(sheet, part, tag, 0, y, width, height, rotated)
            sheet.placements.append(placement)
            return placement
    return None


def _placement(sheet: SheetBin, part: PartSpec, tag: str, x: int, y: int, width: int, height: int,
               rotated: bool) -> dict[str, Any]:
    return {
        "sheet": sheet.name, "sheet_w": sheet.width, "sheet_h": sheet.height,
        "part": part.name, "tag": tag, "x": x, "y": y, "w": width, "h": height,
        "dims": f"{width}×{height}", "source": f"{part.original_w}×{part.original_h}",
        "rotated": rotated, "grain": part.grain,
    }


def validate_layout(sheets: list[SheetBin], kerf: int) -> list[str]:
    """独立复核边界、重叠、锯缝与纹向；返回可读问题，空表示通过。"""
    issues: list[str] = []
    for sheet in sheets:
        for item in sheet.placements:
            if item["x"] < 0 or item["y"] < 0:
                issues.append(f"{item['tag']} 坐标为负")
            if item["x"] + item["w"] > sheet.width or item["y"] + item["h"] > sheet.height:
                issues.append(f"{item['tag']} 越出 {sheet.name} 边界")
            if item["grain"] == "Y" and item["rotated"]:
                issues.append(f"{item['tag']} 顺纹件被旋转")
        items = sheet.placements
        for index, first in enumerate(items):
            for second in items[index + 1:]:
                if (first["x"] < second["x"] + second["w"] and second["x"] < first["x"] + first["w"]
                        and first["y"] < second["y"] + second["h"] and second["y"] < first["y"] + first["h"]):
                    issues.append(f"{sheet.name}：{first['tag']} 与 {second['tag']} 重叠")
                    continue
                gap_x = max(second["x"] - (first["x"] + first["w"]), first["x"] - (second["x"] + second["w"]))
                gap_y = max(second["y"] - (first["y"] + first["h"]), first["y"] - (second["y"] + second["h"]))
                if gap_x < kerf and gap_y < kerf:
                    issues.append(f"{sheet.name}：{first['tag']} 与 {second['tag']} 间距小于锯缝 {kerf}mm")
    return issues


def run(fields: dict[str, Any]) -> dict[str, Any]:
    part_rows = parse_rows(str(fields.get("parts", "")), "parts")
    stock_rows = parse_rows(str(fields.get("stock", "")), "stock")
    try:
        kerf = parse_mm(fields.get("kerf", "3") or "3", "mm", "锯缝", allow_zero=True)
    except DomainError:
        raise
    if kerf > 100:
        raise DomainError("锯缝不能大于 100mm")

    parts: list[PartSpec] = []
    for row in part_rows:
        name = row.get("part", "").strip()
        if not name:
            raise DomainError(f"第 {row['_line']} 行缺少板件名")
        default_unit = row.get("unit", "").strip().lower() or "mm"
        width = parse_mm(row.get("w"), default_unit, f"第 {row['_line']} 行宽")
        height = parse_mm(row.get("h"), default_unit, f"第 {row['_line']} 行高")
        qty = parse_qty(row.get("qty"), f"第 {row['_line']} 行数量")
        grain = (row.get("grain") or "").upper()
        if grain not in {"Y", "N"}:
            raise DomainError(f"第 {row['_line']} 行纹向只能 Y/N：{grain or '空'}")
        parts.append(PartSpec(name, width, height, qty, grain, int(row["_line"]), str(row.get("w")), str(row.get("h"))))

    stocks: list[StockSpec] = []
    seen_stock: set[str] = set()
    for row in stock_rows:
        name = row.get("sheet", "").strip()
        if not name:
            raise DomainError(f"第 {row['_line']} 行缺少板材名")
        if name in seen_stock:
            raise DomainError(f"板材名重复：{name}，请合并数量")
        seen_stock.add(name)
        default_unit = row.get("unit", "").strip().lower() or "mm"
        width = parse_mm(row.get("w"), default_unit, f"第 {row['_line']} 行板材宽")
        height = parse_mm(row.get("h"), default_unit, f"第 {row['_line']} 行板材高")
        qty = parse_qty(row.get("qty"), f"第 {row['_line']} 行板材数量", maximum=50)
        stocks.append(StockSpec(name, width, height, qty, int(row["_line"])))

    sheets: list[SheetBin] = []
    for stock in stocks:
        for index in range(stock.qty):
            sheets.append(SheetBin(f"{stock.name}-{index + 1}", stock.width_mm, stock.height_mm))

    instances: list[tuple[PartSpec, str]] = []
    name_counts: dict[str, int] = {}
    for part in parts:
        for _ in range(part.qty):
            name_counts[part.name] = name_counts.get(part.name, 0) + 1
            instances.append((part, f"{part.name}-{name_counts[part.name]:02d}"))
    instances.sort(key=lambda pair: (-(pair[0].width_mm * pair[0].height_mm), -max(pair[0].width_mm, pair[0].height_mm),
                                     pair[0].name, pair[0].line, pair[1]))

    unplaced: list[dict[str, Any]] = []
    for part, tag in instances:
        placed = None
        for sheet in sheets:
            placed = _try_place(sheet, part, kerf, tag)
            if placed:
                break
        if placed is None:
            fits_any = any(width <= sheet.width and height <= sheet.height
                           for sheet in sheets for width, height, _ in _orientation_options(part))
            unplaced.append({
                "tag": tag, "part": part.name, "w": part.width_mm, "h": part.height_mm,
                "dims": f"{part.width_mm}×{part.height_mm}", "grain": part.grain,
                "reason": "放不下：余料不足" if fits_any else "超板：任何一张板都放不下",
                "oversize": not fits_any,
            })

    for sheet in sheets:
        ordered = sorted(sheet.placements, key=lambda item: (item["y"], item["x"], item["tag"]))
        for sequence, item in enumerate(ordered, start=1):
            item["cut_no"] = sequence
        sheet.placements = ordered

    issues = validate_layout(sheets, kerf)
    if issues:
        raise DomainError("排布校验未通过：" + "；".join(issues[:3]))

    used_sheets = [sheet for sheet in sheets if sheet.placements]
    used_area = sum(sheet.width * sheet.height for sheet in used_sheets)
    part_area = sum(item["w"] * item["h"] for sheet in sheets for item in sheet.placements)
    waste_area = used_area - part_area
    util = round(part_area / used_area * 100, 1) if used_area else 0.0
    oversize = sum(1 for item in unplaced if item["oversize"])

    sheet_payload = []
    for sheet in sheets:
        if not sheet.placements:
            continue
        area = sheet.width * sheet.height
        used = sum(item["w"] * item["h"] for item in sheet.placements)
        sheet_payload.append({
            "name": sheet.name, "width": sheet.width, "height": sheet.height,
            "placements": sheet.placements, "used_area": used, "waste_area": area - used,
            "util": round(used / area * 100, 1),
        })

    placement_rows = []
    for sheet in sheets:
        for item in sheet.placements:
            placement_rows.append([sheet.name, item["part"], item["tag"], item["w"], item["h"],
                                   item["x"], item["y"], "是" if item["rotated"] else "否", item["grain"]])
    for item in unplaced:
        placement_rows.append(["未排", item["part"], item["tag"], item["w"], item["h"], "", "", "否", item["grain"]])

    checks = [
        "边界：所有已排件都在板材内",
        f"重叠：0 对重叠（逐对复核 {sum(len(s.placements) * (len(s.placements) - 1) // 2 for s in sheets)} 对）",
        f"锯缝：相邻件至少 {kerf}mm",
        f"纹向：{sum(1 for s in sheets for p in s.placements if p['grain'] == 'Y')} 件顺纹件均未旋转",
    ]
    status = "partial" if unplaced else "ok"
    placed_count = sum(len(sheet.placements) for sheet in sheets)
    summary = f"{placed_count} 件已排，{len(unplaced)} 件未排"
    summary += f"（{oversize} 件超板）" if oversize else ""
    summary += f"；占用 {len(used_sheets)} 张板。"

    sections = [
        table_section("板材与件号", ["板材", "板件", "件号", "宽", "高", "X", "Y", "旋转", "纹向"], placement_rows),
        list_section("未排清单", [f"{item['tag']} {item['dims']}mm：{item['reason']}" for item in unplaced] or ["全部排下。"]),
        list_section("校验结果", checks),
    ]
    result = finish(status, f"切割排布 · {sum(len(s.placements) for s in sheets)} 件", summary,
                    [{"label": "板材利用率", "value": f"{util}%"},
                     {"label": "已排件数", "value": str(sum(len(s.placements) for s in sheets))},
                     {"label": "未排", "value": str(len(unplaced)), "tone": "bad" if unplaced else "good"},
                     {"label": "余料", "value": f"{waste_area / 1_000_000:.2f}㎡"}],
                    sections, "切割清单.csv",
                    ["sheet", "part", "tag", "width_mm", "height_mm", "x", "y", "rotated", "grain"], placement_rows)
    result["sheets"] = sheet_payload
    result["unplaced"] = unplaced
    result["checks"] = checks
    result["layout"] = {
        "kerf_mm": kerf, "used_sheets": len(used_sheets), "stock_sheets": len(sheets),
        "part_area_mm2": part_area, "waste_area_mm2": waste_area, "utilization": util,
        "placed": sum(len(s.placements) for s in sheets), "unplaced": len(unplaced),
        "oversize": oversize,
    }
    return result
