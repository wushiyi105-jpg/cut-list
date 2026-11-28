import pytest

from cut_list.domain.layout import DomainError, SheetBin, parse_mm, run, validate_layout
from cut_list.iface.config import PRODUCT


def test_sample_has_expected_layout_and_real_artifact():
    result = run(PRODUCT["sample"])
    layout = result["layout"]
    assert layout["placed"] == 12
    assert layout["unplaced"] == 1
    assert layout["oversize"] == 1
    assert layout["used_sheets"] == 1
    assert result["sheets"][0]["util"] == 82.1
    assert [item["cut_no"] for item in result["sheets"][0]["placements"]] == list(range(1, 13))
    assert result["sections"][0]["rows"]
    header, *rows = result["artifact"]["content"].strip().splitlines()
    assert header == "sheet,part,tag,width_mm,height_mm,x,y,rotated,grain"
    assert any("P5-01" in line and "2600" in line for line in rows)


def test_same_name_rows_get_unique_global_tags():
    result = run({
        "parts": "part,w,h,qty,grain\n同名牌,600,400,2,N\n同名牌,500,300,2,N",
        "stock": "sheet,w,h,qty\nS1,2440,1220,1",
        "kerf": "3",
    })
    tags = [item["tag"] for item in result["sheets"][0]["placements"]]
    assert len(tags) == 4
    assert len(set(tags)) == 4
    assert sorted(tags) == ["同名牌-01", "同名牌-02", "同名牌-03", "同名牌-04"]


def test_shelf_next_row_starts_after_tallest_piece():
    result = run({
        "parts": "part,w,h,qty,grain\n高板,300,600,1,Y\n中板,300,300,1,N\n短板,300,200,1,N",
        "stock": "sheet,w,h,qty\nS1,700,1000,1",
        "kerf": "3",
    })
    placements = {item["tag"]: item for item in result["sheets"][0]["placements"]}
    assert placements["高板-01"]["y"] == 0
    assert placements["中板-01"]["y"] == 0
    assert placements["中板-01"]["x"] == 303
    # 短板放不进第一层的剩余宽度；下一层应让开 600 高的整层，而不是中板的 300。
    assert placements["短板-01"]["y"] == 603


def test_validation_catches_boundary_overlap_kerf_and_grain():
    sheet = SheetBin("S1", 1000, 1000)
    sheet.placements = [
        {"tag": "A", "x": 0, "y": 0, "w": 200, "h": 100, "grain": "Y", "rotated": True},
        {"tag": "B", "x": 950, "y": 0, "w": 100, "h": 100, "grain": "N", "rotated": False},
        {"tag": "C", "x": 201, "y": 0, "w": 100, "h": 100, "grain": "N", "rotated": False},
    ]
    issues = validate_layout([sheet], 3)
    assert any("A 顺纹件被旋转" in item for item in issues)
    assert any("B 越出 S1 边界" in item for item in issues)
    assert any("间距小于锯缝" in item for item in issues)


def test_overlap_is_blocking():
    sheet = SheetBin("S1", 1000, 1000)
    sheet.placements = [
        {"tag": "A", "x": 0, "y": 0, "w": 300, "h": 100, "grain": "N", "rotated": False},
        {"tag": "B", "x": 100, "y": 0, "w": 300, "h": 100, "grain": "N", "rotated": False},
    ]
    assert any("重叠" in item for item in validate_layout([sheet], 3))


def test_units_and_bad_rows_are_explained():
    assert parse_mm("60cm", "mm", "宽") == 600
    assert parse_mm("0.6m", "mm", "宽") == 600
    with pytest.raises(DomainError, match="第 2 行"):
        run({"parts": "part,w,h,qty,grain\nA,600,xx,1,N", "stock": "sheet,w,h,qty\nS,2440,1220,1"})
    with pytest.raises(DomainError, match="纹向只能 Y/N"):
        run({"parts": "part,w,h,qty,grain\nA,600,400,1,Z", "stock": "sheet,w,h,qty\nS,2440,1220,1"})
