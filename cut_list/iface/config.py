"""产品配置：文案、字段、样例和主题只在这里改。"""
from typing import Any

PRODUCT: dict[str, Any] = {
  "name": "Cut List",
  "slug": "cut-list",
  "pkg": "cut_list",
  "cn": "开料图纸",
  "scope": "local",
  "kicker": "板材排布与件号图纸",
  "headline": "把一张板，排成能照着锯的图。",
  "deck": "录入板件与板材，按锯缝和纹向排布；图纸带件号与尺寸，未排件单独列，打印出来就能进车间。",
  "action": "生成切割排布",
  "steps": [
    "录板件与板材",
    "确认尺寸和纹向",
    "打印件号图纸"
  ],
  "fields": [
    {
      "name": "parts",
      "label": "板件清单",
      "rows": 8,
      "hint": "每行一个规格：part,w,h,qty,grain。尺寸可写 600、600mm、60cm，未写单位按毫米。grain 顺纹填 Y，可旋转填 N。",
      "placeholder": "part,w,h,qty,grain\n侧板,600,400,2,Y\n搁板,800,300,2,N"
    },
    {
      "name": "stock",
      "label": "板材清单",
      "rows": 3,
      "hint": "每行一张板：sheet,w,h,qty。相同板材请合并数量，尺寸同为毫米。",
      "placeholder": "sheet,w,h,qty\nS1,2440,1220,2"
    },
    {
      "name": "kerf",
      "label": "锯缝（毫米）",
      "rows": 1,
      "hint": "相邻件之间至少留出的锯缝；默认 3mm。",
      "placeholder": "3"
    }
  ],
  "sample": {
    "parts": "part,w,h,qty,grain\nP1,600,400,2,N\nP2,300,400,4,N\nP3,1200,500,1,Y\nP4,800,300,2,N\nP5,2600,600,1,N\nP6,450,300,3,Y",
    "stock": "sheet,w,h,qty\nS1,2440,1220,2\nS2,1830,915,1",
    "kerf": "3"
  },
  "ai_sample": "做一组 18mm 多层板柜体：侧板 600×400mm 2块，纹向顺纹；顶底板 300×400mm 4块；背板 1200×500mm 1块，纹向顺纹；搁板 800×300mm 2块；层板托 450×300mm 3块，纹向顺纹；台面 2600×600mm 1块。板材 2440×1220mm 2张、1830×915mm 1张，锯缝 3mm。",
  "theme": {
    "bg": "#ece4d2",
    "surface": "#fbf6e8",
    "ink": "#322a1f",
    "muted": "#746957",
    "line": "#cdbd9e",
    "accent": "#a84322",
    "accent2": "#466348",
    "radius": "2px",
    "font": 'system-ui, -apple-system, "Segoe UI", sans-serif',
    "serif": 'Georgia, "Times New Roman", "Songti SC", serif',
    "mono": '"Cascadia Mono", "SFMono-Regular", Consolas, monospace'
  },
  "layout": "board"
}
