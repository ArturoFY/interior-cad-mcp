"""AutoCAD 2024 Windows COM connector + clean flat 2D (Z=0) architectural plan builder."""

from __future__ import annotations

import math
import platform
import time
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment

# Standard interior architecture CAD layers (ACI color index, lineweight in 1/100 mm)
INTERIOR_LAYERS: dict[str, dict[str, Any]] = {
    "A-MUROS": {"color": 7, "lineweight": 35, "description": "Muros estructurales y perimetrales"},
    "A-MUROS-BAJOS": {"color": 8, "lineweight": 25, "description": "Tabiques y muros bajos"},
    "A-PUERTAS-VENTANAS": {"color": 4, "lineweight": 18, "description": "Vanos, carpintería de puertas y ventanas"},
    "A-MOBILIARIO": {"color": 3, "lineweight": 15, "description": "Mobiliario fijo y móvil"},
    "A-CARPINTERIA": {"color": 30, "lineweight": 18, "description": "Detalles de melamina, closets y cocina"},
    "A-ILUMINACION": {"color": 2, "lineweight": 13, "description": "Luminarias, interruptores y circuitos"},
    "A-COTAS": {"color": 1, "lineweight": 13, "description": "Acotado general y parcial"},
    "A-TEXTO": {"color": 7, "lineweight": 15, "description": "Nombres de ambientes y notas técnicas"},
    "A-EJES": {"color": 9, "lineweight": 9, "description": "Ejes constructivos"},
    "A-HATCH": {"color": 253, "lineweight": 9, "description": "Sombreados de pisos y muros"},
    "A-DETALLES": {"color": 5, "lineweight": 20, "description": "Llamados de detalle y cortes"},
}

ARCH_DIMSTYLE_NAME = "ARCH_METROS"
ARCH_DIMSTYLE_ATTRIBS: dict[str, Any] = {
    "dimtxt": 0.09,     # 9 cm modelspace -> ~1.8 mm at 1:50 scale
    "dimasz": 0.06,     # 6 cm arrow size
    "dimdec": 2,        # 2 exact decimal places (4.00, 3.50, 0.90)
    "dimrnd": 0.01,     # 1 cm precision (ezdxf xround treats 0.0 as integer rounding!)
    "dimzin": 0,        # Keep trailing zeros (4.00)
    "dimexo": 0.05,     # Extension line offset
    "dimexe": 0.06,     # Extension line overshoot
    "dimgap": 0.04,     # Gap between dimension line and text
    "dimtad": 1,        # Text centered above dimension line
    "dimtih": 0,        # Align text with dimension line
    "dimtoh": 0,        # Align text with dimension line outside
    "dimclrd": 1,       # Red dim line
    "dimclre": 1,       # Red extension lines
    "dimclrt": 1,       # Red dim text
    "dimscale": 1.0,    # 1:1 meters
    "dimdsep": ord("."),
}


class AutoCADError(RuntimeError):
    """Raised when AutoCAD COM or DXF operations fail."""


def _ensure_arch_standards(doc: ezdxf.document.Drawing) -> None:
    """Configure meter units, architectural layers, and proportional ARCH_METROS dimstyle."""
    doc.header["$INSUNITS"] = 6  # Meters
    doc.header["$LUNITS"] = 2    # Decimal
    doc.header["$LUPREC"] = 2    # 2 decimal precision

    for name, spec in INTERIOR_LAYERS.items():
        if name not in doc.layers:
            doc.layers.add(
                name=name,
                color=spec["color"],
                lineweight=spec["lineweight"],
            )

    if ARCH_DIMSTYLE_NAME not in doc.dimstyles:
        doc.dimstyles.new(ARCH_DIMSTYLE_NAME, dxfattribs=ARCH_DIMSTYLE_ATTRIBS)
    else:
        ds = doc.dimstyles.get(ARCH_DIMSTYLE_NAME)
        for k, v in ARCH_DIMSTYLE_ATTRIBS.items():
            ds.dxf.set(k, v)


def _wall_rect_poly(
    x1: float, y1: float, ux: float, uy: float, nx: float, ny: float, s0: float, s1: float, half_t: float
) -> list[tuple[float, float]]:
    ax, ay = x1 + ux * s0, y1 + uy * s0
    bx, by = x1 + ux * s1, y1 + uy * s1
    return [
        (ax - nx * half_t, ay - ny * half_t),
        (bx - nx * half_t, by - ny * half_t),
        (bx + nx * half_t, by + ny * half_t),
        (ax + nx * half_t, ay + ny * half_t),
        (ax - nx * half_t, ay - ny * half_t),
    ]


class AutoCADClient:
    """Bridges to live AutoCAD 2024 on Windows (COM) and clean 2D DXF authoring via ezdxf."""

    def _get_com_app(self) -> Any:
        if platform.system() != "Windows":
            raise AutoCADError(
                "Live AutoCAD COM automation requires Windows with AutoCAD 2024 installed. "
                "Use DXF tools (ezdxf) on non-Windows environments."
            )
        try:
            import pythoncom  # type: ignore[import-not-found]
            import win32com.client  # type: ignore[import-not-found]
        except ImportError as exc:
            raise AutoCADError(
                "pywin32 is not installed. Run: pip install pywin32"
            ) from exc

        # FastMCP runs sync tools inside worker threads; COM must be initialized per thread.
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass

        try:
            return win32com.client.GetActiveObject("AutoCAD.Application")
        except Exception:
            try:
                app = win32com.client.Dispatch("AutoCAD.Application")
                app.Visible = True
                return app
            except Exception as exc:
                raise AutoCADError(
                    f"Could not connect to AutoCAD 2024 COM server: {exc}"
                ) from exc

    def status(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "platform": platform.system(),
            "ezdxf_available": True,
            "live_autocad_connected": False,
        }
        if platform.system() == "Windows":
            try:
                app = self._get_com_app()
                info["live_autocad_connected"] = True
                info["autocad_version"] = getattr(app, "Version", "unknown")
                doc = app.ActiveDocument
                info["active_document"] = getattr(doc, "Name", "")
            except Exception as exc:
                info["com_note"] = str(exc)
        else:
            info["com_note"] = "Headless DXF mode active (non-Windows host)."
        return info

    def setup_layers_dxf(self, dxf_path: Path) -> dict[str, Any]:
        dxf_path.parent.mkdir(parents=True, exist_ok=True)
        if dxf_path.exists():
            doc = ezdxf.readfile(str(dxf_path))
        else:
            doc = ezdxf.new("R2018", setup=True)
        _ensure_arch_standards(doc)
        doc.saveas(str(dxf_path))
        return {
            "dxf_path": str(dxf_path),
            "dimstyle": ARCH_DIMSTYLE_NAME,
            "total_standard_layers": len(INTERIOR_LAYERS),
        }

    def build_2d_plan_from_sketchup(
        self,
        plan_data: dict[str, Any],
        dxf_path: Path,
        room_title: str = "PLANTA DE DISTRIBUCION AMOBLADA",
        subtitle: str = "ESCALA 1:50  |  COTAS EN METROS",
        include_wall_hatch: bool = True,
        include_furniture_labels: bool = True,
    ) -> dict[str, Any]:
        """Build a crisp flat 2D (Z=0) architectural plan DXF from SketchUp `extract_2d_plan` JSON."""
        dxf_path.parent.mkdir(parents=True, exist_ok=True)
        doc = ezdxf.new("R2018", setup=True)
        _ensure_arch_standards(doc)
        msp = doc.modelspace()

        walls = plan_data.get("walls") or []
        furniture = plan_data.get("furniture") or []
        overall = plan_data.get("overall_bounds_2d")

        wall_segments_drawn = 0
        openings_drawn = 0

        # 1. Draw flat 2D walls split cleanly around door/window openings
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
                        wall_segments_drawn += 1

                    # Draw clean 2D architectural door or window symbol
                    o_kind = op.get("kind", "door")
                    o_width = max(0.05, o_end - o_start)
                    if o_kind == "window":
                        # Outer sill/frame box + center glass double line
                        w_poly = _wall_rect_poly(x1, y1, ux, uy, nx, ny, o_start, o_end, half_t)
                        msp.add_lwpolyline(w_poly, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
                        for off in (-half_t * 0.25, half_t * 0.25):
                            p_a = (x1 + ux * o_start + nx * off, y1 + uy * o_start + ny * off)
                            p_b = (x1 + ux * o_end + nx * off, y1 + uy * o_end + ny * off)
                            msp.add_line(p_a, p_b, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
                    else:
                        # Door: hinge at o_start on +normal face, 90-degree leaf + arc
                        hinge = (x1 + ux * o_start + nx * half_t, y1 + uy * o_start + ny * half_t)
                        leaf_tip = (hinge[0] + nx * o_width, hinge[1] + ny * o_width)
                        msp.add_line(hinge, leaf_tip, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
                        start_ang = math.degrees(math.atan2(uy, ux))
                        end_ang = start_ang + 90.0
                        msp.add_arc(
                            center=hinge,
                            radius=o_width,
                            start_angle=start_ang,
                            end_angle=end_ang,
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
                    wall_segments_drawn += 1
            else:
                segs = w.get("segments_2d") or []
                if segs:
                    for seg in segs:
                        msp.add_line(
                            (float(seg[0]), float(seg[1])),
                            (float(seg[2]), float(seg[3])),
                            dxfattribs={"layer": "A-MUROS"},
                        )
                    wall_segments_drawn += 1
                else:
                    bb = w.get("bbox_2d")
                    if bb:
                        poly = [
                            (bb["min_x"], bb["min_y"]),
                            (bb["max_x"], bb["min_y"]),
                            (bb["max_x"], bb["max_y"]),
                            (bb["min_x"], bb["max_y"]),
                            (bb["min_x"], bb["min_y"]),
                        ]
                        msp.add_lwpolyline(poly, dxfattribs={"layer": "A-MUROS"})
                        if include_wall_hatch:
                            h = msp.add_hatch(dxfattribs={"layer": "A-HATCH"})
                            h.set_pattern_fill("ANSI31", scale=0.04)
                            h.paths.add_polyline_path(poly[:-1], is_closed=True)
                        wall_segments_drawn += 1

        # 2. Draw flat 2D furniture & carpentry linework with proportional non-overflow labels
        furniture_drawn = 0
        for item in furniture:
            segs = item.get("segments_2d") or []
            poly_raw = item.get("polygon_2d")
            bb = item.get("bbox_2d") or {}
            tag = str(item.get("tag", "")).upper()
            name_up = str(item.get("name", "")).upper()

            if "VANO" in tag or "PUERTA" in name_up or "VENTANA" in name_up:
                layer = "A-PUERTAS-VENTANAS"
            elif "CARPINT" in tag:
                layer = "A-CARPINTERIA"
            elif "ILUM" in tag or "LAMP" in name_up:
                layer = "A-ILUMINACION"
            elif "ALFOMBRA" in name_up:
                layer = "A-HATCH"
            else:
                layer = "A-MOBILIARIO"

            if segs:
                for seg in segs:
                    msp.add_line(
                        (float(seg[0]), float(seg[1])),
                        (float(seg[2]), float(seg[3])),
                        dxfattribs={"layer": layer},
                    )
                if bb:
                    cx = (float(bb["min_x"]) + float(bb["max_x"])) / 2.0
                    cy = (float(bb["min_y"]) + float(bb["max_y"])) / 2.0
                else:
                    xs = [float(s[0]) for s in segs] + [float(s[2]) for s in segs]
                    ys = [float(s[1]) for s in segs] + [float(s[3]) for s in segs]
                    cx = (min(xs) + max(xs)) / 2.0
                    cy = (min(ys) + max(ys)) / 2.0
            elif poly_raw and len(poly_raw) >= 3:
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
                # Label only main furniture pieces cleanly (skip thin frames/rugs/openings that overlap)
                skip_label = (
                    layer == "A-PUERTAS-VENTANAS"
                    or "ALFOMBRA" in name_up
                    or "PANEL" in name_up
                    or "ZOCALO" in name_up
                    or "MANIJA" in name_up
                    or min(w_m, d_m) < 0.25
                )
                if not skip_label and max(w_m, d_m) >= 0.45:
                    raw_name = str(item.get("name") or "").replace("_", " ").strip()
                    short_name = raw_name[:18].upper()
                    if short_name:
                        txt_h = round(min(0.072, max(0.045, min(w_m, d_m) * 0.11)), 3)
                        t = msp.add_text(
                            short_name,
                            height=txt_h,
                            dxfattribs={"layer": "A-TEXTO"},
                        )
                        t.set_placement((cx, cy), align=TextEntityAlignment.MIDDLE_CENTER)

        # 3. Exterior-only dimension chains + clean title block below the plan
        dims_drawn = 0
        if overall:
            min_x = float(overall["min_x"])
            min_y = float(overall["min_y"])
            max_x = float(overall["max_x"])
            max_y = float(overall["max_y"])
            mid_x = (min_x + max_x) / 2.0

            # Outer total width (top) and total depth (left), cleanly outside walls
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
            dims_drawn += 2

            # Clean title & subtitle positioned below the exterior south wall (never overlapping)
            title_y = min_y - 0.55
            t_main = msp.add_text(
                room_title.upper(),
                height=0.14,
                dxfattribs={"layer": "A-TEXTO"},
            )
            t_main.set_placement((mid_x, title_y), align=TextEntityAlignment.MIDDLE_CENTER)

            t_sub = msp.add_text(
                subtitle.upper(),
                height=0.08,
                dxfattribs={"layer": "A-TEXTO"},
            )
            t_sub.set_placement((mid_x, title_y - 0.22), align=TextEntityAlignment.MIDDLE_CENTER)

        doc.saveas(str(dxf_path))
        return {
            "dxf_path": str(dxf_path),
            "dimstyle": ARCH_DIMSTYLE_NAME,
            "walls_segments": wall_segments_drawn,
            "openings": openings_drawn,
            "furniture": furniture_drawn,
            "dimensions": dims_drawn,
        }

    def add_plan_elements_dxf(
        self,
        dxf_path: Path,
        rectangles: list[dict[str, Any]] | None = None,
        lines: list[dict[str, Any]] | None = None,
        labels: list[dict[str, Any]] | None = None,
        dimensions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Author 2D interior plan geometry, room labels, and metric ARCH_METROS dimensions into DXF."""
        self.setup_layers_dxf(dxf_path)
        doc = ezdxf.readfile(str(dxf_path))
        _ensure_arch_standards(doc)
        msp = doc.modelspace()

        counts = {"rectangles": 0, "lines": 0, "labels": 0, "dimensions": 0}

        for rect in rectangles or []:
            x = float(rect["x"])
            y = float(rect["y"])
            w = float(rect["width"])
            d = float(rect["depth"])
            layer = rect.get("layer", "A-MOBILIARIO")
            if layer not in doc.layers:
                doc.layers.add(layer)
            pts = [(x, y), (x + w, y), (x + w, y + d), (x, y + d), (x, y)]
            msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
            counts["rectangles"] += 1

        for ln in lines or []:
            layer = ln.get("layer", "A-MUROS")
            if layer not in doc.layers:
                doc.layers.add(layer)
            msp.add_line(
                (float(ln["x1"]), float(ln["y1"])),
                (float(ln["x2"]), float(ln["y2"])),
                dxfattribs={"layer": layer},
            )
            counts["lines"] += 1

        for lbl in labels or []:
            layer = lbl.get("layer", "A-TEXTO")
            if layer not in doc.layers:
                doc.layers.add(layer)
            height = float(lbl.get("height", 0.10))
            t = msp.add_text(
                str(lbl["text"]),
                height=height,
                dxfattribs={"layer": layer},
            )
            t.set_placement((float(lbl["x"]), float(lbl["y"])), align=TextEntityAlignment.MIDDLE_CENTER)
            counts["labels"] += 1

        for dim in dimensions or []:
            layer = dim.get("layer", "A-COTAS")
            if layer not in doc.layers:
                doc.layers.add(layer)
            p1 = (float(dim["x1"]), float(dim["y1"]))
            p2 = (float(dim["x2"]), float(dim["y2"]))
            dist = float(dim.get("offset", 0.45))
            d_ent = msp.add_aligned_dim(
                p1=p1,
                p2=p2,
                distance=dist,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": layer},
            )
            d_ent.render()
            counts["dimensions"] += 1

        doc.saveas(str(dxf_path))
        return {"dxf_path": str(dxf_path), "dimstyle": ARCH_DIMSTYLE_NAME, "added": counts}

    def open_dxf_in_autocad(self, dxf_path: Path) -> dict[str, Any]:
        if not dxf_path.exists():
            raise AutoCADError(f"DXF/DWG file not found: {dxf_path}")
        app = self._get_com_app()
        app.Visible = True
        doc = app.Documents.Open(str(dxf_path.resolve()))
        time.sleep(0.5)
        doc.SendCommand("-VIEW _TOP _VSCURRENT _2 _ZOOM _E ")
        time.sleep(0.3)
        try:
            app.ZoomExtents()
        except Exception:
            pass
        return {
            "opened_in_autocad": True,
            "document_name": doc.Name,
            "path": str(dxf_path.resolve()),
        }

    def insert_plan_into_active_dwg(
        self,
        plan_path: Path,
        insert_x: float = 0.0,
        insert_y: float = 0.0,
        explode: bool = True,
    ) -> dict[str, Any]:
        """Insert a clean 2D DXF/DWG plan directly into the currently open AutoCAD 2024 drawing."""
        if not plan_path.exists():
            raise AutoCADError(f"Plan file not found: {plan_path}")
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]

        app = self._get_com_app()
        app.Visible = True
        try:
            doc = app.ActiveDocument
        except Exception:
            doc = app.Documents.Open(str(plan_path.resolve()))
            time.sleep(0.5)
            doc.SendCommand("-VIEW _TOP _VSCURRENT _2 _ZOOM _E ")
            return {
                "inserted_into_active_dwg": True,
                "active_document": doc.Name,
                "source_file": str(plan_path.resolve()),
                "exploded": False,
            }

        # If the active drawing is an empty default DrawingN.dwg, open DXF natively so ARCH_METROS & hatches stay 100% intact
        try:
            is_empty_default = doc.ModelSpace.Count == 0 and doc.Name.lower().startswith("drawing")
        except Exception:
            is_empty_default = False

        if is_empty_default and insert_x == 0.0 and insert_y == 0.0:
            doc = app.Documents.Open(str(plan_path.resolve()))
            time.sleep(0.5)
            doc.SendCommand("-VIEW _TOP _VSCURRENT _2 _ZOOM _E ")
            try:
                app.ZoomExtents()
            except Exception:
                pass
            return {
                "inserted_into_active_dwg": True,
                "active_document": doc.Name,
                "source_file": str(plan_path.resolve()),
                "exploded": False,
                "opened_natively": True,
            }

        pt = win32com.client.VARIANT(
            pythoncom.VT_ARRAY | pythoncom.VT_R8,
            [float(insert_x), float(insert_y), 0.0],
        )
        block_ref = doc.ModelSpace.InsertBlock(pt, str(plan_path.resolve()), 1.0, 1.0, 1.0, 0.0)
        exploded = False
        if explode:
            try:
                block_ref.Explode()
                block_ref.Delete()
                exploded = True
            except Exception:
                exploded = False

        doc.SendCommand("-VIEW _TOP _VSCURRENT _2 _ZOOM _E ")
        try:
            app.ZoomExtents()
        except Exception:
            pass
        return {
            "inserted_into_active_dwg": True,
            "active_document": doc.Name,
            "source_file": str(plan_path.resolve()),
            "exploded": exploded,
        }

    def save_active_as_dwg(self, dwg_path: Path) -> dict[str, Any]:
        """Save the active AutoCAD 2024 document natively as a .dwg file."""
        if dwg_path.suffix.lower() != ".dwg":
            dwg_path = dwg_path.with_suffix(".dwg")
        dwg_path.parent.mkdir(parents=True, exist_ok=True)
        app = self._get_com_app()
        doc = app.ActiveDocument
        try:
            # 64 = ac2018_dwg (native AutoCAD 2018–2024 DWG format)
            doc.SaveAs(str(dwg_path.resolve()), 64)
        except Exception:
            doc.SaveAs(str(dwg_path.resolve()))
        return {
            "saved_dwg": True,
            "path": str(dwg_path.resolve()),
            "document_name": doc.Name,
        }

    def setup_layers_live(self) -> dict[str, Any]:
        app = self._get_com_app()
        doc = app.ActiveDocument
        created = []
        for name, spec in INTERIOR_LAYERS.items():
            try:
                layer = doc.Layers.Add(name)
                layer.color = int(spec["color"])
                created.append(name)
            except Exception:
                pass
        return {"active_document": doc.Name, "layers_configured": created}

    def send_command_live(self, command: str) -> dict[str, Any]:
        app = self._get_com_app()
        doc = app.ActiveDocument
        cmd = command if command.endswith((" ", "\n")) else f"{command}\n"
        doc.SendCommand(cmd)
        return {"active_document": doc.Name, "sent": command}
