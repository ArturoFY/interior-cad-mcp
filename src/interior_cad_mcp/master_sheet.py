"""Studio-Grade Single-DWG Architectural Sheet Builder (v0.5.0).

Matches clean Peruvian architectural presentation standards:
  - Cut walls & slabs filled SOLID BLACK (`A-MUROS-POCHE`) in both Plans & Sections
  - 3-tone lineweight hierarchy: Heavy Black (cut structure) -> Medium Dark (carpentry/openings)
    -> Delicate Light Gray (loose furniture & background)
  - 45-degree architectural oblique tick dimensions (`ARCH_METROS`, `_ARCHTICK`), 2-tier chains
    (partial segments + overall totals) on all 4 sides of Plan and both sides of Sections
  - Minimalist section cut lines with open directional triangles + crisp letters (A/A', B/B')
  - Right-aligned underlined view titles (`PROYECTO - PLANTA` / `ESC 1/50`)
  - Paper Space Layout (ISO A3/A2/A1 in mm):
      * Top full-width framed viewport: PLANTA
      * Bottom split side-by-side framed viewports: CORTE A - A' | CORTE B - B' (+ optional Elevación)
      * Optional Peruvian architectural horizontal Membrete (PROYECTO, DIRECCIÓN, PROPIETARIO,
        DISEÑO, DIGIT, ESCALA, FECHA, PLANO, LÁMINA 01) with warm amber outer frame.
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment

from .autocad_client import (
    ARCH_DIMSTYLE_NAME,
    _ensure_arch_standards,
    _wall_rect_poly,
)
from .cad_blocks import (
    classify_furniture_block,
    draw_cuadro_de_acabados,
    draw_room_annotation_2d,
    draw_sencico_opening_2d,
    draw_sencico_stair_2d,
    ensure_arch_2d_blocks,
    load_or_create_dxf_document,
    place_axis_bubble,
    place_furniture_2d_block,
    place_level_marker_plan,
    place_level_marker_section,
)
from .cad_cleanup import cleanup_modelspace_lines

STANDARD_SCALES = [10, 20, 25, 40, 50, 75, 100, 125, 150, 200, 250]

PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
}


def pick_architectural_scale(
    model_w_m: float,
    model_h_m: float,
    vp_w_mm: float,
    vp_h_mm: float,
    preferred_scale: int | None = None,
    padding_ratio: float = 1.14,
) -> int:
    """Pick the cleanest standard architectural scale (1:S) so model_w x model_h fits inside vp_w x vp_h (mm)."""
    need_w = max(0.5, model_w_m) * padding_ratio
    need_h = max(0.5, model_h_m) * padding_ratio

    if preferred_scale and preferred_scale > 0:
        cap_w = vp_w_mm * preferred_scale / 1000.0
        cap_h = vp_h_mm * preferred_scale / 1000.0
        if cap_w >= need_w and cap_h >= need_h:
            return int(preferred_scale)

    for s in STANDARD_SCALES:
        cap_w = vp_w_mm * s / 1000.0
        cap_h = vp_h_mm * s / 1000.0
        if cap_w >= need_w and cap_h >= need_h:
            return s
    return STANDARD_SCALES[-1]


def _add_solid_poche(msp: Any, poly_pts: list[tuple[float, float]]) -> None:
    """Fill a closed 2D polygon with SOLID BLACK architectural poché."""
    if len(poly_pts) < 3:
        return
    clean = poly_pts[:-1] if poly_pts[0] == poly_pts[-1] else poly_pts
    if len(clean) < 3:
        return
    h = msp.add_hatch(dxfattribs={"layer": "A-MUROS-POCHE"})
    h.set_solid_fill(color=7)
    h.paths.add_polyline_path(clean, is_closed=True)


def _add_underlined_view_title(
    space: Any,
    right_x: float,
    base_y: float,
    title: str,
    scale_label: str,
    title_h: float,
    scale_h: float,
    rule_len: float,
) -> None:
    """Draw the signature minimalist right-aligned architectural title + horizontal rule + ESC label."""
    t_main = space.add_text(title.upper(), height=title_h, dxfattribs={"layer": "A-TEXTO"})
    t_main.set_placement((right_x, base_y + title_h * 0.85), align=TextEntityAlignment.BOTTOM_RIGHT)
    space.add_line((right_x - rule_len, base_y), (right_x, base_y), dxfattribs={"layer": "A-DETALLES"})
    t_esc = space.add_text(scale_label.upper(), height=scale_h, dxfattribs={"layer": "A-TEXTO"})
    t_esc.set_placement((right_x, base_y - scale_h * 1.35), align=TextEntityAlignment.BOTTOM_RIGHT)


def _dedupe_sorted_breaks(vals: list[float], tol: float = 0.04) -> list[float]:
    if not vals:
        return []
    s = sorted(vals)
    out = [s[0]]
    for v in s[1:]:
        if v - out[-1] >= tol:
            out.append(v)
    return out


def _extract_structural_axes(
    walls: list[dict[str, Any]],
    furniture: list[dict[str, Any]],
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    tol: float = 0.22,
) -> tuple[list[float], list[float]]:
    """Detect structural X (1, 2, 3...) and Y (A, B, C...) axis centerlines from walls and columns."""
    raw_x: list[float] = [min_x + 0.075, max_x - 0.075]
    raw_y: list[float] = [min_y + 0.075, max_y - 0.075]

    for w in walls:
        x1, y1, x2, y2 = w.get("x1"), w.get("y1"), w.get("x2"), w.get("y2")
        if None not in (x1, y1, x2, y2):
            x1, y1, x2, y2 = float(x1), float(y1), float(x2), float(y2)
            if abs(x2 - x1) < 0.08 and abs(y2 - y1) >= 0.40:
                raw_x.append((x1 + x2) / 2.0)
            elif abs(y2 - y1) < 0.08 and abs(x2 - x1) >= 0.40:
                raw_y.append((y1 + y2) / 2.0)
        elif w.get("bbox_2d"):
            bb = w["bbox_2d"]
            bw = float(bb["max_x"]) - float(bb["min_x"])
            bd = float(bb["max_y"]) - float(bb["min_y"])
            if bw <= 0.40 and bd >= 0.40:
                raw_x.append((float(bb["min_x"]) + float(bb["max_x"])) / 2.0)
            elif bd <= 0.40 and bw >= 0.40:
                raw_y.append((float(bb["min_y"]) + float(bb["max_y"])) / 2.0)

    # Also pick up explicit columns / structural piers (COLUMNA, PLACA, PILAR)
    for item in furniture:
        comb = f"{item.get('name', '')} {item.get('tag', '')}".upper()
        if any(kw in comb for kw in ("COLUMNA", "COLUMN", "PLACA", "PILAR")):
            bb = item.get("bbox_2d")
            if bb and all(k in bb for k in ("min_x", "max_x", "min_y", "max_y")):
                raw_x.append((float(bb["min_x"]) + float(bb["max_x"])) / 2.0)
                raw_y.append((float(bb["min_y"]) + float(bb["max_y"])) / 2.0)

    axes_x = _dedupe_sorted_breaks(raw_x, tol=tol)
    axes_y = _dedupe_sorted_breaks(raw_y, tol=tol)
    return axes_x, axes_y


def _add_double_dim_chain_horizontal(
    msp: Any,
    breaks: list[float],
    ref_y: float,
    inner_offset: float,
    outer_offset: float,
) -> int:
    """Add 2-tier horizontal exterior dimensions: inner partial chain + outer total span."""
    pts = _dedupe_sorted_breaks(breaks)
    if len(pts) < 2:
        return 0
    count = 0
    if len(pts) > 2:
        for a, b in zip(pts[:-1], pts[1:]):
            d = msp.add_aligned_dim(
                p1=(a, ref_y),
                p2=(b, ref_y),
                distance=inner_offset,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d.render()
            count += 1
    d_tot = msp.add_aligned_dim(
        p1=(pts[0], ref_y),
        p2=(pts[-1], ref_y),
        distance=outer_offset,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_tot.render()
    return count + 1


def _add_double_dim_chain_vertical(
    msp: Any,
    breaks: list[float],
    ref_x: float,
    inner_offset: float,
    outer_offset: float,
) -> int:
    """Add 2-tier vertical exterior dimensions: inner partial chain + outer total span."""
    pts = _dedupe_sorted_breaks(breaks)
    if len(pts) < 2:
        return 0
    count = 0
    if len(pts) > 2:
        for a, b in zip(pts[:-1], pts[1:]):
            d = msp.add_aligned_dim(
                p1=(ref_x, a),
                p2=(ref_x, b),
                distance=inner_offset,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d.render()
            count += 1
    d_tot = msp.add_aligned_dim(
        p1=(ref_x, pts[0]),
        p2=(ref_x, pts[-1]),
        distance=outer_offset,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_tot.render()
    return count + 1


def _add_triple_dim_chain_horizontal(
    msp: Any,
    partial_breaks: list[float],
    axis_breaks: list[float],
    ref_y: float,
    tier1_offset: float,
    tier2_offset: float,
    tier3_offset: float,
) -> int:
    """Add SENCICO 3-tier horizontal dimensions: (1) Walls/Openings, (2) Structural Axes/Columns, (3) Overall Total."""
    pts = _dedupe_sorted_breaks(partial_breaks)
    axes = _dedupe_sorted_breaks(axis_breaks, tol=0.20)
    if len(pts) < 2:
        return 0
    count = 0
    # Tier 1: Partial walls & openings
    if len(pts) > 2:
        for a, b in zip(pts[:-1], pts[1:]):
            d = msp.add_aligned_dim(
                p1=(a, ref_y),
                p2=(b, ref_y),
                distance=tier1_offset,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d.render()
            count += 1
    # Tier 2: Structural Axis-to-Axis (Columns / Load-bearing walls)
    if len(axes) >= 2:
        for a, b in zip(axes[:-1], axes[1:]):
            d = msp.add_aligned_dim(
                p1=(a, ref_y),
                p2=(b, ref_y),
                distance=tier2_offset,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d.render()
            count += 1
    # Tier 3: Overall total building span
    d_tot = msp.add_aligned_dim(
        p1=(pts[0], ref_y),
        p2=(pts[-1], ref_y),
        distance=tier3_offset,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_tot.render()
    return count + 1


def _add_triple_dim_chain_vertical(
    msp: Any,
    partial_breaks: list[float],
    axis_breaks: list[float],
    ref_x: float,
    tier1_offset: float,
    tier2_offset: float,
    tier3_offset: float,
) -> int:
    """Add SENCICO 3-tier vertical dimensions: (1) Walls/Openings, (2) Structural Axes/Columns, (3) Overall Total."""
    pts = _dedupe_sorted_breaks(partial_breaks)
    axes = _dedupe_sorted_breaks(axis_breaks, tol=0.20)
    if len(pts) < 2:
        return 0
    count = 0
    if len(pts) > 2:
        for a, b in zip(pts[:-1], pts[1:]):
            d = msp.add_aligned_dim(
                p1=(ref_x, a),
                p2=(ref_x, b),
                distance=tier1_offset,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d.render()
            count += 1
    if len(axes) >= 2:
        for a, b in zip(axes[:-1], axes[1:]):
            d = msp.add_aligned_dim(
                p1=(ref_x, a),
                p2=(ref_x, b),
                distance=tier2_offset,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d.render()
            count += 1
    d_tot = msp.add_aligned_dim(
        p1=(ref_x, pts[0]),
        p2=(ref_x, pts[-1]),
        distance=tier3_offset,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_tot.render()
    return count + 1


def _draw_minimalist_section_line(
    msp: Any,
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    sec: dict[str, Any],
) -> None:
    """Draw minimalist architectural section line with open triangle pointer + crisp letter (A/A', B/B')."""
    orientation = str(sec.get("orientation", "horizontal")).lower()
    look_dir = str(sec.get("look_direction", "north" if orientation == "horizontal" else "east")).lower()
    cut_c = float(
        sec.get(
            "cut_coord_m",
            (min_y + max_y) / 2.0 if orientation == "horizontal" else (min_x + max_x) / 2.0,
        )
    )
    raw_lbl = str(sec.get("label") or ("A-A'" if orientation == "horizontal" else "B-B'"))
    parts = [p.strip() for p in raw_lbl.split("-") if p.strip()]
    lbl_start = parts[0] if parts else "A"
    lbl_end = parts[1] if len(parts) > 1 else f"{lbl_start}'"

    ext = 1.18  # Extend cleanly past all 3 exterior dimension chains
    tri_h = 0.14
    tri_w = 0.14

    if orientation == "horizontal":
        x0 = min_x - ext
        x1 = max_x + ext
        msp.add_line((x0, cut_c), (x1, cut_c), dxfattribs={"layer": "A-CORTES"})
        sign = 1.0 if look_dir == "north" else -1.0
        for tx, txt in ((x0 - 0.12, lbl_start), (x1 + 0.12, lbl_end)):
            # SENCICO solid black triangle pointing toward viewing side (north = up, south = down)
            base_y = cut_c + 0.05 * sign
            tri = [
                (tx - tri_w / 2.0, base_y),
                (tx + tri_w / 2.0, base_y),
                (tx, base_y + tri_h * sign),
                (tx - tri_w / 2.0, base_y),
            ]
            msp.add_lwpolyline(tri, dxfattribs={"layer": "A-CORTES"})
            _add_solid_poche(msp, tri)
            t = msp.add_text(txt, height=0.14, dxfattribs={"layer": "A-TEXTO"})
            t.set_placement((tx, cut_c - 0.13 * sign), align=TextEntityAlignment.MIDDLE_CENTER)
    else:
        y0 = min_y - ext
        y1 = max_y + ext
        msp.add_line((cut_c, y0), (cut_c, y1), dxfattribs={"layer": "A-CORTES"})
        sign = 1.0 if look_dir == "east" else -1.0
        for ty, txt in ((y1 + 0.12, lbl_start), (y0 - 0.12, lbl_end)):
            # SENCICO solid black triangle pointing toward viewing side (east = right, west = left)
            base_x = cut_c + 0.06 * sign
            tri = [
                (base_x, ty - tri_w / 2.0),
                (base_x, ty + tri_w / 2.0),
                (base_x + tri_h * sign, ty),
                (base_x, ty - tri_w / 2.0),
            ]
            msp.add_lwpolyline(tri, dxfattribs={"layer": "A-CORTES"})
            _add_solid_poche(msp, tri)
            t = msp.add_text(txt, height=0.14, dxfattribs={"layer": "A-TEXTO"})
            t.set_placement((cut_c - 0.14 * sign, ty), align=TextEntityAlignment.MIDDLE_CENTER)


def _draw_plan_in_modelspace(
    msp: Any,
    plan_data: dict[str, Any],
    room_name: str,
    floor_finish_note: str,
    sections: list[dict[str, Any]],
    include_wall_poche: bool = True,
    include_furniture_labels: bool = False,
    use_clean_2d_blocks: bool = True,
    npt_level: str = "+0.00",
    include_structural_axes: bool = True,
    three_tier_dims: bool = True,
    rooms: list[dict[str, Any]] | None = None,
    stairs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Draw the SENCICO studio-grade flat 2D floorplan with SOLID black walls, multi-room N.P.T., detailed openings, stairs, dynamic axes, and 3-tier dims."""
    walls = plan_data.get("walls") or []
    furniture = plan_data.get("furniture") or []
    overall = plan_data.get("overall_bounds_2d") or {
        "min_x": 0.0,
        "min_y": 0.0,
        "max_x": 4.0,
        "max_y": 3.5,
    }
    min_x = float(overall["min_x"])
    min_y = float(overall["min_y"])
    max_x = float(overall["max_x"])
    max_y = float(overall["max_y"])

    top_breaks = [min_x, max_x]
    bot_breaks = [min_x, max_x]
    left_breaks = [min_y, max_y]
    right_breaks = [min_y, max_y]

    wall_segments = 0
    openings_drawn = 0
    detail_segments = 0
    blocks_inserted = 0
    stairs_drawn = 0
    door_idx = 0
    window_idx = 0

    for w in walls:
        x1, y1, x2, y2 = w.get("x1"), w.get("y1"), w.get("x2"), w.get("y2")
        thickness = float(w.get("thickness") or 0.15)
        half_t = thickness / 2.0

        if None not in (x1, y1, x2, y2):
            x1, y1, x2, y2 = float(x1), float(y1), float(x2), float(y2)
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy)
            if length < 1e-4:
                continue
            ux, uy = dx / length, dy / length
            nx, ny = -uy, ux

            is_horiz = abs(dy) < 0.05
            is_vert = abs(dx) < 0.05

            # Register wall thickness breakpoints on perimeter chains
            if is_horiz:
                if abs(y1 - max_y) <= thickness + 0.1:
                    top_breaks.extend([min(x1, x2) + thickness, max(x1, x2) - thickness])
                if abs(y1 - min_y) <= thickness + 0.1:
                    bot_breaks.extend([min(x1, x2) + thickness, max(x1, x2) - thickness])
            elif is_vert:
                if abs(x1 - min_x) <= thickness + 0.1:
                    left_breaks.extend([min(y1, y2), max(y1, y2)])
                if abs(x1 - max_x) <= thickness + 0.1:
                    right_breaks.extend([min(y1, y2), max(y1, y2)])

            openings = sorted(
                w.get("openings") or [],
                key=lambda o: float(o.get("offset_m", 0.0)),
            )
            cursor = 0.0
            for op in openings:
                o_start = max(cursor, float(op.get("offset_m", 0.0)))
                o_end = min(length, o_start + float(op.get("width_m", 0.9)))
                if o_start - cursor > 0.01:
                    poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, cursor, o_start, half_t)
                    msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
                    if include_wall_poche:
                        _add_solid_poche(msp, poly)
                    wall_segments += 1

                # Record opening breaks on nearest perimeter dimension chain
                if is_horiz:
                    ox0, ox1 = x1 + ux * o_start, x1 + ux * o_end
                    if abs(y1 - max_y) < abs(y1 - min_y):
                        top_breaks.extend([ox0, ox1])
                    else:
                        bot_breaks.extend([ox0, ox1])
                elif is_vert:
                    oy0, oy1 = y1 + uy * o_start, y1 + uy * o_end
                    if abs(x1 - min_x) < abs(x1 - max_x):
                        left_breaks.extend([oy0, oy1])
                    else:
                        right_breaks.extend([oy0, oy1])

                o_kind = str(op.get("kind", "door")).lower()
                if o_kind == "window":
                    window_idx += 1
                    def_code = f"V-{window_idx}"
                else:
                    door_idx += 1
                    def_code = f"P-{door_idx}"
                draw_sencico_opening_2d(
                    msp=msp,
                    x1=x1,
                    y1=y1,
                    ux=ux,
                    uy=uy,
                    nx=nx,
                    ny=ny,
                    o_start=o_start,
                    o_end=o_end,
                    half_t=half_t,
                    opening=op,
                    default_code=def_code,
                    show_dimensions=True,
                )
                openings_drawn += 1
                cursor = max(cursor, o_end)

            if length - cursor > 0.01:
                poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, cursor, length, half_t)
                msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
                if include_wall_poche:
                    _add_solid_poche(msp, poly)
                wall_segments += 1
        elif w.get("segments_2d"):
            for seg in w["segments_2d"]:
                if len(seg) == 4:
                    msp.add_line((float(seg[0]), float(seg[1])), (float(seg[2]), float(seg[3])), dxfattribs={"layer": "A-MUROS"})
                    detail_segments += 1
            wall_segments += 1
        elif w.get("bbox_2d"):
            bb = w["bbox_2d"]
            poly = [
                (bb["min_x"], bb["min_y"]),
                (bb["max_x"], bb["min_y"]),
                (bb["max_x"], bb["max_y"]),
                (bb["min_x"], bb["max_y"]),
                (bb["min_x"], bb["min_y"]),
            ]
            msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
            if include_wall_poche:
                _add_solid_poche(msp, poly)
            wall_segments += 1

    # Explicit SENCICO stairs (straight / L / U) with step numbering, cut break line, dashed projection & SUBE arrow
    explicit_stairs = list(stairs or plan_data.get("stairs") or [])
    for st in explicit_stairs:
        draw_sencico_stair_2d(msp, st)
        stairs_drawn += 1

    # Furniture in delicate light gray (A-MOBILIARIO) vs medium dark custom carpentry (A-CARPINTERIA)
    furniture_drawn = 0
    for item in furniture:
        tag = str(item.get("tag", "")).upper()
        name_up = str(item.get("name", "")).upper()
        if "CARPINT" in tag or "TV" in name_up or "LISTON" in name_up or "LIBRERO" in name_up or "CLOSET" in name_up:
            layer = "A-CARPINTERIA"
        elif "ILUM" in tag or "LAMPARA" in name_up:
            layer = "A-ILUMINACION"
        elif "VANO" in tag or "PUERTA" in name_up or "VENTANA" in name_up:
            layer = "A-PUERTAS-VENTANAS"
        elif any(kw in name_up or kw in tag for kw in ("COLUMNA", "COLUMN", "PLACA", "PILAR")):
            layer = "A-MUROS"
        else:
            layer = "A-MOBILIARIO"

        segs = item.get("segments_2d") or []
        poly_raw = item.get("polygon_2d") or []
        bb = item.get("bbox_2d") or {}

        # Auto-replace messy projected SketchUp stair edges with crisp SENCICO stair if no explicit stairs provided
        is_stair_ent = ("ESCALERA" in name_up or "STAIR" in name_up or "ESCALERA" in tag)
        if is_stair_ent and use_clean_2d_blocks and not explicit_stairs and bb and all(k in bb for k in ("min_x", "max_x", "min_y", "max_y")):
            sw = float(bb["max_x"]) - float(bb["min_x"])
            sd = float(bb["max_y"]) - float(bb["min_y"])
            if sw >= 0.70 and sd >= 1.20:
                long_x = sw > sd * 1.15
                flight_len = sw if long_x else sd
                flight_w = sd if long_x else sw
                n_steps = max(5, min(20, int(round(flight_len / 0.25))))
                draw_sencico_stair_2d(
                    msp,
                    {
                        "shape": "straight",
                        "x": float(bb["min_x"]) if not long_x else float(bb["min_x"]),
                        "y": float(bb["min_y"]) if not long_x else float(bb["max_y"]),
                        "width_m": flight_w,
                        "tread_m": round(flight_len / n_steps, 3),
                        "riser_count": n_steps,
                        "cut_step": min(7, max(3, n_steps // 2)),
                        "rotation_deg": -90.0 if long_x else 0.0,
                        "direction_label": "SUBE",
                    },
                )
                stairs_drawn += 1
                furniture_drawn += 1
                continue

        blk_name = classify_furniture_block(str(item.get("name", "")), tag) if use_clean_2d_blocks else None
        if blk_name and bb and all(k in bb for k in ("min_x", "max_x", "min_y", "max_y")):
            rot = float(item.get("rotation_deg") or 0.0)
            cx, cy = place_furniture_2d_block(msp, blk_name, bb, layer=layer, rotation_deg=rot)
            blocks_inserted += 1
        elif segs:
            for seg in segs:
                if len(seg) == 4:
                    msp.add_line((float(seg[0]), float(seg[1])), (float(seg[2]), float(seg[3])), dxfattribs={"layer": layer})
                    detail_segments += 1
            cx = (float(bb["min_x"]) + float(bb["max_x"])) / 2.0 if bb else 0.0
            cy = (float(bb["min_y"]) + float(bb["max_y"])) / 2.0 if bb else 0.0
        elif len(poly_raw) >= 3:
            pts = [(float(p[0]), float(p[1])) for p in poly_raw]
            pts.append(pts[0])
            msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
            cx = sum(p[0] for p in pts[:-1]) / len(pts[:-1])
            cy = sum(p[1] for p in pts[:-1]) / len(pts[:-1])
        elif bb:
            pts = [
                (bb["min_x"], bb["min_y"]),
                (bb["max_x"], bb["min_y"]),
                (bb["max_x"], bb["max_y"]),
                (bb["min_x"], bb["max_y"]),
                (bb["min_x"], bb["min_y"]),
            ]
            msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
            if layer == "A-MUROS" and include_wall_poche:
                _add_solid_poche(msp, pts)
            cx = (bb["min_x"] + bb["max_x"]) / 2.0
            cy = (bb["min_y"] + bb["max_y"]) / 2.0
        else:
            continue

        furniture_drawn += 1
        if include_furniture_labels:
            w_m = float(item.get("width_m") or 0.5)
            d_m = float(item.get("depth_m") or 0.5)
            skip_label = (
                "ALFOMBRA" in name_up or "ZOCALO" in name_up or "FOSEADO" in name_up or min(w_m, d_m) < 0.30
            )
            if not skip_label and max(w_m, d_m) >= 0.50:
                short_name = str(item.get("name") or "").replace("_", " ").strip()[:16].upper()
                if short_name:
                    txt_h = round(min(0.065, max(0.042, min(w_m, d_m) * 0.10)), 3)
                    t = msp.add_text(short_name, height=txt_h, dxfattribs={"layer": "A-TEXTO"})
                    t.set_placement((cx, cy), align=TextEntityAlignment.MIDDLE_CENTER)

    # Multi-room architectural labels OR single centered room stamp (Name + Area + N.P.T. + Floor finish)
    rooms_list = list(rooms or plan_data.get("rooms") or [])
    if rooms_list:
        for rm in rooms_list:
            draw_room_annotation_2d(
                msp=msp,
                name=str(rm.get("name") or room_name),
                x=float(rm.get("x", (min_x + max_x) / 2.0)),
                y=float(rm.get("y", (min_y + max_y) / 2.0)),
                npt=str(rm.get("npt") or npt_level),
                area_m2=rm.get("area_m2"),
                finish=str(rm.get("finish") or ""),
            )
    else:
        mid_x = (min_x + max_x) / 2.0
        mid_y = (min_y + max_y) / 2.0
        for sec in sections:
            if str(sec.get("orientation", "horizontal")).lower() == "horizontal":
                cut_y = float(sec.get("cut_coord_m", (min_y + max_y) / 2.0))
                if abs(cut_y - mid_y) < 0.34:
                    mid_y = cut_y + 0.42 if (max_y - cut_y) > 0.85 else cut_y - 0.42
                    break
        t_room = msp.add_text(room_name.upper(), height=0.11, dxfattribs={"layer": "A-TEXTO"})
        t_room.set_placement((mid_x, mid_y + 0.08), align=TextEntityAlignment.MIDDLE_CENTER)
        clean_npt = npt_level.strip() if npt_level and str(npt_level).strip() else "+0.00"
        npt_label = clean_npt if clean_npt.upper().startswith("N.") else f"N.P.T. {clean_npt}"
        place_level_marker_plan(msp, mid_x - 0.32, mid_y - 0.08, level_text=npt_label, scale=0.11)
        if floor_finish_note:
            t_fin = msp.add_text(floor_finish_note, height=0.046, dxfattribs={"layer": "A-COTAS"})
            t_fin.set_placement((mid_x, mid_y - 0.22), align=TextEntityAlignment.MIDDLE_CENTER)

    # SENCICO section cut lines (DASHDOT thick line + filled black triangle + letter)
    for sec in sections:
        _draw_minimalist_section_line(msp, min_x, min_y, max_x, max_y, sec)

    # Extract real structural axes (columns + load-bearing walls) for Tier-2 dims and axis bubbles
    axes_x, axes_y = _extract_structural_axes(walls, furniture, min_x, min_y, max_x, max_y)

    # 3-tier (SENCICO: Partial + Axes + Total) or 2-tier exterior dimension chains on ALL 4 SIDES
    dims_count = 0
    if three_tier_dims:
        dims_count += _add_triple_dim_chain_horizontal(msp, top_breaks, axes_x, max_y, tier1_offset=0.28, tier2_offset=0.58, tier3_offset=0.88)
        dims_count += _add_triple_dim_chain_horizontal(msp, bot_breaks, axes_x, min_y, tier1_offset=-0.28, tier2_offset=-0.58, tier3_offset=-0.88)
        dims_count += _add_triple_dim_chain_vertical(msp, left_breaks, axes_y, min_x, tier1_offset=0.28, tier2_offset=0.58, tier3_offset=0.88)
        dims_count += _add_triple_dim_chain_vertical(msp, right_breaks, axes_y, max_x, tier1_offset=-0.28, tier2_offset=-0.58, tier3_offset=-0.88)
    else:
        dims_count += _add_double_dim_chain_horizontal(msp, top_breaks, max_y, inner_offset=0.32, outer_offset=0.64)
        dims_count += _add_double_dim_chain_horizontal(msp, bot_breaks, min_y, inner_offset=-0.32, outer_offset=-0.64)
        dims_count += _add_double_dim_chain_vertical(msp, left_breaks, min_x, inner_offset=0.32, outer_offset=0.64)
        dims_count += _add_double_dim_chain_vertical(msp, right_breaks, max_x, inner_offset=-0.32, outer_offset=-0.64)

    # SENCICO structural axes (A-EJES CENTER lines + bubbles 1, 2, 3... / A, B, C... outside dim chains)
    if include_structural_axes:
        ax_ext = 1.22 if three_tier_dims else 0.98
        ax_start = 0.96 if three_tier_dims else 0.72
        ax_ext_top = max_y + ax_ext
        ax_ext_left = min_x - ax_ext
        for idx_x, ax_x in enumerate(axes_x, start=1):
            msp.add_line((ax_x, max_y + ax_start), (ax_x, ax_ext_top - 0.13), dxfattribs={"layer": "A-EJES"})
            place_axis_bubble(msp, ax_x, ax_ext_top, label=str(idx_x), radius=0.12)
        for idx_y, ax_y in enumerate(reversed(axes_y)):
            ax_lbl = chr(ord("A") + (idx_y % 26))
            msp.add_line((ax_ext_left + 0.13, ax_y), (min_x - ax_start, ax_y), dxfattribs={"layer": "A-EJES"})
            place_axis_bubble(msp, ax_ext_left, ax_y, label=ax_lbl, radius=0.12)

    pad_margin = (1.62 if three_tier_dims else 1.38) if include_structural_axes else (1.42 if three_tier_dims else 1.25)
    pad_other = 1.42 if three_tier_dims else 1.25
    full_min_x = min_x - pad_margin
    full_max_x = max_x + pad_other
    full_min_y = min_y - pad_other
    full_max_y = max_y + pad_margin

    return {
        "name": f"{room_name} - PLANTA",
        "kind": "plan",
        "min_x": round(full_min_x, 3),
        "min_y": round(full_min_y, 3),
        "max_x": round(full_max_x, 3),
        "max_y": round(full_max_y, 3),
        "center": (round((full_min_x + full_max_x) / 2.0, 3), round((full_min_y + full_max_y) / 2.0, 3)),
        "width_m": round(full_max_x - full_min_x, 3),
        "height_m": round(full_max_y - full_min_y, 3),
        "walls_segments": wall_segments,
        "openings": openings_drawn,
        "furniture": furniture_drawn,
        "blocks_inserted": blocks_inserted,
        "stairs_drawn": stairs_drawn,
        "rooms_labeled": len(rooms_list) if rooms_list else 1,
        "axes_x_count": len(axes_x),
        "axes_y_count": len(axes_y),
        "three_tier_dims": three_tier_dims,
        "detail_segments": detail_segments,
        "dimensions": dims_count,
    }


def _draw_section_or_elevation_in_modelspace(
    msp: Any,
    view_data: dict[str, Any],
    origin_x: float,
    origin_y: float,
    title: str,
    is_section: bool = True,
    npt_level: str = "+0.00",
) -> dict[str, Any]:
    """Draw a SENCICO studio-grade section/elevation with HLR (Hidden Line Removal), SOLID BLACK cut slabs/walls, N.P.T./N.T.T. markers, and 2-tier height dims."""
    from .hlr_engine import apply_hlr_to_view_data

    view_data = apply_hlr_to_view_data(view_data)
    items = view_data.get("items") or []
    cut_segs_direct = view_data.get("cut_segments_2d") or []
    bg_segs_direct = view_data.get("background_segments_2d") or []
    overall = view_data.get("overall_bounds_2d") or {
        "min_u": 0.0,
        "max_u": 4.0,
        "min_v": 0.0,
        "max_v": 2.6,
    }

    min_u = origin_x + float(overall["min_u"])
    max_u = origin_x + float(overall["max_u"])
    min_v = origin_y + float(overall["min_v"])
    max_v = origin_y + float(overall["max_v"])

    segments_drawn = 0
    v_breaks = [min_v, origin_y, max_v]

    # Direct SectionPlane analytical cut segments (v1.2.0 SketchUp SectionPlane parallel projection)
    for seg in cut_segs_direct:
        if len(seg) >= 4:
            msp.add_line(
                (origin_x + float(seg[0]), origin_y + float(seg[1])),
                (origin_x + float(seg[2]), origin_y + float(seg[3])),
                dxfattribs={"layer": "A-MUROS"},
            )
            segments_drawn += 1

    for seg in bg_segs_direct:
        if len(seg) >= 4:
            layer_bg = str(seg[4]) if len(seg) >= 5 and seg[4] else "A-MOBILIARIO"
            msp.add_line(
                (origin_x + float(seg[0]), origin_y + float(seg[1])),
                (origin_x + float(seg[2]), origin_y + float(seg[3])),
                dxfattribs={"layer": layer_bg},
            )
            segments_drawn += 1

    for item in items:
        tag = str(item.get("tag", "")).upper()
        name_up = str(item.get("name", "")).upper()
        is_cut = bool(item.get("is_cut"))

        if is_cut or "MURO" in tag or "PISO" in tag or "TECHO" in tag:
            layer = "A-MUROS"
        elif "VANO" in tag or "PUERTA" in tag or "VENTANA" in tag:
            layer = "A-PUERTAS-VENTANAS"
        elif "CARPINT" in tag or "TV" in name_up or "LISTON" in name_up or "LIBRERO" in name_up:
            layer = "A-CARPINTERIA"
        elif "ILUM" in tag or "LAMPARA" in name_up:
            layer = "A-ILUMINACION"
        else:
            layer = "A-MOBILIARIO"

        for seg in item.get("cut_segments_2d") or []:
            if len(seg) == 4:
                msp.add_line(
                    (origin_x + float(seg[0]), origin_y + float(seg[1])),
                    (origin_x + float(seg[2]), origin_y + float(seg[3])),
                    dxfattribs={"layer": "A-MUROS"},
                )
                segments_drawn += 1

        for seg in item.get("segments_2d") or []:
            if len(seg) == 4:
                msp.add_line(
                    (origin_x + float(seg[0]), origin_y + float(seg[1])),
                    (origin_x + float(seg[2]), origin_y + float(seg[3])),
                    dxfattribs={"layer": layer},
                )
                segments_drawn += 1

        # SOLID BLACK poché on sliced structural walls, floor slabs, and ceiling slabs
        if is_section and is_cut and item.get("bbox_2d"):
            bb = item["bbox_2d"]
            u0 = origin_x + float(bb["min_u"])
            u1 = origin_x + float(bb["max_u"])
            v0 = origin_y + float(bb["min_v"])
            v1 = origin_y + float(bb["max_v"])
            if (u1 - u0) >= 0.05 and (v1 - v0) >= 0.05:
                if (u1 - u0) <= 0.35 or (v1 - v0) <= 0.45:
                    _add_solid_poche(msp, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
                    v_breaks.extend([v0, v1])

    # Add solid floor slab poché (0.15 m below N.P.T.) if model didn't include a cut floor slab
    if is_section and min_v >= origin_y - 0.02:
        slab_bot = origin_y - 0.15
        _add_solid_poche(msp, [(min_u, slab_bot), (max_u, slab_bot), (max_u, origin_y), (min_u, origin_y)])
        msp.add_lwpolyline(
            [(min_u, slab_bot), (max_u, slab_bot), (max_u, origin_y), (min_u, origin_y), (min_u, slab_bot)],
            dxfattribs={"layer": "A-MUROS"},
        )
        min_v = slab_bot
        v_breaks.append(slab_bot)

    # 2-tier vertical architectural height chains on LEFT & RIGHT
    _add_double_dim_chain_vertical(msp, v_breaks, min_u, inner_offset=0.30, outer_offset=0.62)
    _add_double_dim_chain_vertical(msp, v_breaks, max_u, inner_offset=-0.30, outer_offset=-0.62)

    # SENCICO Section / Elevation Datum Level Triangles (N.P.T. & N.T.T.) cleanly outside right dim chain
    try:
        base_z = float(str(npt_level).replace("N.P.T.", "").replace("NPT", "").replace("+", "").strip() or "0.0")
    except ValueError:
        base_z = 0.0
    ceiling_h = max(0.5, max_v - origin_y)
    ntt_z = base_z + ceiling_h
    lvl_x = max_u + 0.90
    place_level_marker_section(msp, lvl_x, origin_y, level_text=f"N.P.T. {base_z:+.2f}", scale=0.14)
    place_level_marker_section(msp, lvl_x, max_v, level_text=f"N.T.T. {ntt_z:+.2f}", scale=0.14)

    full_min_x = min_u - 0.95
    full_max_x = max_u + 1.85
    full_min_y = min_v - 0.35
    full_max_y = max_v + 0.45

    return {
        "name": title,
        "kind": "section" if is_section else "elevation",
        "min_x": round(full_min_x, 3),
        "min_y": round(full_min_y, 3),
        "max_x": round(full_max_x, 3),
        "max_y": round(full_max_y, 3),
        "center": (round((full_min_x + full_max_x) / 2.0, 3), round((full_min_y + full_max_y) / 2.0, 3)),
        "width_m": round(full_max_x - full_min_x, 3),
        "height_m": round(full_max_y - full_min_y, 3),
        "segments_drawn": segments_drawn,
    }


def _draw_peruvian_studio_membrete(
    psp: Any,
    x0: float,
    y0: float,
    width: float,
    height: float,
    project_name: str,
    address: str,
    owner: str,
    designer: str,
    drafter: str,
    scale_text: str,
    date_str: str,
    sheet_title: str,
    sheet_code: str,
) -> None:
    """Draw the exact Peruvian architectural horizontal Membrete (from Plano_Segu_-_Evac.pdf) in Paper Space mm."""
    x1 = x0 + width
    y1 = y0 + height

    # Outer warm ochre/amber frame + thin crisp black inner frame
    psp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], dxfattribs={"layer": "A-MEMBRETE-MARCO"})
    pad = 0.9
    ix0, iy0, ix1, iy1 = x0 + pad, y0 + pad, x1 - pad, y1 - pad
    psp.add_lwpolyline([(ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1), (ix0, iy0)], dxfattribs={"layer": "A-DETALLES"})

    # Vertical split: Left 42% (PROYECTO / DIRECCIÓN) | Right 58% (PROPIETARIO + 3 sub-columns)
    split_x = ix0 + (ix1 - ix0) * 0.42
    psp.add_line((split_x, iy0), (split_x, iy1), dxfattribs={"layer": "A-DETALLES"})

    # Left block: PROYECTO & DIRECCIÓN
    lbl_h = 1.65
    val_h = 2.55
    t_p_lbl = psp.add_text("PROYECTO :", height=lbl_h, dxfattribs={"layer": "A-TEXTO"})
    t_p_lbl.set_placement((ix0 + 2.0, iy1 - 2.6), align=TextEntityAlignment.TOP_LEFT)
    t_p_val = psp.add_text(project_name.upper()[:34], height=val_h, dxfattribs={"layer": "A-TEXTO"})
    t_p_val.set_placement(((ix0 + split_x) / 2.0, iy0 + (iy1 - iy0) * 0.57), align=TextEntityAlignment.MIDDLE_CENTER)

    t_d_lbl = psp.add_text("DIRECCION :", height=lbl_h, dxfattribs={"layer": "A-TEXTO"})
    t_d_lbl.set_placement((ix0 + 2.0, iy0 + (iy1 - iy0) * 0.42), align=TextEntityAlignment.TOP_LEFT)
    t_d_val = psp.add_text((address or "-").upper()[:36], height=2.2, dxfattribs={"layer": "A-TEXTO"})
    t_d_val.set_placement(((ix0 + split_x) / 2.0, iy0 + (iy1 - iy0) * 0.18), align=TextEntityAlignment.MIDDLE_CENTER)

    # Right block top band (27% height): PROPIETARIO
    prop_y = iy1 - (iy1 - iy0) * 0.27
    psp.add_line((split_x, prop_y), (ix1, prop_y), dxfattribs={"layer": "A-DETALLES"})
    t_o_lbl = psp.add_text("PROPIETARIO :", height=lbl_h, dxfattribs={"layer": "A-TEXTO"})
    t_o_lbl.set_placement((split_x + 2.0, (prop_y + iy1) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)
    t_o_val = psp.add_text((owner or "-").upper()[:34], height=2.3, dxfattribs={"layer": "A-TEXTO"})
    t_o_val.set_placement((split_x + (ix1 - split_x) * 0.60, (prop_y + iy1) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

    # Right bottom band split into 3 columns: Meta (28%) | PLANO (52%) | LAMINA (20%)
    rw = ix1 - split_x
    col1_x = split_x + rw * 0.28
    col2_x = split_x + rw * 0.80
    psp.add_line((col1_x, iy0), (col1_x, prop_y), dxfattribs={"layer": "A-DETALLES"})
    psp.add_line((col2_x, iy0), (col2_x, prop_y), dxfattribs={"layer": "A-DETALLES"})

    # Column 1: 4 stacked rows (DISEÑO, DIGIT, ESCALA, FECHA)
    bh = prop_y - iy0
    row_h = bh / 4.0
    meta_rows = [
        ("DISENO :", designer),
        ("DIGIT :", drafter),
        ("ESCALA :", scale_text),
        ("FECHA :", date_str),
    ]
    for idx, (k, v) in enumerate(meta_rows):
        ry_top = prop_y - idx * row_h
        ry_bot = ry_top - row_h
        if idx > 0:
            psp.add_line((split_x, ry_top), (col1_x, ry_top), dxfattribs={"layer": "A-DETALLES"})
        tk = psp.add_text(k, height=1.55, dxfattribs={"layer": "A-TEXTO"})
        tk.set_placement((split_x + 1.5, (ry_top + ry_bot) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)
        tv = psp.add_text((v or "").upper()[:14], height=1.85, dxfattribs={"layer": "A-TEXTO"})
        tv.set_placement((col1_x - 1.5, (ry_top + ry_bot) / 2.0), align=TextEntityAlignment.MIDDLE_RIGHT)

    # Column 2: PLANO
    t_pl_lbl = psp.add_text("PLANO :", height=lbl_h, dxfattribs={"layer": "A-TEXTO"})
    t_pl_lbl.set_placement((col1_x + 2.0, prop_y - 2.2), align=TextEntityAlignment.TOP_LEFT)
    t_pl_val = psp.add_text(sheet_title.upper()[:30], height=2.25, dxfattribs={"layer": "A-TEXTO"})
    t_pl_val.set_placement(((col1_x + col2_x) / 2.0, (iy0 + prop_y) / 2.0 - 1.5), align=TextEntityAlignment.MIDDLE_CENTER)

    # Column 3: LAMINA + Huge Sheet Code (e.g. 01 / A-01)
    t_la_lbl = psp.add_text("LAMINA", height=lbl_h, dxfattribs={"layer": "A-TEXTO"})
    t_la_lbl.set_placement(((col2_x + ix1) / 2.0, prop_y - 2.2), align=TextEntityAlignment.TOP_CENTER)
    t_la_val = psp.add_text(sheet_code.upper()[:6], height=7.2, dxfattribs={"layer": "A-TEXTO"})
    t_la_val.set_placement(((col2_x + ix1) / 2.0, iy0 + bh * 0.42), align=TextEntityAlignment.MIDDLE_CENTER)


def build_master_project_dxf(
    plan_data: dict[str, Any],
    sections: list[dict[str, Any]],
    elevations: list[dict[str, Any]],
    dxf_path: Path,
    project_name: str = "DISENO INTERIOR",
    sheet_title: str = "PLANTA AMOBLADA Y CORTES",
    sheet_code: str = "01",
    layout_name: str = "A-01_LAMINA",
    paper_size: str = "A3",
    preferred_scale: int | None = 50,
    designer: str = "",
    drafter: str = "",
    owner: str = "",
    address: str = "",
    floor_finish_note: str = "Piso laminado / porcelanato",
    include_title_block: bool = True,
    include_wall_hatch: bool = True,
    include_furniture_labels: bool = False,
    use_clean_2d_blocks: bool = True,
    template_dxf_path: Path | None = None,
    extra_sheets: list[str] | None = None,
    ceiling_spec: dict[str, Any] | None = None,
    safety_spec: dict[str, Any] | None = None,
    npt_level: str = "+0.00",
    include_structural_axes: bool = True,
    finishes_schedule: list[dict[str, str]] | None = None,
    three_tier_dims: bool = True,
    rooms: list[dict[str, Any]] | None = None,
    stairs: list[dict[str, Any]] | None = None,
    run_overkill_join: bool = True,
) -> dict[str, Any]:
    """Build ONE unified Studio-Grade CAD document (Model Space + 1 or more Paper Space Layout tabs A3/A2/A1)."""
    dxf_path.parent.mkdir(parents=True, exist_ok=True)
    doc, used_template = load_or_create_dxf_document(template_dxf_path)
    _ensure_arch_standards(doc)
    ensure_arch_2d_blocks(doc)

    # Non-plotting layer for AutoCAD viewport clipping windows
    if "A-VIEWPORTS" not in doc.layers:
        vp_lyr = doc.layers.add("A-VIEWPORTS", color=8)
        vp_lyr.dxf.plot = 0

    msp = doc.modelspace()

    # 1. Populate Model Space (1:1 meters, Z=0) with generous 45 m spacing between views
    plan_box = _draw_plan_in_modelspace(
        msp=msp,
        plan_data=plan_data,
        room_name=project_name,
        floor_finish_note=floor_finish_note,
        sections=sections,
        include_wall_poche=include_wall_hatch,
        include_furniture_labels=include_furniture_labels,
        use_clean_2d_blocks=use_clean_2d_blocks,
        npt_level=npt_level,
        include_structural_axes=include_structural_axes,
        three_tier_dims=three_tier_dims,
        rooms=rooms,
        stairs=stairs,
    )

    secondary_boxes: list[dict[str, Any]] = []
    # 45 m spacing guarantees wide panoramic A3/A2/A1 viewports (1/50..1/100) never bleed adjacent views
    view_gap_m = 45.0
    cursor_x = plan_box["max_x"] + view_gap_m

    for idx, sec in enumerate(sections, start=1):
        lbl = str(sec.get("label") or f"S{idx}")
        box = _draw_section_or_elevation_in_modelspace(
            msp=msp,
            view_data=sec,
            origin_x=cursor_x,
            origin_y=0.0,
            title=f"{project_name} - CORTE {lbl}",
            is_section=True,
            npt_level=npt_level,
        )
        secondary_boxes.append(box)
        cursor_x = box["max_x"] + view_gap_m

    for elev in elevations:
        direction = str(elev.get("direction", "north")).upper()
        custom_title = elev.get("title") or f"{project_name} - ELEVACION MURO {direction}"
        box = _draw_section_or_elevation_in_modelspace(
            msp=msp,
            view_data=elev,
            origin_x=cursor_x,
            origin_y=0.0,
            title=custom_title,
            is_section=False,
            npt_level=npt_level,
        )
        secondary_boxes.append(box)
        cursor_x = box["max_x"] + view_gap_m

    # 2. Configure Primary Paper Space Layout (ISO A3 / A2 / A1 in mm)
    pw, ph = PAPER_SIZES_MM.get(paper_size.upper(), PAPER_SIZES_MM["A3"])
    clean_layout = layout_name.strip() or "A-01_LAMINA"
    if clean_layout in doc.layouts.names():
        psp = doc.layouts.get(clean_layout)
    elif "Layout1" in doc.layouts.names() and not used_template:
        doc.layouts.rename("Layout1", clean_layout)
        psp = doc.layouts.get(clean_layout)
    else:
        psp = doc.layouts.new(clean_layout)

    psp.page_setup(size=(pw, ph), margins=(10.0, 10.0, 10.0, 10.0), units="mm")

    m = 10.0
    bx0, by0, bx1, by1 = m, m, pw - m, ph - m
    usable_w = bx1 - bx0

    # Reserve bottom strip ONLY when Peruvian horizontal Membrete is enabled
    membrete_h = (32.0 if ph <= 320.0 else 38.0) if include_title_block else 0.0
    draw_y0 = by0 + (membrete_h + 4.0 if include_title_block else 0.0)
    draw_h = by1 - draw_y0

    viewports_summary: list[dict[str, Any]] = []
    vp_status_id = 2

    if secondary_boxes:
        top_h = round(draw_h * 0.56, 2)
        bot_h = round(draw_h - top_h, 2)
        top_y0 = draw_y0 + bot_h
        top_y1 = by1
    else:
        top_h = round(draw_h, 2)
        bot_h = 0.0
        top_y0 = draw_y0
        top_y1 = by1

    # --- Top Framed Cell: PLANTA ---
    psp.add_lwpolyline(
        [(bx0, top_y0), (bx1, top_y0), (bx1, top_y1), (bx0, top_y1), (bx0, top_y0)],
        dxfattribs={"layer": "A-DETALLES"},
    )
    title_band = 13.0
    plan_vp_w = usable_w - 8.0
    plan_vp_h = top_h - title_band - 4.0
    plan_vp_cx = (bx0 + bx1) / 2.0
    plan_vp_cy = top_y0 + title_band + plan_vp_h / 2.0

    plan_scale = pick_architectural_scale(
        plan_box["width_m"], plan_box["height_m"], plan_vp_w, plan_vp_h, preferred_scale=preferred_scale
    )
    plan_vh_m = round(plan_vp_h * plan_scale / 1000.0, 4)

    vp_plan = psp.add_viewport(
        center=(plan_vp_cx, plan_vp_cy),
        size=(plan_vp_w, plan_vp_h),
        view_center_point=plan_box["center"],
        view_height=plan_vh_m,
        dxfattribs={"layer": "A-VIEWPORTS"},
    )
    vp_plan.dxf.status = vp_status_id
    vp_plan.dxf.flags = 16384  # Display locked
    vp_status_id += 1

    # Minimalist North arrow inside top-left corner of Plan frame
    psp.add_blockref(
        "BLK_NORTE",
        insert=(bx0 + 11.0, top_y1 - 12.0),
        dxfattribs={"layer": "A-DETALLES", "xscale": 11.0, "yscale": 11.0, "zscale": 1.0},
    )

    _add_underlined_view_title(
        psp,
        right_x=bx1 - 8.0,
        base_y=top_y0 + 5.5,
        title=plan_box["name"],
        scale_label=f"ESC 1/{plan_scale}",
        title_h=3.2,
        scale_h=2.0,
        rule_len=min(95.0, usable_w * 0.35),
    )
    viewports_summary.append({"view": plan_box["name"], "kind": "plan", "scale": f"1/{plan_scale}"})

    # --- Bottom Row Framed Cells: Cortes & Elevations side-by-side ---
    n_sec = len(secondary_boxes)
    if n_sec > 0:
        col_w = usable_w / n_sec
        for idx, sbox in enumerate(secondary_boxes):
            cx0 = bx0 + idx * col_w
            cx1 = cx0 + col_w
            cy0 = draw_y0
            cy1 = top_y0

            psp.add_lwpolyline(
                [(cx0, cy0), (cx1, cy0), (cx1, cy1), (cx0, cy1), (cx0, cy0)],
                dxfattribs={"layer": "A-DETALLES"},
            )
            vp_w = col_w - 6.0
            vp_h = bot_h - title_band - 4.0
            vp_cx = (cx0 + cx1) / 2.0
            vp_cy = cy0 + title_band + vp_h / 2.0

            sec_scale = pick_architectural_scale(
                sbox["width_m"], sbox["height_m"], vp_w, vp_h, preferred_scale=preferred_scale
            )
            sec_vh_m = round(vp_h * sec_scale / 1000.0, 4)

            vp = psp.add_viewport(
                center=(vp_cx, vp_cy),
                size=(vp_w, vp_h),
                view_center_point=sbox["center"],
                view_height=sec_vh_m,
                dxfattribs={"layer": "A-VIEWPORTS"},
            )
            vp.dxf.status = vp_status_id
            vp.dxf.flags = 16384
            vp_status_id += 1

            _add_underlined_view_title(
                psp,
                right_x=cx1 - 6.0,
                base_y=cy0 + 5.2,
                title=sbox["name"],
                scale_label=f"ESC 1/{sec_scale}",
                title_h=2.8,
                scale_h=1.8,
                rule_len=min(75.0, col_w * 0.52),
            )
            viewports_summary.append({"view": sbox["name"], "kind": sbox["kind"], "scale": f"1/{sec_scale}"})

    # --- Optional Peruvian Architectural Horizontal Membrete (bottom-right) ---
    if include_title_block:
        mb_w = min(usable_w, 175.0 if pw <= 450.0 else 205.0)
        scales_used = sorted({v["scale"] for v in viewports_summary})
        scale_summary = scales_used[0] if len(scales_used) == 1 else "Indicada"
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
        left_strip_w = (bx1 - mb_w) - bx0 - 4.0
        if finishes_schedule and left_strip_w >= 120.0:
            draw_cuadro_de_acabados(
                space=psp,
                x0=bx0,
                y0=by0,
                width=min(left_strip_w, 215.0),
                finishes=finishes_schedule[:4],
            )

    # 3. Optional Extra Discipline Sheets inside the SAME `.dwg` (v0.7.0)
    extra_sheets_built: list[dict[str, Any]] = []
    if extra_sheets:
        from .multi_sheet import (
            add_carpentry_sheet,
            add_ceiling_rcp_sheet,
            add_safety_evacuation_sheet,
            normalize_extra_sheets,
        )

        codes = normalize_extra_sheets(extra_sheets)
        if "A-02" in codes:
            extra_sheets_built.append(
                add_ceiling_rcp_sheet(
                    doc=doc,
                    plan_data=plan_data,
                    project_name=project_name,
                    paper_size=paper_size,
                    preferred_scale=preferred_scale or 50,
                    include_title_block=include_title_block,
                    owner=owner,
                    address=address,
                    designer=designer,
                    drafter=drafter,
                    ceiling_spec=ceiling_spec,
                    row_y=-40.0,
                )
            )
        if "A-03" in codes:
            extra_sheets_built.append(
                add_carpentry_sheet(
                    doc=doc,
                    plan_data=plan_data,
                    elevations=elevations,
                    project_name=project_name,
                    paper_size=paper_size,
                    preferred_scale=25,
                    include_title_block=include_title_block,
                    owner=owner,
                    address=address,
                    designer=designer,
                    drafter=drafter,
                    row_y=-80.0,
                )
            )
        if "S-01" in codes:
            extra_sheets_built.append(
                add_safety_evacuation_sheet(
                    doc=doc,
                    plan_data=plan_data,
                    project_name=project_name,
                    paper_size=paper_size,
                    preferred_scale=preferred_scale or 50,
                    include_title_block=include_title_block,
                    owner=owner,
                    address=address,
                    designer=designer,
                    drafter=drafter,
                    safety_spec=safety_spec,
                    row_y=-120.0,
                )
            )

    cleanup_stats: dict[str, int] | None = None
    if run_overkill_join:
        cleanup_stats = cleanup_modelspace_lines(msp, tol=0.002, join=True)

    all_layouts = [clean_layout] + [s["layout_name"] for s in extra_sheets_built]
    doc.saveas(str(dxf_path))
    return {
        "dxf_path": str(dxf_path),
        "layout_name": clean_layout,
        "all_layouts": all_layouts,
        "paper_size": paper_size.upper(),
        "sheet_code": sheet_code.upper(),
        "include_title_block": include_title_block,
        "use_clean_2d_blocks": use_clean_2d_blocks,
        "blocks_inserted": plan_box.get("blocks_inserted", 0),
        "used_template": used_template,
        "template_dxf_path": str(template_dxf_path) if used_template and template_dxf_path else None,
        "cleanup_stats": cleanup_stats,
        "model_views": [plan_box] + secondary_boxes,
        "paper_viewports": viewports_summary,
        "extra_sheets": extra_sheets_built,
    }
