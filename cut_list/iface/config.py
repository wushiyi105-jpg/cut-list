"""产品配置：文案、字段、样例和主题只在这里改。"""

PRODUCT = {
  "name": "Cut List",
  "slug": "cut-list",
  "pkg": "cut_list",
  "cn": "开料清单",
  "kicker": "板材排布与余料",
  "headline": "把一张板，排成能照着锯的图。",
  "deck": "输入板材、板件、锯缝和纹向；按确定性规则排布，超板与放不下的件单独列，导出件号和余料。",
  "action": "生成切割排布",
  "steps": [
    "录入板材与板件",
    "设置锯缝和纹向",
    "导出排布与余料"
  ],
  "fields": [
    {
      "name": "parts",
      "label": "板件（part,w,h,qty,grain）",
      "rows": 8
    },
    {
      "name": "stock",
      "label": "板材（sheet,w,h,qty）",
      "rows": 3
    },
    {
      "name": "kerf",
      "label": "锯缝（毫米）",
      "rows": 1,
      "placeholder": "3"
    }
  ],
  "sample": {
    "parts": "part,w,h,qty,grain\nP1,600,400,2,N\nP2,300,400,4,N\nP3,1200,500,1,Y\nP4,800,300,2,N\nP5,2600,600,1,N\nP6,450,300,3,Y",
    "stock": "sheet,w,h,qty\nS1,2440,1220,2\nS2,1830,915,1",
    "kerf": "3"
  },
  "theme": {
    "bg": "#efe7d6",
    "surface": "#fbf6e9",
    "ink": "#3b2f22",
    "muted": "#78695a",
    "line": "#d4c3a5",
    "accent": "#a14b2a",
    "accent2": "#5c6b45",
    "radius": "4px",
    "font": "system-ui, sans-serif",
    "serif": "Georgia, serif"
  },
  "layout": "board"
}
