"""矩形板件排布：毫米整数、锯缝、纹向与超板。"""
from __future__ import annotations

from typing import Any

from ._base import DomainError, finish, list_section, rows, table_section


def run(fields: dict[str, Any]) -> dict[str, Any]:
    parts = rows(str(fields.get("parts", "")), ("part", "w", "h", "qty", "grain"), "板件")
    stock = rows(str(fields.get("stock", "")), ("sheet", "w", "h", "qty"), "板材")
    try:
        kerf = int(str(fields.get("kerf", "3")).strip() or "3")
    except ValueError:
        raise DomainError("锯缝必须是整数毫米")
    if kerf < 0:
        raise DomainError("锯缝不能为负")
    sheets = []
    for s in stock:
        for n in range(int(s["qty"])):
            sheets.append({"sheet": f"{s['sheet']}-{n + 1}", "w": int(s["w"]), "h": int(s["h"]),
                           "x": 0, "y": 0, "shelf": 0})
    instances = []
    for p in parts:
        if int(p["w"]) <= 0 or int(p["h"]) <= 0:
            raise DomainError(f"板件尺寸必须为正：{p['part']}")
        if p["grain"].upper() not in {"Y", "N"}:
            raise DomainError(f"纹向只能 Y/N：{p['part']}")
        for i in range(int(p["qty"])):
            instances.append({**p, "tag": f"{p['part']}#{i + 1}"})
    placed, unplaced = [], []
    for p in sorted(instances, key=lambda r: max(int(r["w"]), int(r["h"])), reverse=True):
        w, h = int(p["w"]), int(p["h"])
        if p["grain"].upper() == "Y":
            pass
        if w > max(int(s["w"]) for s in sheets) or h > max(int(s["h"]) for s in sheets):
            unplaced.append([p["tag"], w, h, "超板"])
            continue
        done = False
        for s in sheets:
            if w <= s["w"] and s["y"] + h <= s["h"]:
                if s["x"] + w > s["w"]:
                    s["shelf"] += 1
                    s["x"] = 0
                    s["y"] += h + kerf
                if s["x"] + w <= s["w"] and s["y"] + h <= s["h"]:
                    placed.append([s["sheet"], p["tag"], s["x"], s["y"], w, h])
                    s["x"] += w + kerf
                    done = True
                    break
        if not done:
            unplaced.append([p["tag"], w, h, "放不下"])
    used = sum(int(r[4]) * int(r[5]) for r in placed if r[3] == 0 or True)
    total_area = sum(int(s["w"]) * int(s["h"]) for s in sheets)
    util = round(used / total_area * 100, 1) if total_area else 0
    oversize = sum(1 for u in unplaced if u[3] == "超板")
    status = "partial" if unplaced else "ok"
    summary = f"{len(placed)} 件已排，{len(unplaced)} 件未排（{oversize} 件超板）。"
    sections = [
        table_section("排布位置", ["板材", "件号", "X", "Y", "宽", "高"], placed),
        list_section("未排清单", [f"{u[0]} {u[1]}×{u[2]}：{u[3]}" for u in unplaced] or ["全部排下。"]),
    ]
    return finish(status, f"切割排布 · {len(placed)} 件", summary,
                  [{"label": "利用率", "value": f"{util}%"}, {"label": "未排", "value": str(len(unplaced)), "tone": "bad" if unplaced else "good"},
                   {"label": "超板", "value": str(oversize), "tone": "bad" if oversize else "good"}],
                  sections, "切割清单.csv", ["sheet", "part", "x", "y", "w", "h"], placed)
