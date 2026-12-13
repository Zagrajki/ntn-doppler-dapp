"""Shared look of the NTN apps (dApp now, rApp later): dark theme, tiles, series colours."""

BG = "#0b1220"
PANEL = "#111a2e"
BORDER = "#1e2a44"
TEXT = "#e6edf7"
MUTED = "#8a9ab5"
GRID = "#1f2b44"

# one colour per quantity, the same in every chart
C_TRUTH = "#e6edf7"        # injected / true residual
C_MEAS = "#f5a524"         # measured by the dApp
C_CORR = "#22d3ee"         # correction applied in the gNB
C_POST = "#fb7185"         # residual left after the correction
C_DOPPLER = "#60a5fa"
C_ELEV = "#94a3b8"
C_MCS = "#a78bfa"
C_THR = "#34d399"
C_BEFORE = "#f87171"
C_AFTER = "#34d399"

CSS = f"""
body {{ background: {BG}; color: {TEXT}; font-family: 'Inter', 'DejaVu Sans', sans-serif; }}
.panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
.tile {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; min-width: 128px; padding: 8px 12px; }}
.tile-v {{ font-size: 22px; font-weight: 650; line-height: 1.1; }}
.tile-l {{ font-size: 11px; color: {MUTED}; text-transform: uppercase; letter-spacing: .04em; }}
.title {{ font-size: 13px; color: {MUTED}; text-transform: uppercase; letter-spacing: .05em; }}
.badge-live {{ background: #16a34a; color: white; border-radius: 6px; padding: 2px 8px; font-weight: 600; }}
.badge-rec {{ background: #b45309; color: white; border-radius: 6px; padding: 2px 8px; font-weight: 600; }}
"""


def axis(name: str = "", **kw) -> dict:
    a = {"name": name, "nameLocation": "middle", "nameGap": 22, "nameTextStyle": {"color": MUTED},
         "axisLine": {"lineStyle": {"color": BORDER}},
         "axisLabel": {"color": MUTED}, "splitLine": {"lineStyle": {"color": GRID}}}
    a.update(kw)
    return a


def base(title: str = "", **kw) -> dict:
    o = {"backgroundColor": "transparent", "animation": False,
         "textStyle": {"color": TEXT, "fontFamily": "Inter, DejaVu Sans, sans-serif"},
         "grid": {"left": 52, "right": 52, "top": 36, "bottom": 54},
         "tooltip": {"trigger": "axis", "backgroundColor": PANEL, "borderColor": BORDER, "textStyle": {"color": TEXT}},
         "legend": {"bottom": 2, "left": "center", "textStyle": {"color": MUTED, "fontSize": 11}, "itemHeight": 8}}
    if title:
        o["title"] = {"text": title, "left": 8, "top": 4, "textStyle": {"color": MUTED, "fontSize": 12, "fontWeight": 500}}
    o.update(kw)
    return o
