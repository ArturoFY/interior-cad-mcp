"""Automated CAD Visual QA Renderer & Architectural Sheet Auditor (v0.6.0).

Renders DXF (Model Space AND Paper Space Layouts with calibrated Viewports) directly to crisp
high-resolution PNG previews using only `ezdxf` + `Pillow` (zero matplotlib / C++ build deps),
and renders PDF sheets via `pymupdf`.

Also audits sheets programmatically for:
  - Text-to-text bounding-box collisions (overlapping labels/titles)
  - Empty or uncalibrated Paper Space viewports
  - Out-of-bounds Paper Space clipping
  - Architectural standards compliance (A-MUROS, ARCH_METROS, dimensions, blocks)
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf
from PIL import Image, ImageDraw, ImageFont

try:
    import pymupdf
except ImportError:  # pragma: no cover
    pymupdf = None  # type: ignore[assignment]


# Architectural 3-tone + studio accent palette (RGB + relative stroke width in px at 2200px)
LAYER_STYLE: dict[str, tuple[tuple[int, int, int], int]] = {
    "A-MUROS": ((15, 15, 15), 3),
    "A-MUROS-POCHE": ((18, 18, 18), 1),
    "A-PUERTAS-VENTANAS": ((45, 45, 45), 2),
    "A-CARPINTERIA": ((78, 78, 78), 2),
    "A-MOBILIARIO": ((165, 165, 165), 1),
    "A-ILUMINACION": ((110, 110, 110), 1),
    "A-COTAS": ((90, 90, 90), 1),
    "A-TEXTO": ((20, 20, 20), 1),
    "A-CORTES": ((25, 25, 25), 2),
    "A-DETALLES": ((40, 40, 40), 1),
    "A-MEMBRETE-MARCO": ((198, 139, 44), 3),
    "A-VIEWPORTS": ((210, 210, 210), 1),
    "A-COTAS-DET": ((30, 30, 30), 1),
    "A-EJES": ((145, 145, 145), 1),
    "A-CIELO-RASO": ((85, 85, 85), 2),
    "A-LED-PERFIL": ((220, 140, 40), 2),
    "A-SEGURIDAD": ((200, 38, 38), 2),
    "A-SEGURIDAD-RUTA": ((24, 148, 66), 3),
}


def _layer_color_and_width(doc: Any, layer_name: str) -> tuple[tuple[int, int, int], int]:
    up = (layer_name or "0").upper()
    if up in LAYER_STYLE:
        return LAYER_STYLE[up]
    try:
        if layer_name in doc.layers:
            lyr = doc.layers.get(layer_name)
            tc = lyr.dxf.get("true_color", None)
            if tc is not None:
                r = (tc >> 16) & 255
                g = (tc >> 8) & 255
                b = tc & 255
                # If white on white paper, invert to dark charcoal
                if r > 235 and g > 235 and b > 235:
                    return ((30, 30, 30), 1)
                return ((r, g, b), 1)
    except Exception:
        pass
    return ((45, 45, 45), 1)


def _load_font(size_px: int) -> Any:
    sz = max(7, int(round(size_px)))
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, sz)
            except Exception:
                pass
    return ImageFont.load_default()


def _iter_render_entities(space: Any, max_depth: int = 2) -> list[tuple[Any, str]]:
    """Yield `(entity, effective_layer)` flattening INSERT and DIMENSION virtual entities."""
    out: list[tuple[Any, str]] = []

    def _walk(ent: Any, inherited_layer: str, depth: int) -> None:
        etype = ent.dxftype()
        own_lyr = str(getattr(ent.dxf, "layer", "0"))
        eff_lyr = inherited_layer if own_lyr == "0" else own_lyr

        if etype in ("INSERT", "DIMENSION") and depth < max_depth:
            try:
                for ve in ent.virtual_entities():
                    _walk(ve, eff_lyr, depth + 1)
                return
            except Exception:
                return
        out.append((ent, eff_lyr))

    for e in space:
        _walk(e, str(getattr(e.dxf, "layer", "0")), 0)
    return out


def _compute_space_bbox(entities: list[tuple[Any, str]]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for ent, _ in entities:
        et = ent.dxftype()
        if et == "LINE":
            xs.extend([ent.dxf.start.x, ent.dxf.end.x])
            ys.extend([ent.dxf.start.y, ent.dxf.end.y])
        elif et == "LWPOLYLINE":
            for x, y in ent.get_points("xy"):
                xs.append(x)
                ys.append(y)
        elif et == "CIRCLE":
            c, r = ent.dxf.center, float(ent.dxf.radius)
            xs.extend([c.x - r, c.x + r])
            ys.extend([c.y - r, c.y + r])
        elif et == "ARC":
            c, r = ent.dxf.center, float(ent.dxf.radius)
            xs.extend([c.x - r, c.x + r])
            ys.extend([c.y - r, c.y + r])
        elif et == "TEXT":
            p = ent.get_placement()[1] if hasattr(ent, "get_placement") else ent.dxf.insert
            xs.append(p.x)
            ys.append(p.y)
        elif et == "VIEWPORT":
            c = ent.dxf.center
            hw = float(ent.dxf.width) / 2.0
            hh = float(ent.dxf.height) / 2.0
            xs.extend([c.x - hw, c.x + hw])
            ys.extend([c.y - hh, c.y + hh])
    if not xs:
        return (0.0, 0.0, 10.0, 10.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _draw_entities_to_canvas(
    draw: ImageDraw.ImageDraw,
    doc: Any,
    entities: list[tuple[Any, str]],
    world_to_px: Any,
    scale_px_per_unit: float,
    skip_layers: set[str] | None = None,
) -> None:
    skip = {s.upper() for s in (skip_layers or set())}
    font_cache: dict[int, Any] = {}

    def _font(px: int) -> Any:
        key = max(7, min(72, px))
        if key not in font_cache:
            font_cache[key] = _load_font(key)
        return font_cache[key]

    # Pass 1: HATCH fills first so lines stay crisp on top
    for ent, lyr in entities:
        if lyr.upper() in skip or ent.dxftype() != "HATCH":
            continue
        col, _ = _layer_color_and_width(doc, lyr)
        try:
            for path in ent.paths:
                pts = []
                if hasattr(path, "vertices"):
                    pts = [world_to_px(v[0], v[1]) for v in path.vertices]
                elif hasattr(path, "edges"):
                    for edge in path.edges:
                        if hasattr(edge, "start"):
                            pts.append(world_to_px(edge.start.x, edge.start.y))
                if len(pts) >= 3:
                    draw.polygon(pts, fill=col)
        except Exception:
            pass

    # Pass 2: Geometry strokes (LINE, LWPOLYLINE, CIRCLE, ARC)
    for ent, lyr in entities:
        if lyr.upper() in skip:
            continue
        et = ent.dxftype()
        col, lw = _layer_color_and_width(doc, lyr)
        if et == "LINE":
            p1 = world_to_px(ent.dxf.start.x, ent.dxf.start.y)
            p2 = world_to_px(ent.dxf.end.x, ent.dxf.end.y)
            draw.line([p1, p2], fill=col, width=lw)
        elif et == "LWPOLYLINE":
            raw = list(ent.get_points("xy"))
            if len(raw) >= 2:
                pts = [world_to_px(x, y) for x, y in raw]
                if ent.closed and pts[0] != pts[-1]:
                    pts.append(pts[0])
                draw.line(pts, fill=col, width=lw)
        elif et == "CIRCLE":
            c = ent.dxf.center
            r = float(ent.dxf.radius)
            p0 = world_to_px(c.x - r, c.y + r)
            p1 = world_to_px(c.x + r, c.y - r)
            draw.ellipse([p0[0], p0[1], p1[0], p1[1]], outline=col, width=lw)
        elif et == "ARC":
            c = ent.dxf.center
            r = float(ent.dxf.radius)
            a0 = float(ent.dxf.start_angle)
            a1 = float(ent.dxf.end_angle)
            sweep = (a1 - a0) % 360.0
            if sweep < 0.1:
                sweep = 360.0
            steps = max(10, int(sweep / 6.0))
            pts = []
            for i in range(steps + 1):
                rad = math.radians(a0 + sweep * i / steps)
                pts.append(world_to_px(c.x + r * math.cos(rad), c.y + r * math.sin(rad)))
            draw.line(pts, fill=col, width=lw)

    # Pass 3: TEXT & MTEXT on top
    for ent, lyr in entities:
        if lyr.upper() in skip:
            continue
        et = ent.dxftype()
        if et not in ("TEXT", "MTEXT"):
            continue
        txt = ent.plain_text() if et == "MTEXT" else str(ent.dxf.text)
        txt = " ".join(txt.split()).strip()
        if not txt:
            continue
        col, _ = _layer_color_and_width(doc, lyr)
        h_world = float(getattr(ent.dxf, "height", getattr(ent.dxf, "char_height", 0.1)) or 0.1)
        px_h = int(round(h_world * scale_px_per_unit))
        if px_h < 5:
            continue
        fnt = _font(px_h)
        if et == "TEXT":
            align, pt, _ = ent.get_placement()
            px, py = world_to_px(pt.x, pt.y)
            al_name = str(align)
            anchor = "mm"
            if "RIGHT" in al_name:
                anchor = "rm" if "MIDDLE" in al_name else ("rb" if "BOTTOM" in al_name else "rt")
            elif "LEFT" in al_name:
                anchor = "lm" if "MIDDLE" in al_name else ("lb" if "BOTTOM" in al_name else "lt")
            elif "TOP" in al_name:
                anchor = "mt"
            elif "BOTTOM" in al_name:
                anchor = "mb"
            try:
                draw.text((px, py), txt, fill=col, font=fnt, anchor=anchor)
            except Exception:
                draw.text((px, py), txt, fill=col, font=fnt)
        else:
            ins = ent.dxf.insert
            px, py = world_to_px(ins.x, ins.y)
            draw.text((px, py), txt, fill=col, font=fnt)


def render_dxf_to_png(
    dxf_path: Path,
    output_png_path: Path,
    layout_name: str | None = None,
    width_px: int = 2200,
) -> dict[str, Any]:
    """Render a DXF file (Paper Space Layout with live calibrated Viewports, or Model Space) to PNG."""
    src = Path(dxf_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"DXF file not found: {src}")
    out_png = Path(output_png_path).expanduser().resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.readfile(str(src))
    msp = doc.modelspace()
    msp_entities = _iter_render_entities(msp)

    # Pick layout: explicit > first Paper Space layout > Model
    target_layout = layout_name
    if not target_layout:
        paper_names = [n for n in doc.layouts.names() if n.lower() != "model"]
        target_layout = paper_names[0] if paper_names else "Model"

    is_paper = target_layout.lower() != "model" and target_layout in doc.layouts.names()

    if is_paper:
        psp = doc.layouts.get(target_layout)
        psp_entities = _iter_render_entities(psp)
        min_x, min_y, max_x, max_y = _compute_space_bbox(psp_entities)
        # Expand slightly to sheet boundaries (typically 0..420 x 0..297 mm)
        min_x = min(0.0, min_x - 5.0)
        min_y = min(0.0, min_y - 5.0)
        max_x = max(max_x + 10.0, 200.0)
        max_y = max(max_y + 10.0, 150.0)

        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)
        scale = width_px / span_x
        height_px = max(400, int(round(span_y * scale)))

        img = Image.new("RGB", (width_px, height_px), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        def p_to_px(x: float, y: float) -> tuple[float, float]:
            return ((x - min_x) * scale, (max_y - y) * scale)

        # Render every Paper Space VIEWPORT onto its own cropped offscreen canvas and paste cleanly
        viewports_rendered = 0
        for ent in psp:
            if ent.dxftype() != "VIEWPORT":
                continue
            status = int(getattr(ent.dxf, "status", 0) or 0)
            if status <= 1:
                continue  # status=1 is AutoCAD's overall paper-space viewport
            vp_w = float(ent.dxf.width)
            vp_h = float(ent.dxf.height)
            vh = float(ent.dxf.view_height)
            if vp_w <= 0 or vp_h <= 0 or vh <= 0:
                continue
            vc = ent.dxf.view_center_point
            vw = vh * (vp_w / vp_h)

            c = ent.dxf.center
            px0, py0 = p_to_px(c.x - vp_w / 2.0, c.y + vp_h / 2.0)
            px1, py1 = p_to_px(c.x + vp_w / 2.0, c.y - vp_h / 2.0)
            cw = max(10, int(round(px1 - px0)))
            ch = max(10, int(round(py1 - py0)))

            vp_img = Image.new("RGB", (cw, ch), (255, 255, 255))
            vp_draw = ImageDraw.Draw(vp_img)
            m_scale = ch / vh
            m_min_x = vc.x - vw / 2.0
            m_max_y = vc.y + vh / 2.0

            def m_to_vp(mx: float, my: float) -> tuple[float, float]:
                return ((mx - m_min_x) * m_scale, (m_max_y - my) * m_scale)

            _draw_entities_to_canvas(vp_draw, doc, msp_entities, m_to_vp, m_scale, skip_layers={"A-VIEWPORTS"})
            img.paste(vp_img, (int(round(px0)), int(round(py0))))
            viewports_rendered += 1

        # Draw Paper Space frames, titles, North arrow, and Membrete on top
        _draw_entities_to_canvas(draw, doc, psp_entities, p_to_px, scale, skip_layers={"A-VIEWPORTS"})
        img.save(str(out_png), "PNG")
        return {
            "png_path": str(out_png),
            "space_rendered": target_layout,
            "is_paper_space": True,
            "width_px": width_px,
            "height_px": height_px,
            "viewports_rendered": viewports_rendered,
        }

    # Model Space render
    min_x, min_y, max_x, max_y = _compute_space_bbox(msp_entities)
    pad = max(0.5, max(max_x - min_x, max_y - min_y) * 0.04)
    min_x -= pad
    min_y -= pad
    max_x += pad
    max_y += pad
    span_x = max(0.5, max_x - min_x)
    span_y = max(0.5, max_y - min_y)
    scale = width_px / span_x
    height_px = max(400, min(3200, int(round(span_y * scale))))
    scale = min(scale, height_px / span_y)

    img = Image.new("RGB", (width_px, height_px), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    def m_to_px(x: float, y: float) -> tuple[float, float]:
        return ((x - min_x) * scale, (max_y - y) * scale)

    _draw_entities_to_canvas(draw, doc, msp_entities, m_to_px, scale)
    img.save(str(out_png), "PNG")
    return {
        "png_path": str(out_png),
        "space_rendered": "Model",
        "is_paper_space": False,
        "width_px": width_px,
        "height_px": height_px,
        "viewports_rendered": 0,
    }


def render_pdf_to_png(
    pdf_path: Path,
    output_png_path: Path,
    page_index: int = 0,
    dpi: int = 180,
) -> dict[str, Any]:
    """Render an exported AutoCAD PDF page to PNG for Visual QA inspection."""
    if pymupdf is None:
        raise RuntimeError("PyMuPDF (pymupdf) is required to render PDF sheets to PNG.")
    src = Path(pdf_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"PDF file not found: {src}")
    out_png = Path(output_png_path).expanduser().resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(str(src))
    try:
        if page_index < 0 or page_index >= len(doc):
            raise ValueError(f"page_index {page_index} out of range ({len(doc)} pages).")
        page = doc[page_index]
        pix = page.get_pixmap(dpi=dpi)
        pix.save(str(out_png))
        return {
            "png_path": str(out_png),
            "page_index": page_index,
            "width_px": pix.width,
            "height_px": pix.height,
            "dpi": dpi,
        }
    finally:
        doc.close()


def _text_boxes_in_space(space: Any) -> list[dict[str, Any]]:
    boxes: list[dict[str, Any]] = []
    for ent in space:
        et = ent.dxftype()
        if et not in ("TEXT", "MTEXT"):
            continue
        txt = ent.plain_text() if et == "MTEXT" else str(ent.dxf.text)
        txt = " ".join(txt.split()).strip()
        if not txt:
            continue
        h = float(getattr(ent.dxf, "height", getattr(ent.dxf, "char_height", 0.1)) or 0.1)
        w = max(h * 0.6, len(txt) * h * 0.56)
        if et == "TEXT":
            align, pt, _ = ent.get_placement()
            al = str(align)
            x, y = pt.x, pt.y
            x0 = x - w if "RIGHT" in al else (x - w / 2.0 if "CENTER" in al else x)
            y0 = y - h if "TOP" in al else (y - h / 2.0 if "MIDDLE" in al else y)
        else:
            ins = ent.dxf.insert
            x0, y0 = ins.x, ins.y - h
        boxes.append(
            {
                "text": txt,
                "x0": x0,
                "y0": y0,
                "x1": x0 + w,
                "y1": y0 + h,
                "layer": str(getattr(ent.dxf, "layer", "0")),
            }
        )
    return boxes


def _detect_box_overlaps(boxes: list[dict[str, Any]], shrink: float = 0.08) -> list[dict[str, Any]]:
    overlaps: list[dict[str, Any]] = []
    n = len(boxes)
    for i in range(n):
        a = boxes[i]
        aw, ah = a["x1"] - a["x0"], a["y1"] - a["y0"]
        ax0, ax1 = a["x0"] + aw * shrink, a["x1"] - aw * shrink
        ay0, ay1 = a["y0"] + ah * shrink, a["y1"] - ah * shrink
        for j in range(i + 1, n):
            b = boxes[j]
            bw, bh = b["x1"] - b["x0"], b["y1"] - b["y0"]
            bx0, bx1 = b["x0"] + bw * shrink, b["x1"] - bw * shrink
            by0, by1 = b["y0"] + bh * shrink, b["y1"] - bh * shrink
            if ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0:
                overlaps.append(
                    {
                        "text_a": a["text"],
                        "text_b": b["text"],
                        "at": [round((ax0 + ax1) / 2.0, 2), round((ay0 + ay1) / 2.0, 2)],
                    }
                )
    return overlaps


def audit_dxf_quality(
    dxf_path: Path,
    layout_name: str | None = None,
    preview_png_path: Path | None = None,
    width_px: int = 2200,
) -> dict[str, Any]:
    """Run automated architectural QA checks + render PNG preview of a DXF sheet."""
    src = Path(dxf_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"DXF file not found: {src}")

    doc = ezdxf.readfile(str(src))
    msp = doc.modelspace()

    issues: list[dict[str, Any]] = []
    score = 100

    # 1. Standards check
    has_muros = "A-MUROS" in doc.layers
    has_dimstyle = "ARCH_METROS" in doc.dimstyles
    dim_count = sum(1 for e in msp if e.dxftype() == "DIMENSION")
    hatch_count = sum(1 for e in msp if e.dxftype() == "HATCH")
    block_inserts = sum(1 for e in msp if e.dxftype() == "INSERT")

    if not has_muros:
        issues.append({"severity": "WARN", "code": "MISSING_A_MUROS", "message": "Layer A-MUROS is missing."})
        score -= 10
    if not has_dimstyle:
        issues.append({"severity": "WARN", "code": "MISSING_ARCH_METROS", "message": "DimStyle ARCH_METROS is missing."})
        score -= 10
    if dim_count == 0:
        issues.append({"severity": "WARN", "code": "NO_DIMENSIONS", "message": "No DIMENSION entities found in Model Space."})
        score -= 15

    # 2. Text overlaps in Model Space
    msp_overlaps = _detect_box_overlaps(_text_boxes_in_space(msp))
    if msp_overlaps:
        issues.append(
            {
                "severity": "WARN",
                "code": "MODEL_TEXT_OVERLAP",
                "count": len(msp_overlaps),
                "samples": msp_overlaps[:6],
                "message": f"{len(msp_overlaps)} overlapping text label pair(s) in Model Space.",
            }
        )
        score -= min(25, len(msp_overlaps) * 5)

    # 3. Paper Space Layout checks (viewports & text overlaps)
    paper_names = [n for n in doc.layouts.names() if n.lower() != "model"]
    target_layout = layout_name if (layout_name and layout_name in doc.layouts.names()) else (paper_names[0] if paper_names else None)

    vp_count = 0
    empty_vps = 0
    psp_overlaps: list[dict[str, Any]] = []

    if target_layout and target_layout.lower() != "model":
        psp = doc.layouts.get(target_layout)
        psp_overlaps = _detect_box_overlaps(_text_boxes_in_space(psp))
        if psp_overlaps:
            issues.append(
                {
                    "severity": "WARN",
                    "code": "PAPER_TEXT_OVERLAP",
                    "count": len(psp_overlaps),
                    "samples": psp_overlaps[:6],
                    "message": f"{len(psp_overlaps)} overlapping text pair(s) in Paper Space '{target_layout}'.",
                }
            )
            score -= min(25, len(psp_overlaps) * 5)

        msp_ents = _iter_render_entities(msp)
        m_min_x, m_min_y, m_max_x, m_max_y = _compute_space_bbox(msp_ents)
        for ent in psp:
            if ent.dxftype() != "VIEWPORT":
                continue
            if int(getattr(ent.dxf, "status", 0) or 0) <= 1:
                continue
            vp_count += 1
            vh = float(ent.dxf.view_height)
            vw = vh * (float(ent.dxf.width) / max(1e-3, float(ent.dxf.height)))
            vc = ent.dxf.view_center_point
            # Check intersection with model bounding box
            if (vc.x + vw / 2.0 < m_min_x) or (vc.x - vw / 2.0 > m_max_x) or (vc.y + vh / 2.0 < m_min_y) or (vc.y - vh / 2.0 > m_max_y):
                empty_vps += 1
        if empty_vps > 0:
            issues.append(
                {
                    "severity": "FAIL",
                    "code": "EMPTY_VIEWPORT",
                    "count": empty_vps,
                    "message": f"{empty_vps} viewport(s) in '{target_layout}' point outside Model Space geometry.",
                }
            )
            score -= 25 * empty_vps

    score = max(0, score)
    status = "FAIL" if any(i["severity"] == "FAIL" for i in issues) or score < 60 else ("WARN" if issues else "PASS")

    render_info = None
    if preview_png_path is not None:
        render_info = render_dxf_to_png(
            dxf_path=src,
            output_png_path=preview_png_path,
            layout_name=target_layout or "Model",
            width_px=width_px,
        )

    return {
        "dxf_path": str(src),
        "layout_audited": target_layout or "Model",
        "status": status,
        "qa_score": score,
        "metrics": {
            "has_A_MUROS": has_muros,
            "has_ARCH_METROS": has_dimstyle,
            "dimensions_count": dim_count,
            "poche_hatches": hatch_count,
            "cad_block_inserts": block_inserts,
            "paper_viewports": vp_count,
            "model_text_overlaps": len(msp_overlaps),
            "paper_text_overlaps": len(psp_overlaps),
        },
        "issues": issues,
        "preview_png": render_info,
    }


def audit_all_layouts(
    dxf_path: Path,
    output_dir: Path,
    base_slug: str,
    width_px: int = 1800,
) -> dict[str, Any]:
    """Audit and render PNG previews for EVERY Paper Space Layout tab inside a multi-sheet DXF."""
    src = Path(dxf_path).expanduser().resolve()
    doc = ezdxf.readfile(str(src))
    paper_names = [n for n in doc.layouts.names() if n.lower() != "model"]
    if not paper_names:
        paper_names = ["Model"]

    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for lname in paper_names:
        safe_l = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in lname)
        png_p = output_dir / f"{base_slug}_{safe_l}_qa.png"
        results.append(
            audit_dxf_quality(
                dxf_path=src,
                layout_name=lname,
                preview_png_path=png_p,
                width_px=width_px,
            )
        )

    statuses = {r["status"] for r in results}
    overall = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")
    avg_score = round(sum(r["qa_score"] for r in results) / len(results), 1)
    return {
        "dxf_path": str(src),
        "overall_status": overall,
        "average_qa_score": avg_score,
        "layouts_count": len(results),
        "layouts": results,
    }
