"""Multi-Sheet Architectural Deliverable Builder (v0.7.0) inside ONE single `.dwg`.

Adds studio-grade multi-discipline Paper Space Layout tabs into the SAME master DXF/DWG
document (so Model Space holds organized views spaced 45 m horizontally / 40 m vertically
with zero viewport bleed, and each discipline gets its own calibrated A3/A2/A1 Layout tab):

  - `A-02_CIELO_RASO` : Reflected Ceiling Plan (RCP) with drywall drop, recessed LED cove
                        (`A-LED-PERFIL`), recessed spots (`BLK_SPOT_LED`), `N.F.C.R.` / `N.T.T.`
                        levels, 2-tier dims, and enlarged ceiling detail sections `C-C'` & `D-D'`.
  - `A-03_CARPINTERIA`: Interior millwork/carpentry elevations with `ARCH_DETALLE` dimensions
                        plus a crisp Paper Space `CUADRO DE VANOS` (Doors & Windows schedule).
  - `S-01_SEGURIDAD`  : INDECI Peru Safety & Evacuation plan (`BLK_EXTINTOR`, `BLK_LUZ_EMERG`,
                        `BLK_SALIDA`, `BLK_BOTIQUIN`, `BLK_ZONA_SEGURA`, green evacuation route
                        with directional arrows) + framed `LEYENDA DE SEGURIDAD` panel.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from ezdxf.enums import TextEntityAlignment

from .autocad_client import ARCH_DETAIL_DIMSTYLE_NAME, _wall_rect_poly
from .cad_blocks import classify_furniture_block, place_furniture_2d_block
from .master_sheet import (
    PAPER_SIZES_MM,
    _add_double_dim_chain_horizontal,
    _add_double_dim_chain_vertical,
    _add_solid_poche,
    _add_underlined_view_title,
    _draw_minimalist_section_line,
    _draw_peruvian_studio_membrete,
    _draw_section_or_elevation_in_modelspace,
    pick_architectural_scale,
)

SHEET_ALIASES: dict[str, str] = {
    "ceiling": "A-02",
    "cielo_raso": "A-02",
    "rcp": "A-02",
    "a-02": "A-02",
    "a02": "A-02",
    "carpentry": "A-03",
    "carpinteria": "A-03",
    "elevaciones": "A-03",
    "a-03": "A-03",
    "a03": "A-03",
    "safety": "S-01",
    "seguridad": "S-01",
    "evacuacion": "S-01",
    "s-01": "S-01",
    "s01": "S-01",
}


def normalize_extra_sheets(extra_sheets: list[str] | None) -> list[str]:
    """Normalize sheet selectors like ['ceiling', 'carpentry', 'safety'] -> ['A-02', 'A-03', 'S-01']."""
    if not extra_sheets:
        return []
    out: list[str] = []
    for raw in extra_sheets:
        key = SHEET_ALIASES.get(str(raw).strip().lower())
        if key and key not in out:
            out.append(key)
    return out


def _draw_walls_shell_at_offset(
    msp: Any,
    plan_data: dict[str, Any],
    ox: float,
    oy: float,
    include_door_swings: bool = False,
) -> tuple[float, float, float, float, list[dict[str, Any]]]:
    """Draw SOLID BLACK perimeter walls at `(ox, oy)` and return `(min_x, min_y, max_x, max_y, door_points)`."""
    walls = plan_data.get("walls") or []
    overall = plan_data.get("overall_bounds_2d") or {"min_x": 0.0, "min_y": 0.0, "max_x": 4.0, "max_y": 3.5}
    min_x = ox + float(overall["min_x"])
    min_y = oy + float(overall["min_y"])
    max_x = ox + float(overall["max_x"])
    max_y = oy + float(overall["max_y"])
    doors: list[dict[str, Any]] = []

    for w in walls:
        x1, y1, x2, y2 = w.get("x1"), w.get("y1"), w.get("x2"), w.get("y2")
        thickness = float(w.get("thickness") or 0.15)
        half_t = thickness / 2.0
        if None in (x1, y1, x2, y2):
            continue
        x1, y1, x2, y2 = ox + float(x1), oy + float(y1), ox + float(x2), oy + float(y2)
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1e-4:
            continue
        ux, uy = dx / length, dy / length
        nx, ny = -uy, ux

        openings = sorted(w.get("openings") or [], key=lambda o: float(o.get("offset_m", 0.0)))
        cursor = 0.0
        for op in openings:
            o_start = max(cursor, float(op.get("offset_m", 0.0)))
            o_end = min(length, o_start + float(op.get("width_m", 0.9)))
            if o_start - cursor > 0.01:
                poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, cursor, o_start, half_t)
                msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
                _add_solid_poche(msp, poly)
            o_kind = str(op.get("kind", "door")).lower()
            o_mid = (o_start + o_end) / 2.0
            o_width = max(0.05, o_end - o_start)
            if o_kind == "window":
                w_poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, o_start, o_end, half_t)
                msp.add_lwpolyline(w_poly, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
            else:
                doors.append(
                    {
                        "x": x1 + ux * o_mid,
                        "y": y1 + uy * o_mid,
                        "nx": nx,
                        "ny": ny,
                        "width_m": o_width,
                        "height_m": float(op.get("height_m", 2.10)),
                    }
                )
                if include_door_swings:
                    hinge = (x1 + ux * o_start + nx * half_t, y1 + uy * o_start + ny * half_t)
                    leaf_tip = (hinge[0] + nx * o_width, hinge[1] + ny * o_width)
                    msp.add_line(hinge, leaf_tip, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
                    start_ang = math.degrees(math.atan2(uy, ux))
                    msp.add_arc(
                        center=hinge,
                        radius=o_width,
                        start_angle=start_ang,
                        end_angle=start_ang + 90.0,
                        dxfattribs={"layer": "A-PUERTAS-VENTANAS"},
                    )
            cursor = max(cursor, o_end)
        if length - cursor > 0.01:
            poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, cursor, length, half_t)
            msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
            _add_solid_poche(msp, poly)

    return min_x, min_y, max_x, max_y, doors


def _setup_paper_sheet(
    doc: Any,
    layout_name: str,
    paper_size: str,
    include_title_block: bool,
    project_name: str,
    sheet_title: str,
    sheet_code: str,
    owner: str,
    address: str,
    designer: str,
    drafter: str,
    scale_summary: str,
) -> tuple[Any, float, float, float, float, float]:
    """Create/fetch a Paper Space Layout tab and optionally draw the Peruvian Membrete.
    Returns `(psp, bx0, draw_y0, bx1, by1, usable_w)`.
    """
    pw, ph = PAPER_SIZES_MM.get(paper_size.upper(), PAPER_SIZES_MM["A3"])
    psp = doc.layouts.get(layout_name) if layout_name in doc.layouts.names() else doc.layouts.new(layout_name)
    psp.page_setup(size=(pw, ph), margins=(10.0, 10.0, 10.0, 10.0), units="mm")

    m = 10.0
    bx0, by0, bx1, by1 = m, m, pw - m, ph - m
    usable_w = bx1 - bx0
    membrete_h = (32.0 if ph <= 320.0 else 38.0) if include_title_block else 0.0
    draw_y0 = by0 + (membrete_h + 4.0 if include_title_block else 0.0)

    if include_title_block:
        mb_w = min(usable_w, 175.0 if pw <= 450.0 else 205.0)
        today_str = date.today().strftime("%d - %m - %y")
        _draw_peruvian_studio_membrete(
            psp=psp,
            x0=bx1 - mb_w,
            y0=by0,
            width=mb_w,
            height=membrete_h,
            project_name=project_name,
            address=address,
            owner=owner,
            designer=designer,
            drafter=drafter,
            scale_text=scale_summary,
            date_str=today_str,
            sheet_title=sheet_title,
            sheet_code=sheet_code,
        )

    return psp, bx0, draw_y0, bx1, by1, usable_w


# =============================================================================
# SHEET A-02: PLANTA DE CIELO RASO E ILUMINACION + CORTES DE DETALLE C-C' / D-D'
# =============================================================================


def _draw_ceiling_detail_section(
    msp: Any,
    origin_x: float,
    origin_y: float,
    span_m: float,
    slab_h_m: float,
    drop_h_m: float,
    coffer_inset_m: float,
    cove_depth_m: float,
    title: str,
) -> dict[str, Any]:
    """Draw an architectural drywall ceiling & LED cove detail section (C-C' / D-D') in Model Space."""
    wall_t = 0.15
    slab_t = 0.15
    x0, x1 = origin_x, origin_x + span_m
    y_slab_bot = origin_y + slab_h_m
    y_slab_top = y_slab_bot + slab_t
    y_drop = origin_y + drop_h_m
    y_floor = origin_y

    # Structural roof slab + side walls (SOLID BLACK poché)
    slab_poly = [(x0, y_slab_bot), (x1, y_slab_bot), (x1, y_slab_top), (x0, y_slab_top), (x0, y_slab_bot)]
    msp.add_lwpolyline(slab_poly, dxfattribs={"layer": "A-MUROS"})
    _add_solid_poche(msp, slab_poly)

    # Top upper stub of structural walls (showing 1.10 m down from slab for clean ceiling detail focus)
    stub_bot = max(y_floor, y_drop - 0.90)
    for wx0, wx1 in ((x0, x0 + wall_t), (x1 - wall_t, x1)):
        wp = [(wx0, stub_bot), (wx1, stub_bot), (wx1, y_slab_bot), (wx0, y_slab_bot), (wx0, stub_bot)]
        msp.add_lwpolyline(wp, dxfattribs={"layer": "A-MUROS"})
        _add_solid_poche(msp, wp)

    # Drywall false ceiling center soffit with perimeter recessed LED cove pockets
    in_x0 = x0 + wall_t + coffer_inset_m
    in_x1 = x1 - wall_t - coffer_inset_m
    if in_x1 - in_x0 > 0.60:
        cove_h = max(0.06, min(0.14, slab_h_m - drop_h_m - 0.04))
        cove_lip_y = y_drop + 0.04
        # Central suspended drywall panel (12.7mm double-line visual thickness 0.03m)
        msp.add_lwpolyline(
            [
                (in_x0, y_slab_bot),
                (in_x0, y_drop),
                (in_x1, y_drop),
                (in_x1, y_slab_bot),
            ],
            dxfattribs={"layer": "A-CIELO-RASO"},
        )
        # Perimeter cove tray + LED strip marks
        lip_w = min(cove_depth_m, max(0.08, coffer_inset_m * 0.45))
        # Left cove lip & LED strip
        msp.add_lwpolyline(
            [(in_x0 - lip_w, cove_lip_y), (in_x0 - lip_w, y_drop), (in_x0, y_drop)],
            dxfattribs={"layer": "A-CIELO-RASO"},
        )
        msp.add_line((in_x0 - lip_w * 0.65, y_drop + 0.025), (in_x0 - 0.02, y_drop + 0.025), dxfattribs={"layer": "A-LED-PERFIL"})
        # Right cove lip & LED strip
        msp.add_lwpolyline(
            [(in_x1 + lip_w, cove_lip_y), (in_x1 + lip_w, y_drop), (in_x1, y_drop)],
            dxfattribs={"layer": "A-CIELO-RASO"},
        )
        msp.add_line((in_x1 + 0.02, y_drop + 0.025), (in_x1 + lip_w * 0.65, y_drop + 0.025), dxfattribs={"layer": "A-LED-PERFIL"})
        # Suspension hanger rods inside plenum
        n_rods = max(2, int((in_x1 - in_x0) / 1.1))
        for i in range(1, n_rods):
            rx = in_x0 + (in_x1 - in_x0) * i / n_rods
            msp.add_line((rx, y_drop), (rx, y_slab_bot), dxfattribs={"layer": "A-EJES"})
        # Recessed downlight fixtures along soffit
        for frac in (0.28, 0.72):
            lx = in_x0 + (in_x1 - in_x0) * frac
            msp.add_lwpolyline(
                [(lx - 0.06, y_drop), (lx + 0.06, y_drop), (lx + 0.05, y_drop + 0.04), (lx - 0.05, y_drop + 0.04), (lx - 0.06, y_drop)],
                dxfattribs={"layer": "A-ILUMINACION"},
            )
    else:
        msp.add_line((x0 + wall_t, y_drop), (x1 - wall_t, y_drop), dxfattribs={"layer": "A-CIELO-RASO"})

    # Clean elevation notes (spaced cleanly below the soffit so zero overlap)
    cx = (x0 + x1) / 2.0
    t1 = msp.add_text(f"FALSO CIELO RASO DRYWALL 12.7mm (N.F.C.R. +{drop_h_m:.2f})", height=0.065, dxfattribs={"layer": "A-TEXTO"})
    t1.set_placement((cx, y_drop - 0.20), align=TextEntityAlignment.MIDDLE_CENTER)
    t2 = msp.add_text(f"FOSEADO PERIMETRAL LUZ INDIRECTA LED 3000K  |  LOSA N.T.T. +{slab_h_m:.2f}", height=0.052, dxfattribs={"layer": "A-COTAS"})
    t2.set_placement((cx, y_drop - 0.34), align=TextEntityAlignment.MIDDLE_CENTER)

    # 2-tier vertical detail dimensions on left & right + horizontal span on top
    v_breaks = [stub_bot, y_drop, y_slab_bot, y_slab_top]
    _add_double_dim_chain_vertical(msp, v_breaks, x0, inner_offset=0.28, outer_offset=0.58)
    _add_double_dim_chain_vertical(msp, v_breaks, x1, inner_offset=-0.28, outer_offset=-0.58)
    _add_double_dim_chain_horizontal(msp, [x0, in_x0, in_x1, x1] if in_x1 > in_x0 else [x0, x1], y_slab_top, inner_offset=0.26, outer_offset=0.54)

    full_min_x = x0 - 0.85
    full_max_x = x1 + 0.85
    full_min_y = stub_bot - 0.25
    full_max_y = y_slab_top + 0.80
    return {
        "name": title,
        "kind": "ceiling_section",
        "min_x": round(full_min_x, 3),
        "min_y": round(full_min_y, 3),
        "max_x": round(full_max_x, 3),
        "max_y": round(full_max_y, 3),
        "center": (round((full_min_x + full_max_x) / 2.0, 3), round((full_min_y + full_max_y) / 2.0, 3)),
        "width_m": round(full_max_x - full_min_x, 3),
        "height_m": round(full_max_y - full_min_y, 3),
    }


def add_ceiling_rcp_sheet(
    doc: Any,
    plan_data: dict[str, Any],
    project_name: str,
    paper_size: str = "A3",
    preferred_scale: int = 50,
    include_title_block: bool = True,
    owner: str = "",
    address: str = "",
    designer: str = "",
    drafter: str = "",
    ceiling_spec: dict[str, Any] | None = None,
    row_y: float = -40.0,
) -> dict[str, Any]:
    """Add `A-02_CIELO_RASO` (RCP Plan + Ceiling Detail Sections C-C' & D-D') to the SAME DXF document."""
    msp = doc.modelspace()
    spec = ceiling_spec or {}
    slab_h = float(spec.get("slab_height_m", 2.65))
    drop_h = float(spec.get("drop_height_m", 2.45))
    coffer_inset = float(spec.get("coffer_inset_m", 0.45))
    cove_depth = float(spec.get("cove_depth_m", 0.14))

    min_x, min_y, max_x, max_y, _ = _draw_walls_shell_at_offset(msp, plan_data, ox=0.0, oy=row_y, include_door_swings=False)
    room_w = max(1.0, max_x - min_x)
    room_d = max(1.0, max_y - min_y)

    # Drywall ceiling coffer + indirect LED perimeter
    ix0 = min_x + 0.15 + coffer_inset
    ix1 = max_x - 0.15 - coffer_inset
    iy0 = min_y + 0.15 + coffer_inset
    iy1 = max_y - 0.15 - coffer_inset

    lights_placed = 0
    if ix1 - ix0 > 0.6 and iy1 - iy0 > 0.6:
        msp.add_lwpolyline([(ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1), (ix0, iy0)], dxfattribs={"layer": "A-CIELO-RASO"})
        led_off = 0.08
        msp.add_lwpolyline(
            [
                (ix0 - led_off, iy0 - led_off),
                (ix1 + led_off, iy0 - led_off),
                (ix1 + led_off, iy1 + led_off),
                (ix0 - led_off, iy1 + led_off),
                (ix0 - led_off, iy0 - led_off),
            ],
            dxfattribs={"layer": "A-LED-PERFIL"},
        )
        # Balanced recessed LED downlight grid (auto 2x2 or 3x2 depending on room span)
        cols = int(spec.get("spot_cols", 3 if room_w >= 4.2 else 2))
        rows = int(spec.get("spot_rows", 2 if room_d >= 2.8 else 1))
        for r in range(rows):
            ly = iy0 + (iy1 - iy0) * (r + 0.5) / rows
            for c in range(cols):
                lx = ix0 + (ix1 - ix0) * (c + 0.5) / cols
                msp.add_blockref(
                    "BLK_SPOT_LED",
                    insert=(lx, ly),
                    dxfattribs={"layer": "A-ILUMINACION", "xscale": 0.20, "yscale": 0.20, "zscale": 1.0},
                )
                lights_placed += 1
        # Center pendant/panel light
        msp.add_blockref(
            "BLK_PANEL_LED",
            insert=((ix0 + ix1) / 2.0, (iy0 + iy1) / 2.0),
            dxfattribs={"layer": "A-ILUMINACION", "xscale": 0.42, "yscale": 0.42, "zscale": 1.0},
        )
        lights_placed += 1

    # Ceiling level annotations (cleanly offset from section cut lines)
    mid_x = (min_x + max_x) / 2.0
    mid_y = (min_y + max_y) / 2.0
    t_nfcr = msp.add_text(f"N.F.C.R. +{drop_h:.2f}", height=0.095, dxfattribs={"layer": "A-TEXTO"})
    t_nfcr.set_placement((mid_x, mid_y + 0.42), align=TextEntityAlignment.MIDDLE_CENTER)
    t_ntt = msp.add_text(f"FOSEADO PERIMETRAL LED  |  N.T.T. +{slab_h:.2f}", height=0.052, dxfattribs={"layer": "A-COTAS"})
    t_ntt.set_placement((mid_x, mid_y + 0.28), align=TextEntityAlignment.MIDDLE_CENTER)

    # Ceiling detail section cut lines C-C' (horizontal) & D-D' (vertical)
    rcp_sections = [
        {"label": "C-C'", "orientation": "horizontal", "look_direction": "north", "cut_coord_m": mid_y - 0.15},
        {"label": "D-D'", "orientation": "vertical", "look_direction": "east", "cut_coord_m": mid_x + 0.20},
    ]
    for sec in rcp_sections:
        _draw_minimalist_section_line(msp, min_x, min_y, max_x, max_y, sec)

    # 2-tier exterior dimension chains including coffer inset breaks
    h_breaks = [min_x, ix0, ix1, max_x] if ix1 > ix0 else [min_x, max_x]
    v_breaks = [min_y, iy0, iy1, max_y] if iy1 > iy0 else [min_y, max_y]
    _add_double_dim_chain_horizontal(msp, h_breaks, max_y, inner_offset=0.32, outer_offset=0.64)
    _add_double_dim_chain_horizontal(msp, h_breaks, min_y, inner_offset=-0.32, outer_offset=-0.64)
    _add_double_dim_chain_vertical(msp, v_breaks, min_x, inner_offset=0.32, outer_offset=0.64)
    _add_double_dim_chain_vertical(msp, v_breaks, max_x, inner_offset=-0.32, outer_offset=-0.64)

    rcp_box = {
        "name": f"{project_name} - PLANTA CIELO RASO",
        "kind": "rcp_plan",
        "min_x": round(min_x - 1.25, 3),
        "min_y": round(min_y - 1.25, 3),
        "max_x": round(max_x + 1.25, 3),
        "max_y": round(max_y + 1.25, 3),
        "center": (round((min_x + max_x) / 2.0, 3), round((min_y + max_y) / 2.0, 3)),
        "width_m": round(room_w + 2.50, 3),
        "height_m": round(room_d + 2.50, 3),
    }

    sec_c = _draw_ceiling_detail_section(
        msp, origin_x=rcp_box["max_x"] + 45.0, origin_y=row_y, span_m=room_w,
        slab_h_m=slab_h, drop_h_m=drop_h, coffer_inset_m=coffer_inset, cove_depth_m=cove_depth,
        title=f"{project_name} - CORTE TECHO C-C'",
    )
    sec_d = _draw_ceiling_detail_section(
        msp, origin_x=sec_c["max_x"] + 45.0, origin_y=row_y, span_m=room_d,
        slab_h_m=slab_h, drop_h_m=drop_h, coffer_inset_m=coffer_inset, cove_depth_m=cove_depth,
        title=f"{project_name} - CORTE TECHO D-D'",
    )

    layout_name = "A-02_CIELO_RASO"
    psp, bx0, draw_y0, bx1, by1, usable_w = _setup_paper_sheet(
        doc, layout_name, paper_size, include_title_block,
        project_name=project_name, sheet_title="CIELO RASO E ILUMINACION", sheet_code="A-02",
        owner=owner, address=address, designer=designer, drafter=drafter, scale_summary="Indicada",
    )

    draw_h = by1 - draw_y0
    top_h = round(draw_h * 0.56, 2)
    bot_h = round(draw_h - top_h, 2)
    top_y0 = draw_y0 + bot_h
    title_band = 13.0
    vps: list[dict[str, Any]] = []

    # Top framed cell: RCP Plan
    psp.add_lwpolyline([(bx0, top_y0), (bx1, top_y0), (bx1, by1), (bx0, by1), (bx0, top_y0)], dxfattribs={"layer": "A-DETALLES"})
    p_w, p_h = usable_w - 8.0, top_h - title_band - 4.0
    p_sc = pick_architectural_scale(rcp_box["width_m"], rcp_box["height_m"], p_w, p_h, preferred_scale=preferred_scale)
    vp_rcp = psp.add_viewport(
        center=((bx0 + bx1) / 2.0, top_y0 + title_band + p_h / 2.0),
        size=(p_w, p_h),
        view_center_point=rcp_box["center"],
        view_height=round(p_h * p_sc / 1000.0, 4),
        dxfattribs={"layer": "A-VIEWPORTS"},
    )
    vp_rcp.dxf.status = 2
    vp_rcp.dxf.flags = 16384
    psp.add_blockref("BLK_NORTE", insert=(bx0 + 11.0, by1 - 12.0), dxfattribs={"layer": "A-DETALLES", "xscale": 11.0, "yscale": 11.0, "zscale": 1.0})
    _add_underlined_view_title(psp, bx1 - 8.0, top_y0 + 5.5, rcp_box["name"], f"ESC 1/{p_sc}", 3.0, 1.9, min(95.0, usable_w * 0.35))
    vps.append({"view": rcp_box["name"], "scale": f"1/{p_sc}"})

    # Bottom framed cells: Ceiling Detail Sections C-C' and D-D' (prefer 1/25 enlarged detail)
    col_w = usable_w / 2.0
    for idx, sbox in enumerate((sec_c, sec_d)):
        cx0 = bx0 + idx * col_w
        cx1 = cx0 + col_w
        psp.add_lwpolyline([(cx0, draw_y0), (cx1, draw_y0), (cx1, top_y0), (cx0, top_y0), (cx0, draw_y0)], dxfattribs={"layer": "A-DETALLES"})
        vw, vh = col_w - 6.0, bot_h - title_band - 4.0
        sc = pick_architectural_scale(sbox["width_m"], sbox["height_m"], vw, vh, preferred_scale=25)
        vp = psp.add_viewport(
            center=((cx0 + cx1) / 2.0, draw_y0 + title_band + vh / 2.0),
            size=(vw, vh),
            view_center_point=sbox["center"],
            view_height=round(vh * sc / 1000.0, 4),
            dxfattribs={"layer": "A-VIEWPORTS"},
        )
        vp.dxf.status = 3 + idx
        vp.dxf.flags = 16384
        _add_underlined_view_title(psp, cx1 - 6.0, draw_y0 + 5.2, sbox["name"], f"ESC 1/{sc}", 2.6, 1.7, min(75.0, col_w * 0.55))
        vps.append({"view": sbox["name"], "scale": f"1/{sc}"})

    return {"layout_name": layout_name, "sheet_code": "A-02", "lights_placed": lights_placed, "viewports": vps}


# =============================================================================
# SHEET A-03: CARPINTERIA (ELEVACIONES INTERIORES) + CUADRO DE VANOS
# =============================================================================


def _synthesize_carpentry_elevation(
    msp: Any,
    plan_data: dict[str, Any],
    origin_x: float,
    origin_y: float,
    wall_height_m: float,
    title: str,
) -> dict[str, Any]:
    """Build a crisp interior carpentry elevation directly from plan_data when no SketchUp elevations were passed."""
    overall = plan_data.get("overall_bounds_2d") or {"min_x": 0.0, "min_y": 0.0, "max_x": 4.0, "max_y": 3.5}
    span = max(2.0, float(overall["max_x"]) - float(overall["min_x"]))
    x0, x1 = origin_x, origin_x + span
    y0, y1 = origin_y, origin_y + wall_height_m

    # Structural floor + ceiling + side cut walls
    for poly in (
        [(x0, y0 - 0.15), (x1, y0 - 0.15), (x1, y0), (x0, y0), (x0, y0 - 0.15)],
        [(x0, y1), (x1, y1), (x1, y1 + 0.15), (x0, y1 + 0.15), (x0, y1)],
        [(x0, y0), (x0 + 0.15, y0), (x0 + 0.15, y1), (x0, y1), (x0, y0)],
        [(x1 - 0.15, y0), (x1, y0), (x1, y1), (x1 - 0.15, y1), (x1 - 0.15, y0)],
    ):
        msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
        _add_solid_poche(msp, poly)

    # Project carpentry/furniture items onto elevation with ARCH_DETALLE internal dims
    items = plan_data.get("furniture") or []
    h_breaks = [x0, x1]
    v_breaks = [y0 - 0.15, y0, y1]
    for it in items:
        bb = it.get("bbox_2d") or {}
        if not all(k in bb for k in ("min_x", "max_x")):
            continue
        ix0 = origin_x + float(bb["min_x"]) - float(overall["min_x"])
        ix1 = origin_x + float(bb["max_x"]) - float(overall["min_x"])
        if ix1 - ix0 < 0.25:
            continue
        name_up = str(it.get("name", "")).upper()
        tag_up = str(it.get("tag", "")).upper()
        is_carp = any(k in f"{name_up} {tag_up}" for k in ("CARPINT", "TV", "LIBRERO", "CLOSET", "EMPOTR", "ESCRITORIO", "COCINA"))
        h_est = float(it.get("height_m") or (2.10 if ("LIBRERO" in name_up or "CLOSET" in name_up) else (0.75 if "ESCRITORIO" in name_up else 0.65)))
        h_est = min(wall_height_m - 0.10, max(0.35, h_est))
        lyr = "A-CARPINTERIA" if is_carp else "A-MOBILIARIO"
        msp.add_lwpolyline([(ix0, y0), (ix1, y0), (ix1, y0 + h_est), (ix0, y0 + h_est), (ix0, y0)], dxfattribs={"layer": lyr})
        if is_carp:
            # Draw internal carpentry module divisions (shelves / doors)
            n_mod = max(2, min(5, int(round((ix1 - ix0) / 0.60))))
            for m_i in range(1, n_mod):
                mx = ix0 + (ix1 - ix0) * m_i / n_mod
                msp.add_line((mx, y0), (mx, y0 + h_est), dxfattribs={"layer": "A-CARPINTERIA"})
            d = msp.add_aligned_dim(
                p1=(ix0, y0 + h_est),
                p2=(ix1, y0 + h_est),
                distance=0.20,
                dimstyle=ARCH_DETAIL_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS-DET"},
            )
            d.render()
            h_breaks.extend([ix0, ix1])
            v_breaks.append(y0 + h_est)

    _add_double_dim_chain_vertical(msp, v_breaks, x0, inner_offset=0.30, outer_offset=0.62)
    _add_double_dim_chain_vertical(msp, v_breaks, x1, inner_offset=-0.30, outer_offset=-0.62)
    _add_double_dim_chain_horizontal(msp, h_breaks, y1 + 0.15, inner_offset=0.28, outer_offset=0.58)

    full_min_x, full_max_x = x0 - 0.95, x1 + 0.95
    full_min_y, full_max_y = y0 - 0.45, y1 + 0.90
    return {
        "name": title,
        "kind": "carpentry_elevation",
        "min_x": round(full_min_x, 3),
        "min_y": round(full_min_y, 3),
        "max_x": round(full_max_x, 3),
        "max_y": round(full_max_y, 3),
        "center": (round((full_min_x + full_max_x) / 2.0, 3), round((full_min_y + full_max_y) / 2.0, 3)),
        "width_m": round(full_max_x - full_min_x, 3),
        "height_m": round(full_max_y - full_min_y, 3),
    }


def _draw_openings_schedule_in_paperspace(
    psp: Any,
    plan_data: dict[str, Any],
    x0: float,
    y0: float,
    width: float,
    height: float,
) -> int:
    """Draw a crisp Peruvian architectural CUADRO DE VANOS table natively in Paper Space (mm)."""
    rows: list[tuple[str, str, str, str, str, str]] = []
    p_idx, v_idx = 1, 1
    for w in plan_data.get("walls") or []:
        for op in w.get("openings") or []:
            kind = str(op.get("kind", "door")).lower()
            w_m = float(op.get("width_m", 0.90))
            if kind == "window":
                h_m = float(op.get("height_m", 1.20))
                sill = float(op.get("sill_m", 0.90))
                rows.append((f"V-{v_idx:02d}", "VENTANA", f"{w_m:.2f}", f"{h_m:.2f}", f"{sill:.2f}", "01"))
                v_idx += 1
            else:
                h_m = float(op.get("height_m", 2.10))
                rows.append((f"P-{p_idx:02d}", "PUERTA", f"{w_m:.2f}", f"{h_m:.2f}", "0.00", "01"))
                p_idx += 1
    if not rows:
        rows.append(("P-01", "PUERTA (REF)", "0.90", "2.10", "0.00", "01"))

    x1 = x0 + width
    y1 = y0 + height

    # Header bar
    hdr_h = 8.0
    sub_h = 6.5
    row_h = 6.5
    max_rows = max(1, int((height - hdr_h - sub_h) / row_h))
    shown = rows[:max_rows]
    actual_h = hdr_h + sub_h + len(shown) * row_h
    table_y0 = y1 - actual_h

    psp.add_lwpolyline([(x0, table_y0), (x1, table_y0), (x1, y1), (x0, y1), (x0, table_y0)], dxfattribs={"layer": "A-DETALLES"})
    t_title = psp.add_text("CUADRO DE VANOS (PUERTAS Y VENTANAS)", height=2.6, dxfattribs={"layer": "A-TEXTO"})
    t_title.set_placement(((x0 + x1) / 2.0, y1 - hdr_h / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)
    psp.add_line((x0, y1 - hdr_h), (x1, y1 - hdr_h), dxfattribs={"layer": "A-DETALLES"})

    cols = [("COD.", 0.13), ("TIPO", 0.25), ("ANCHO (m)", 0.16), ("ALTO (m)", 0.16), ("ALF. (m)", 0.16), ("CANT.", 0.14)]
    col_xs = [x0]
    for _, frac in cols:
        col_xs.append(col_xs[-1] + width * frac)

    cur_y = y1 - hdr_h
    psp.add_line((x0, cur_y - sub_h), (x1, cur_y - sub_h), dxfattribs={"layer": "A-DETALLES"})
    for idx, (lbl, _) in enumerate(cols):
        cx = (col_xs[idx] + col_xs[idx + 1]) / 2.0
        t = psp.add_text(lbl, height=1.8, dxfattribs={"layer": "A-TEXTO"})
        t.set_placement((cx, cur_y - sub_h / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

    cur_y -= sub_h
    for r_vals in shown:
        next_y = cur_y - row_h
        psp.add_line((x0, next_y), (x1, next_y), dxfattribs={"layer": "A-COTAS"})
        for idx, val in enumerate(r_vals):
            cx = (col_xs[idx] + col_xs[idx + 1]) / 2.0
            t = psp.add_text(val, height=1.75, dxfattribs={"layer": "A-TEXTO"})
            t.set_placement((cx, (cur_y + next_y) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)
        cur_y = next_y

    # Vertical column dividers
    for vx in col_xs[1:-1]:
        psp.add_line((vx, table_y0), (vx, y1 - hdr_h), dxfattribs={"layer": "A-COTAS"})

    return len(shown)


def add_carpentry_sheet(
    doc: Any,
    plan_data: dict[str, Any],
    elevations: list[dict[str, Any]],
    project_name: str,
    paper_size: str = "A3",
    preferred_scale: int = 25,
    include_title_block: bool = True,
    owner: str = "",
    address: str = "",
    designer: str = "",
    drafter: str = "",
    row_y: float = -80.0,
) -> dict[str, Any]:
    """Add `A-03_CARPINTERIA` (Interior Carpentry Elevations + Cuadro de Vanos) to the SAME DXF document."""
    msp = doc.modelspace()
    elev_boxes: list[dict[str, Any]] = []
    cursor_x = 0.0

    if elevations:
        for ev in elevations[:3]:
            direction = str(ev.get("direction", "north")).upper()
            title = ev.get("title") or f"{project_name} - CARPINTERIA MURO {direction}"
            box = _draw_section_or_elevation_in_modelspace(msp, ev, origin_x=cursor_x, origin_y=row_y, title=title, is_section=False)
            elev_boxes.append(box)
            cursor_x = box["max_x"] + 45.0
    else:
        box = _synthesize_carpentry_elevation(
            msp, plan_data, origin_x=0.0, origin_y=row_y, wall_height_m=2.60,
            title=f"{project_name} - ELEVACION CARPINTERIA INTERIOR",
        )
        elev_boxes.append(box)

    layout_name = "A-03_CARPINTERIA"
    psp, bx0, draw_y0, bx1, by1, usable_w = _setup_paper_sheet(
        doc, layout_name, paper_size, include_title_block,
        project_name=project_name, sheet_title="CARPINTERIA Y CUADRO DE VANOS", sheet_code="A-03",
        owner=owner, address=address, designer=designer, drafter=drafter, scale_summary="Indicada",
    )

    draw_h = by1 - draw_y0
    top_h = round(draw_h * 0.65, 2)
    bot_h = round(draw_h - top_h, 2)
    top_y0 = draw_y0 + bot_h
    title_band = 13.0
    vps: list[dict[str, Any]] = []

    n_el = len(elev_boxes)
    col_w = usable_w / n_el
    for idx, ebox in enumerate(elev_boxes):
        cx0 = bx0 + idx * col_w
        cx1 = cx0 + col_w
        psp.add_lwpolyline([(cx0, top_y0), (cx1, top_y0), (cx1, by1), (cx0, by1), (cx0, top_y0)], dxfattribs={"layer": "A-DETALLES"})
        vw, vh = col_w - 8.0, top_h - title_band - 4.0
        sc = pick_architectural_scale(ebox["width_m"], ebox["height_m"], vw, vh, preferred_scale=preferred_scale)
        vp = psp.add_viewport(
            center=((cx0 + cx1) / 2.0, top_y0 + title_band + vh / 2.0),
            size=(vw, vh),
            view_center_point=ebox["center"],
            view_height=round(vh * sc / 1000.0, 4),
            dxfattribs={"layer": "A-VIEWPORTS"},
        )
        vp.dxf.status = 2 + idx
        vp.dxf.flags = 16384
        _add_underlined_view_title(psp, cx1 - 6.0, top_y0 + 5.2, ebox["name"], f"ESC 1/{sc}", 2.8, 1.8, min(85.0, col_w * 0.55))
        vps.append({"view": ebox["name"], "scale": f"1/{sc}"})

    # Bottom band: Cuadro de Vanos table (clean architectural schedule)
    sched_rows = _draw_openings_schedule_in_paperspace(
        psp, plan_data, x0=bx0, y0=draw_y0 + 2.0, width=min(usable_w, 210.0), height=bot_h - 6.0
    )

    return {"layout_name": layout_name, "sheet_code": "A-03", "elevations_count": n_el, "schedule_rows": sched_rows, "viewports": vps}


# =============================================================================
# SHEET S-01: PLANO DE SEGURIDAD Y EVACUACION (INDECI PERU)
# =============================================================================


def add_safety_evacuation_sheet(
    doc: Any,
    plan_data: dict[str, Any],
    project_name: str,
    paper_size: str = "A3",
    preferred_scale: int = 50,
    include_title_block: bool = True,
    owner: str = "",
    address: str = "",
    designer: str = "",
    drafter: str = "",
    safety_spec: dict[str, Any] | None = None,
    row_y: float = -120.0,
) -> dict[str, Any]:
    """Add `S-01_SEGURIDAD` (INDECI Safety & Evacuation Plan + Legend) to the SAME DXF document."""
    msp = doc.modelspace()
    spec = safety_spec or {}

    min_x, min_y, max_x, max_y, doors = _draw_walls_shell_at_offset(msp, plan_data, ox=0.0, oy=row_y, include_door_swings=True)
    room_w = max(1.0, max_x - min_x)
    room_d = max(1.0, max_y - min_y)

    # Soft gray loose furniture ghost background so evacuation path reads immediately
    for item in plan_data.get("furniture") or []:
        bb = item.get("bbox_2d") or {}
        if not all(k in bb for k in ("min_x", "max_x", "min_y", "max_y")):
            continue
        shifted_bb = {
            "min_x": float(bb["min_x"]),
            "max_x": float(bb["max_x"]),
            "min_y": row_y + float(bb["min_y"]),
            "max_y": row_y + float(bb["max_y"]),
        }
        blk = classify_furniture_block(str(item.get("name", "")), str(item.get("tag", "")))
        if blk:
            place_furniture_2d_block(msp, blk, shifted_bb, layer="A-MOBILIARIO")
        else:
            msp.add_lwpolyline(
                [
                    (shifted_bb["min_x"], shifted_bb["min_y"]),
                    (shifted_bb["max_x"], shifted_bb["min_y"]),
                    (shifted_bb["max_x"], shifted_bb["max_y"]),
                    (shifted_bb["min_x"], shifted_bb["max_y"]),
                    (shifted_bb["min_x"], shifted_bb["min_y"]),
                ],
                dxfattribs={"layer": "A-MOBILIARIO"},
            )

    # Locate primary exit door (or default bottom-left)
    exit_pt = doors[0] if doors else {"x": min_x + 0.9, "y": min_y, "nx": 0.0, "ny": 1.0}
    ex, ey = float(exit_pt["x"]), float(exit_pt["y"])
    mid_x, mid_y = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0

    # Place crisp INDECI safety CAD blocks
    symbols_placed: list[str] = []
    # 1. SALIDA sign at exit
    msp.add_blockref("BLK_SALIDA", insert=(ex, ey + (0.35 if ey <= mid_y else -0.35)), dxfattribs={"layer": "A-SEGURIDAD-RUTA", "xscale": 0.55, "yscale": 0.55, "zscale": 1.0})
    symbols_placed.append("BLK_SALIDA")
    # 2. EXTINTOR PQS 6kg near entry wall
    ext_x = min(max_x - 0.35, ex + 0.80) if ex < mid_x else max(min_x + 0.35, ex - 0.80)
    ext_y = min_y + 0.32 if ey <= mid_y else max_y - 0.32
    msp.add_blockref("BLK_EXTINTOR", insert=(ext_x, ext_y), dxfattribs={"layer": "A-SEGURIDAD", "xscale": 0.38, "yscale": 0.38, "zscale": 1.0})
    symbols_placed.append("BLK_EXTINTOR")
    # 3. LUZ DE EMERGENCIA facing exit from opposite wall
    em_y = max_y - 0.28 if ey <= mid_y else min_y + 0.28
    msp.add_blockref("BLK_LUZ_EMERG", insert=(mid_x, em_y), dxfattribs={"layer": "A-SEGURIDAD", "xscale": 0.44, "yscale": 0.44, "zscale": 1.0})
    symbols_placed.append("BLK_LUZ_EMERG")
    # 4. BOTIQUIN on side wall
    msp.add_blockref("BLK_BOTIQUIN", insert=(max_x - 0.32, mid_y), dxfattribs={"layer": "A-SEGURIDAD", "xscale": 0.34, "yscale": 0.34, "zscale": 1.0})
    symbols_placed.append("BLK_BOTIQUIN")
    # 5. ZONA SEGURA EN CASO DE SISMOS at structural corner
    msp.add_blockref("BLK_ZONA_SEGURA", insert=(min_x + 0.38, max_y - 0.38), dxfattribs={"layer": "A-SEGURIDAD-RUTA", "xscale": 0.40, "yscale": 0.40, "zscale": 1.0})
    symbols_placed.append("BLK_ZONA_SEGURA")

    # Continuous green evacuation route polyline from room center -> exit door + arrowhead
    start_x = max_x - 0.85 if ex < mid_x else min_x + 0.85
    start_y = max_y - 0.85 if ey < mid_y else min_y + 0.85
    route_pts = [(start_x, start_y), (mid_x, mid_y), (ex, mid_y), (ex, ey)]
    msp.add_lwpolyline(route_pts, dxfattribs={"layer": "A-SEGURIDAD-RUTA"})
    # Arrowhead pointing out the door
    ay_dir = -1.0 if ey <= mid_y else 1.0
    msp.add_lwpolyline(
        [(ex - 0.14, ey - 0.22 * ay_dir), (ex, ey), (ex + 0.14, ey - 0.22 * ay_dir)],
        dxfattribs={"layer": "A-SEGURIDAD-RUTA"},
    )
    route_len_m = round(
        sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(route_pts[:-1], route_pts[1:])),
        2,
    )

    _add_double_dim_chain_horizontal(msp, [min_x, max_x], max_y, inner_offset=0.32, outer_offset=0.64)
    _add_double_dim_chain_vertical(msp, [min_y, max_y], min_x, inner_offset=0.32, outer_offset=0.64)

    s_box = {
        "name": f"{project_name} - SEGURIDAD Y EVACUACION",
        "kind": "safety_plan",
        "min_x": round(min_x - 1.10, 3),
        "min_y": round(min_y - 0.80, 3),
        "max_x": round(max_x + 0.80, 3),
        "max_y": round(max_y + 1.10, 3),
        "center": (round((min_x + max_x) / 2.0, 3), round((min_y + max_y) / 2.0, 3)),
        "width_m": round(room_w + 1.90, 3),
        "height_m": round(room_d + 1.90, 3),
    }

    layout_name = "S-01_SEGURIDAD"
    psp, bx0, draw_y0, bx1, by1, usable_w = _setup_paper_sheet(
        doc, layout_name, paper_size, include_title_block,
        project_name=project_name, sheet_title="SEGURIDAD Y EVACUACION", sheet_code="S-01",
        owner=owner, address=address, designer=designer, drafter=drafter, scale_summary="Indicada",
    )

    # Split horizontally: Left 70% Safety Plan viewport | Right 30% INDECI Legend Panel
    leg_w = min(115.0, usable_w * 0.30)
    plan_x1 = bx1 - leg_w - 4.0
    title_band = 13.0

    psp.add_lwpolyline([(bx0, draw_y0), (plan_x1, draw_y0), (plan_x1, by1), (bx0, by1), (bx0, draw_y0)], dxfattribs={"layer": "A-DETALLES"})
    vp_w = (plan_x1 - bx0) - 8.0
    vp_h = (by1 - draw_y0) - title_band - 4.0
    sc = pick_architectural_scale(s_box["width_m"], s_box["height_m"], vp_w, vp_h, preferred_scale=preferred_scale)
    vp = psp.add_viewport(
        center=((bx0 + plan_x1) / 2.0, draw_y0 + title_band + vp_h / 2.0),
        size=(vp_w, vp_h),
        view_center_point=s_box["center"],
        view_height=round(vp_h * sc / 1000.0, 4),
        dxfattribs={"layer": "A-VIEWPORTS"},
    )
    vp.dxf.status = 2
    vp.dxf.flags = 16384
    psp.add_blockref("BLK_NORTE", insert=(bx0 + 11.0, by1 - 12.0), dxfattribs={"layer": "A-DETALLES", "xscale": 11.0, "yscale": 11.0, "zscale": 1.0})
    _add_underlined_view_title(psp, plan_x1 - 6.0, draw_y0 + 5.2, s_box["name"], f"ESC 1/{sc}", 2.8, 1.8, min(95.0, (plan_x1 - bx0) * 0.45))

    # Right INDECI Legend box
    lx0 = plan_x1 + 4.0
    psp.add_lwpolyline([(lx0, draw_y0), (bx1, draw_y0), (bx1, by1), (lx0, by1), (lx0, draw_y0)], dxfattribs={"layer": "A-DETALLES"})
    t_lh = psp.add_text("LEYENDA DE SEGURIDAD (INDECI)", height=2.5, dxfattribs={"layer": "A-TEXTO"})
    t_lh.set_placement(((lx0 + bx1) / 2.0, by1 - 6.0), align=TextEntityAlignment.MIDDLE_CENTER)
    psp.add_line((lx0, by1 - 11.0), (bx1, by1 - 11.0), dxfattribs={"layer": "A-DETALLES"})

    legend_items = [
        ("BLK_EXTINTOR", "A-SEGURIDAD", "EXTINTOR PQS 6 KG (h=1.50m)"),
        ("BLK_LUZ_EMERG", "A-SEGURIDAD", "LUZ DE EMERGENCIA LED"),
        ("BLK_SALIDA", "A-SEGURIDAD-RUTA", "SENAL DE SALIDA / EVACUACION"),
        ("BLK_BOTIQUIN", "A-SEGURIDAD", "BOTIQUIN DE PRIMEROS AUXILIOS"),
        ("BLK_ZONA_SEGURA", "A-SEGURIDAD-RUTA", "ZONA SEGURA EN SISMOS"),
    ]
    cur_y = by1 - 22.0
    for blk_n, lyr, desc in legend_items:
        psp.add_blockref(blk_n, insert=(lx0 + 11.0, cur_y), dxfattribs={"layer": lyr, "xscale": 10.0, "yscale": 10.0, "zscale": 1.0})
        t_d = psp.add_text(desc, height=1.85, dxfattribs={"layer": "A-TEXTO"})
        t_d.set_placement((lx0 + 20.0, cur_y), align=TextEntityAlignment.MIDDLE_LEFT)
        cur_y -= 16.0

    # Evacuation metrics footer inside legend
    aforo = int(spec.get("aforo", max(2, int((room_w * room_d) / 4.5))))
    psp.add_line((lx0 + 4.0, cur_y + 4.0), (bx1 - 4.0, cur_y + 4.0), dxfattribs={"layer": "A-COTAS"})
    for idx_m, note in enumerate(
        (
            f"RUTA EVACUACION MAX.: {route_len_m:.2f} m",
            f"AFORO REFERENCIAL: {aforo} PERSONAS",
            "NORMA REFERENCIA: RNE A.130",
        )
    ):
        tm = psp.add_text(note, height=1.9, dxfattribs={"layer": "A-TEXTO"})
        tm.set_placement((lx0 + 6.0, cur_y - 4.0 - idx_m * 7.5), align=TextEntityAlignment.MIDDLE_LEFT)

    return {
        "layout_name": layout_name,
        "sheet_code": "S-01",
        "symbols_placed": symbols_placed,
        "evacuation_route_m": route_len_m,
        "aforo": aforo,
        "viewports": [{"view": s_box["name"], "scale": f"1/{sc}"}],
    }
