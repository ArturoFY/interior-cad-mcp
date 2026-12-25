"""Unified single-DWG Master Architectural Sheet builder (Model Space + Paper Space Layout).

Places in ONE single CAD document:
  - Model Space (1:1 meters, Z=0):
      1. Detailed 2D Furnished Floorplan with architectural Section Cut Lines (A-A', B-B', ...)
      2. Architectural Section Cuts (horizontal & vertical) with cut poché + projected background
      3. Interior Focal Elevations (TV wall, kitchen, closets, etc.)
  - Paper Space Layout (ISO A3/A2/A1 in mm):
      - Architectural border + Cajetín (title block)
      - Calibrated, display-locked AutoCAD VIEWPORTs at exact architectural scales (1:25, 1:50, 1:75...)
        framing Plan, Sections, and Elevations cleanly on one sheet ready to plot to PDF.
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment

from .autocad_client import ARCH_DIMSTYLE_NAME, _ensure_arch_standards, _wall_rect_poly

STANDARD_SCALES = [20, 25, 40, 50, 75, 100, 125, 150, 200, 250]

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
    padding_ratio: float = 1.15,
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


def _draw_plan_in_modelspace(
    msp: Any,
    plan_data: dict[str, Any],
    room_title: str,
    subtitle: str,
    sections: list[dict[str, Any]],
    include_wall_hatch: bool = True,
    include_furniture_labels: bool = True,
) -> dict[str, Any]:
    """Draw the detailed 2D floorplan + section cut lines at origin in Model Space and return its full bbox."""
    walls = plan_data.get("walls") or []
    furniture = plan_data.get("furniture") or []
    overall = plan_data.get("overall_bounds_2d") or {
        "min_x": 0.0,
        "min_y": 0.0,
        "max_x": 4.0,
        "max_y": 3.5,
    }

    wall_segments = 0
    openings_drawn = 0
    detail_segments = 0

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
                    if include_wall_hatch:
                        h = msp.add_hatch(dxfattribs={"layer": "A-HATCH"})
                        h.set_pattern_fill("ANSI31", scale=0.04)
                        h.paths.add_polyline_path(poly[:-1], is_closed=True)
                    wall_segments += 1

                o_kind = op.get("kind", "door")
                o_width = max(0.05, o_end - o_start)
                if o_kind == "window":
                    w_poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, o_start, o_end, half_t)
                    msp.add_lwpolyline(w_poly, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
                    for off in (-half_t * 0.25, half_t * 0.25):
                        p_a = (x1 + ux * o_start + nx * off, y1 + uy * o_start + ny * off)
                        p_b = (x1 + ux * o_end + nx * off, y1 + uy * o_end + ny * off)
                        msp.add_line(p_a, p_b, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
                else:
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
                openings_drawn += 1
                cursor = max(cursor, o_end)

            if length - cursor > 0.01:
                poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, cursor, length, half_t)
                msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
                if include_wall_hatch:
                    h = msp.add_hatch(dxfattribs={"layer": "A-HATCH"})
                    h.set_pattern_fill("ANSI31", scale=0.04)
                    h.paths.add_polyline_path(poly[:-1], is_closed=True)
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
            wall_segments += 1

    # Furniture with real projected detail edges
    furniture_drawn = 0
    for item in furniture:
        tag = str(item.get("tag", "")).upper()
        name_up = str(item.get("name", "")).upper()
        if "CARPINT" in tag or "TV" in name_up or "LISTON" in name_up:
            layer = "A-CARPINTERIA"
        elif "ILUM" in tag or "LAMPARA" in name_up:
            layer = "A-ILUMINACION"
        elif "VANO" in tag or "PUERTA" in name_up or "VENTANA" in name_up:
            layer = "A-PUERTAS-VENTANAS"
        else:
            layer = "A-MOBILIARIO"

        segs = item.get("segments_2d") or []
        poly_raw = item.get("polygon_2d") or []
        bb = item.get("bbox_2d") or {}

        if segs:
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
            cx = (bb["min_x"] + bb["max_x"]) / 2.0
            cy = (bb["min_y"] + bb["max_y"]) / 2.0
        else:
            continue

        furniture_drawn += 1
        if include_furniture_labels:
            w_m = float(item.get("width_m") or 0.5)
            d_m = float(item.get("depth_m") or 0.5)
            skip_label = (
                "ALFOMBRA" in name_up
                or "ZOCALO" in name_up
                or "FOSEADO" in name_up
                or "COJIN" in name_up
                or "MANIJA" in name_up
                or min(w_m, d_m) < 0.25
            )
            if not skip_label and max(w_m, d_m) >= 0.45:
                short_name = str(item.get("name") or "").replace("_", " ").strip()[:18].upper()
                if short_name:
                    txt_h = round(min(0.072, max(0.045, min(w_m, d_m) * 0.11)), 3)
                    t = msp.add_text(short_name, height=txt_h, dxfattribs={"layer": "A-TEXTO"})
                    t.set_placement((cx, cy), align=TextEntityAlignment.MIDDLE_CENTER)

    # Architectural Section Cut Lines on the Floorplan (A-A' horizontal, B-B' vertical, etc.)
    min_x = float(overall["min_x"])
    min_y = float(overall["min_y"])
    max_x = float(overall["max_x"])
    max_y = float(overall["max_y"])
    mid_x = (min_x + max_x) / 2.0

    for sec in sections:
        _draw_section_cut_line_on_plan(msp, min_x, min_y, max_x, max_y, sec)

    # Exterior dimensions outside walls (offset 0.48 m so cut bubbles at 0.85 m never collide)
    d_top = msp.add_aligned_dim(
        p1=(min_x, max_y),
        p2=(max_x, max_y),
        distance=0.45,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_top.render()

    d_left = msp.add_aligned_dim(
        p1=(min_x, min_y),
        p2=(min_x, max_y),
        distance=0.45,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_left.render()

    # Clean title below plan (leaving room for any vertical cut bubble)
    title_y = min_y - 1.10
    t_main = msp.add_text(room_title.upper(), height=0.14, dxfattribs={"layer": "A-TEXTO"})
    t_main.set_placement((mid_x, title_y), align=TextEntityAlignment.MIDDLE_CENTER)
    t_sub = msp.add_text(subtitle.upper(), height=0.08, dxfattribs={"layer": "A-TEXTO"})
    t_sub.set_placement((mid_x, title_y - 0.22), align=TextEntityAlignment.MIDDLE_CENTER)

    # Full visual extents including cut bubbles, dims, and title
    full_min_x = min_x - 1.10
    full_max_x = max_x + 1.10
    full_min_y = title_y - 0.40
    full_max_y = max_y + 1.10

    return {
        "name": room_title,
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
        "detail_segments": detail_segments,
    }


def _draw_section_cut_line_on_plan(
    msp: Any,
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    sec: dict[str, Any],
) -> None:
    """Draw architectural dash-dot section cut line with end bubbles and look-direction arrows."""
    orientation = str(sec.get("orientation", "horizontal")).lower()
    look_dir = str(sec.get("look_direction", "north" if orientation == "horizontal" else "east")).lower()
    cut_c = float(sec.get("cut_coord_m", (min_y + max_y) / 2.0 if orientation == "horizontal" else (min_x + max_x) / 2.0))
    raw_lbl = str(sec.get("label") or ("A-A'" if orientation == "horizontal" else "B-B'"))
    parts = [p.strip() for p in raw_lbl.split("-") if p.strip()]
    lbl_start = parts[0] if parts else "A"
    lbl_end = parts[1] if len(parts) > 1 else f"{lbl_start}'"

    ext = 0.72
    bubble_r = 0.16
    arrow_len = 0.24

    if orientation == "horizontal":
        x0 = min_x - ext
        x1 = max_x + ext
        msp.add_line((x0, cut_c), (x1, cut_c), dxfattribs={"layer": "A-EJES", "linetype": "DASHDOT"})
        dy = arrow_len if look_dir == "north" else -arrow_len
        for bx, txt in ((x0 - bubble_r, lbl_start), (x1 + bubble_r, lbl_end)):
            msp.add_circle((bx, cut_c), radius=bubble_r, dxfattribs={"layer": "A-DETALLES"})
            t = msp.add_text(txt, height=0.11, dxfattribs={"layer": "A-TEXTO"})
            t.set_placement((bx, cut_c), align=TextEntityAlignment.MIDDLE_CENTER)
        # Direction ticks at ends pointing toward viewing side
        for ax in (x0, x1):
            msp.add_line((ax, cut_c), (ax, cut_c + dy), dxfattribs={"layer": "A-DETALLES"})
            # Small arrowhead
            tip_y = cut_c + dy
            sign = 1.0 if dy > 0 else -1.0
            msp.add_lwpolyline(
                [(ax - 0.07, tip_y - 0.10 * sign), (ax, tip_y), (ax + 0.07, tip_y - 0.10 * sign)],
                dxfattribs={"layer": "A-DETALLES"},
            )
    else:
        y0 = min_y - ext
        y1 = max_y + ext
        msp.add_line((cut_c, y0), (cut_c, y1), dxfattribs={"layer": "A-EJES", "linetype": "DASHDOT"})
        dx = arrow_len if look_dir == "east" else -arrow_len
        for by, txt in ((y1 + bubble_r, lbl_start), (y0 - bubble_r, lbl_end)):
            msp.add_circle((cut_c, by), radius=bubble_r, dxfattribs={"layer": "A-DETALLES"})
            t = msp.add_text(txt, height=0.11, dxfattribs={"layer": "A-TEXTO"})
            t.set_placement((cut_c, by), align=TextEntityAlignment.MIDDLE_CENTER)
        for ay in (y0, y1):
            msp.add_line((cut_c, ay), (cut_c + dx, ay), dxfattribs={"layer": "A-DETALLES"})
            tip_x = cut_c + dx
            sign = 1.0 if dx > 0 else -1.0
            msp.add_lwpolyline(
                [(tip_x - 0.10 * sign, ay - 0.07), (tip_x, ay), (tip_x - 0.10 * sign, ay + 0.07)],
                dxfattribs={"layer": "A-DETALLES"},
            )


def _draw_section_or_elevation_in_modelspace(
    msp: Any,
    view_data: dict[str, Any],
    origin_x: float,
    origin_y: float,
    title: str,
    subtitle: str,
    is_section: bool = True,
) -> dict[str, Any]:
    """Draw a flat 2D architectural section or elevation at (origin_x, origin_y) in Model Space."""
    items = view_data.get("items") or []
    overall = view_data.get("overall_bounds_2d") or {
        "min_u": 0.0,
        "max_u": 4.0,
        "min_v": 0.0,
        "max_v": 2.6,
    }

    segments_drawn = 0
    for item in items:
        tag = str(item.get("tag", "")).upper()
        name_up = str(item.get("name", "")).upper()
        is_cut = bool(item.get("is_cut"))

        if is_cut or "MURO" in tag or "PISO" in tag or "TECHO" in tag:
            layer = "A-MUROS"
        elif "VANO" in tag or "PUERTA" in tag or "VENTANA" in tag:
            layer = "A-PUERTAS-VENTANAS"
        elif "CARPINT" in tag or "TV" in name_up or "LISTON" in name_up:
            layer = "A-CARPINTERIA"
        elif "ILUM" in tag or "LAMPARA" in name_up:
            layer = "A-ILUMINACION"
        else:
            layer = "A-MOBILIARIO"

        for seg in item.get("segments_2d") or []:
            if len(seg) == 4:
                msp.add_line(
                    (origin_x + float(seg[0]), origin_y + float(seg[1])),
                    (origin_x + float(seg[2]), origin_y + float(seg[3])),
                    dxfattribs={"layer": layer},
                )
                segments_drawn += 1

        # Add subtle poché hatch to sliced structural walls/slabs in sections
        if is_section and is_cut and item.get("bbox_2d"):
            bb = item["bbox_2d"]
            u0 = origin_x + float(bb["min_u"])
            u1 = origin_x + float(bb["max_u"])
            v0 = origin_y + float(bb["min_v"])
            v1 = origin_y + float(bb["max_v"])
            if (u1 - u0) >= 0.05 and (v1 - v0) >= 0.05:
                # Only hatch thin cut sections (walls <= 0.35m wide OR slabs <= 0.35m high)
                if (u1 - u0) <= 0.35 or (v1 - v0) <= 0.35:
                    h = msp.add_hatch(dxfattribs={"layer": "A-HATCH"})
                    h.set_pattern_fill("ANSI31", scale=0.04)
                    h.paths.add_polyline_path(
                        [(u0, v0), (u1, v0), (u1, v1), (u0, v1)],
                        is_closed=True,
                    )

    min_u = origin_x + float(overall["min_u"])
    max_u = origin_x + float(overall["max_u"])
    min_v = origin_y + float(overall["min_v"])
    max_v = origin_y + float(overall["max_v"])
    mid_u = (min_u + max_u) / 2.0

    # Finished floor baseline (N.P.T. ±0.00)
    floor_y = origin_y
    msp.add_line((min_u - 0.35, floor_y), (max_u + 0.35, floor_y), dxfattribs={"layer": "A-EJES"})
    t_npt = msp.add_text("N.P.T. ±0.00", height=0.075, dxfattribs={"layer": "A-TEXTO"})
    t_npt.set_placement((max_u + 0.42, floor_y + 0.04), align=TextEntityAlignment.MIDDLE_LEFT)

    # Ceiling reference mark if room height is visible
    clear_h = max_v - floor_y
    if clear_h >= 2.0:
        ncr_val = round(clear_h, 2)
        t_ncr = msp.add_text(f"N.T.T. +{ncr_val:.2f}", height=0.07, dxfattribs={"layer": "A-TEXTO"})
        t_ncr.set_placement((max_u + 0.42, max_v - 0.04), align=TextEntityAlignment.MIDDLE_LEFT)

    # Exterior dimensions (width above, total height left)
    d_top = msp.add_aligned_dim(
        p1=(min_u, max_v),
        p2=(max_u, max_v),
        distance=0.40,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_top.render()

    d_left = msp.add_aligned_dim(
        p1=(min_u, floor_y),
        p2=(min_u, max_v),
        distance=0.40,
        dimstyle=ARCH_DIMSTYLE_NAME,
        dxfattribs={"layer": "A-COTAS"},
    )
    d_left.render()

    title_y = min_v - 0.48
    t_main = msp.add_text(title.upper(), height=0.13, dxfattribs={"layer": "A-TEXTO"})
    t_main.set_placement((mid_u, title_y), align=TextEntityAlignment.MIDDLE_CENTER)
    t_sub = msp.add_text(subtitle.upper(), height=0.075, dxfattribs={"layer": "A-TEXTO"})
    t_sub.set_placement((mid_u, title_y - 0.20), align=TextEntityAlignment.MIDDLE_CENTER)

    full_min_x = min_u - 0.85
    full_max_x = max_u + 1.35
    full_min_y = title_y - 0.35
    full_max_y = max_v + 0.80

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


def build_master_project_dxf(
    plan_data: dict[str, Any],
    sections: list[dict[str, Any]],
    elevations: list[dict[str, Any]],
    dxf_path: Path,
    project_name: str = "PROYECTO DE DISENO INTERIOR",
    sheet_title: str = "PLANTA AMOBLADA, CORTES Y ELEVACION",
    sheet_code: str = "A-01",
    layout_name: str = "A-01_LAMINA",
    paper_size: str = "A3",
    preferred_scale: int | None = 50,
    designer: str = "ARQUITECTURA E INTERIORISMO",
    include_wall_hatch: bool = True,
    include_furniture_labels: bool = True,
) -> dict[str, Any]:
    """Build ONE unified CAD document with Model Space (Plan + Cuts + Elevations) & Paper Space Layout (Viewports + Cajetín)."""
    dxf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2018", setup=True)
    _ensure_arch_standards(doc)

    # Non-plotting layer for Paper Space viewports so viewport frames stay invisible on PDF plot
    if "A-VIEWPORTS" not in doc.layers:
        vp_lyr = doc.layers.add("A-VIEWPORTS", color=8)
        vp_lyr.dxf.plot = 0

    msp = doc.modelspace()

    # 1. Populate Model Space cleanly with generous spacing (6.0 m gaps) so viewports never overlap adjacent views
    plan_box = _draw_plan_in_modelspace(
        msp=msp,
        plan_data=plan_data,
        room_title=f"PLANTA DE DISTRIBUCION - {project_name}",
        subtitle="COTAS EN METROS",
        sections=sections,
        include_wall_hatch=include_wall_hatch,
        include_furniture_labels=include_furniture_labels,
    )

    secondary_boxes: list[dict[str, Any]] = []
    cursor_x = plan_box["max_x"] + 6.0

    for idx, sec in enumerate(sections, start=1):
        lbl = str(sec.get("label") or f"S{idx}")
        look = str(sec.get("look_direction", "")).upper()
        box = _draw_section_or_elevation_in_modelspace(
            msp=msp,
            view_data=sec,
            origin_x=cursor_x,
            origin_y=0.0,
            title=f"CORTE {lbl}",
            subtitle=f"VISTA HACIA {look}  |  COTAS EN METROS",
            is_section=True,
        )
        secondary_boxes.append(box)
        cursor_x = box["max_x"] + 6.0

    for elev in elevations:
        direction = str(elev.get("direction", "north")).upper()
        custom_title = elev.get("title") or f"ELEVACION INTERIOR - MURO {direction}"
        box = _draw_section_or_elevation_in_modelspace(
            msp=msp,
            view_data=elev,
            origin_x=cursor_x,
            origin_y=0.0,
            title=custom_title,
            subtitle="COTAS EN METROS",
            is_section=False,
        )
        secondary_boxes.append(box)
        cursor_x = box["max_x"] + 6.0

    # 2. Configure Paper Space Layout (ISO A3 / A2 / A1 in mm)
    pw, ph = PAPER_SIZES_MM.get(paper_size.upper(), PAPER_SIZES_MM["A3"])
    clean_layout = layout_name.strip() or "A-01_LAMINA"
    if "Layout1" in doc.layouts.names():
        doc.layouts.rename("Layout1", clean_layout)
        psp = doc.layouts.get(clean_layout)
    elif clean_layout in doc.layouts.names():
        psp = doc.layouts.get(clean_layout)
    else:
        psp = doc.layouts.new(clean_layout)

    psp.page_setup(size=(pw, ph), margins=(10.0, 10.0, 10.0, 10.0), units="mm")

    # Outer paper reference & inner architectural border (10 mm margin)
    m = 10.0
    psp.add_lwpolyline([(0, 0), (pw, 0), (pw, ph), (0, ph), (0, 0)], dxfattribs={"layer": "A-EJES"})
    bx0, by0, bx1, by1 = m, m, pw - m, ph - m
    psp.add_lwpolyline([(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1), (bx0, by0)], dxfattribs={"layer": "A-DETALLES"})

    # Cajetín (Title Block) in bottom-right corner (mm)
    cb_w = 165.0 if pw <= 450.0 else 190.0
    cb_h = 36.0 if ph <= 320.0 else 42.0
    cx0, cy0, cx1, cy1 = bx1 - cb_w, by0, bx1, by0 + cb_h

    psp.add_lwpolyline([(cx0, cy0), (cx1, cy0), (cx1, cy1), (cx0, cy1), (cx0, cy0)], dxfattribs={"layer": "A-DETALLES"})
    row1_y = cy0 + cb_h * 0.62
    row2_y = cy0 + cb_h * 0.30
    code_x = cx1 - cb_w * 0.22
    psp.add_line((cx0, row1_y), (code_x, row1_y), dxfattribs={"layer": "A-DETALLES"})
    psp.add_line((cx0, row2_y), (code_x, row2_y), dxfattribs={"layer": "A-DETALLES"})
    psp.add_line((code_x, cy0), (code_x, cy1), dxfattribs={"layer": "A-DETALLES"})

    # Viewport Layout Grid inside (bx0..bx1, by0..by1)
    gap = 4.0
    usable_w = bx1 - bx0
    usable_h = by1 - by0
    viewports_summary: list[dict[str, Any]] = []
    vp_status_id = 2

    if secondary_boxes:
        left_w = round(usable_w * 0.52 - gap, 2)
        right_x0 = bx0 + left_w + gap
        right_w = round(bx1 - right_x0, 2)
        right_y0 = cy1 + gap
        right_h = round(by1 - right_y0, 2)
    else:
        left_w = round(usable_w, 2)
        right_x0, right_w, right_y0, right_h = 0.0, 0.0, 0.0, 0.0

    # Primary Viewport (Left): Floorplan
    plan_vp_w = left_w - 4.0
    plan_vp_h = usable_h - 4.0 if secondary_boxes else (by1 - cy1 - 8.0)
    plan_vp_cx = bx0 + left_w / 2.0
    plan_vp_cy = (by0 + by1) / 2.0 if secondary_boxes else (cy1 + by1) / 2.0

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

    t_ps = psp.add_text(f"PLANTA  |  ESC. 1:{plan_scale}", height=2.6, dxfattribs={"layer": "A-TEXTO"})
    t_ps.set_placement((plan_vp_cx - plan_vp_w / 2.0 + 3.0, plan_vp_cy - plan_vp_h / 2.0 + 3.5), align=TextEntityAlignment.MIDDLE_LEFT)
    viewports_summary.append({"view": plan_box["name"], "kind": "plan", "scale": f"1:{plan_scale}"})

    # Secondary Viewports (Right column stacked evenly above Cajetín): Sections + Elevations
    n_sec = len(secondary_boxes)
    if n_sec > 0:
        cell_h = (right_h - gap * (n_sec - 1)) / n_sec
        for idx, sbox in enumerate(secondary_boxes):
            # Stack top-to-bottom
            slot_top = by1 - idx * (cell_h + gap)
            slot_bot = slot_top - cell_h
            vp_w = right_w - 2.0
            vp_h = cell_h - 2.0
            vp_cx = right_x0 + right_w / 2.0
            vp_cy = (slot_bot + slot_top) / 2.0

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

            # Subtle cell divider + scale tag
            t_lbl = psp.add_text(
                f"{sbox['name'].upper()[:26]}  |  ESC. 1:{sec_scale}",
                height=2.4,
                dxfattribs={"layer": "A-TEXTO"},
            )
            t_lbl.set_placement((vp_cx - vp_w / 2.0 + 3.0, vp_cy - vp_h / 2.0 + 3.0), align=TextEntityAlignment.MIDDLE_LEFT)
            viewports_summary.append({"view": sbox["name"], "kind": sbox["kind"], "scale": f"1:{sec_scale}"})

    # Cajetín text (Paper Space mm)
    scales_used = sorted({v["scale"] for v in viewports_summary})
    scale_text = " / ".join(scales_used)
    today = date.today().isoformat()

    t_proj = psp.add_text(project_name.upper()[:36], height=4.0, dxfattribs={"layer": "A-TEXTO"})
    t_proj.set_placement((cx0 + 3.5, (row1_y + cy1) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

    t_sheet = psp.add_text(sheet_title.upper()[:42], height=2.9, dxfattribs={"layer": "A-TEXTO"})
    t_sheet.set_placement((cx0 + 3.5, (row2_y + row1_y) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

    t_meta = psp.add_text(
        f"{designer.upper()[:20]} | ESC {scale_text} | {today}",
        height=2.2,
        dxfattribs={"layer": "A-TEXTO"},
    )
    t_meta.set_placement((cx0 + 3.5, (cy0 + row2_y) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

    t_code = psp.add_text(sheet_code.upper()[:8], height=6.0, dxfattribs={"layer": "A-TEXTO"})
    t_code.set_placement(((code_x + cx1) / 2.0, (cy0 + cy1) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

    doc.saveas(str(dxf_path))
    return {
        "dxf_path": str(dxf_path),
        "layout_name": clean_layout,
        "paper_size": paper_size.upper(),
        "sheet_code": sheet_code.upper(),
        "model_views": [plan_box] + secondary_boxes,
        "paper_viewports": viewports_summary,
    }
