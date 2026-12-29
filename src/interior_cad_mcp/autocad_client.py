"""AutoCAD 2024 Windows COM connector + clean flat 2D (Z=0) architectural plan builder."""

from __future__ import annotations

import math
import platform
import time
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment

# Studio Architectural 3-Tone Layer Standard (TrueColor RGB + lineweight in 1/100 mm)
# Prints crisp black cut walls/slabs, dark carpentry, soft light-gray loose furniture,
# soft gray exterior tick dimensions, and warm amber membrete accent frame.
INTERIOR_LAYERS: dict[str, dict[str, Any]] = {
    "A-MUROS": {"color": 7, "lineweight": 35, "description": "Muros estructurales y losas cortadas"},
    "A-MUROS-POCHE": {"color": 7, "lineweight": 13, "description": "Relleno solido negro de muros y losas cortadas"},
    "A-MUROS-BAJOS": {"color": 8, "rgb": (95, 95, 95), "lineweight": 25, "description": "Tabiques y muros bajos"},
    "A-PUERTAS-VENTANAS": {"color": 8, "rgb": (75, 75, 75), "lineweight": 18, "description": "Vanos, puertas y ventanas"},
    "A-CARPINTERIA": {"color": 7, "rgb": (55, 55, 55), "lineweight": 18, "description": "Carpinteria fija, melamina, closets, cielo raso"},
    "A-MOBILIARIO": {"color": 9, "rgb": (168, 168, 168), "lineweight": 13, "description": "Mobiliario movil y fondo en gris arquitectonico suave"},
    "A-ILUMINACION": {"color": 9, "rgb": (150, 150, 150), "lineweight": 9, "description": "Luminarias, spots y cielo raso"},
    "A-COTAS": {"color": 8, "rgb": (125, 125, 125), "lineweight": 9, "description": "Cadenas exteriores de acotado (parcial y total)"},
    "A-COTAS-DET": {"color": 7, "lineweight": 13, "description": "Cotas de detalle interno de carpinteria"},
    "A-CORTES": {"color": 7, "lineweight": 35, "linetype": "DASHDOT", "description": "Lineas de corte SENCICO (raya-punto gruesa) y flechas"},
    "A-TEXTO": {"color": 7, "lineweight": 15, "description": "Titulos, nombres de ambiente y notas"},
    "A-EJES": {"color": 8, "rgb": (130, 130, 130), "lineweight": 13, "linetype": "CENTER", "description": "Ejes estructurales (raya-punto) y burbujas"},
    "A-PROYECCION": {"color": 8, "rgb": (140, 140, 140), "lineweight": 15, "linetype": "DASHED", "description": "Proyecciones SENCICO (vigas, techos, ventana alta, sin techo)"},
    "A-NIVELES": {"color": 7, "lineweight": 15, "description": "Simbolos normativos de nivel N.P.T., N.T.T., N.F.C.R., N.J."},
    "A-ELECTRICAS": {"color": 5, "rgb": (42, 92, 168), "lineweight": 15, "description": "Salidas electricas SENCICO (alumbrado, S/2S/S3, tomacorrientes, TD)"},
    "A-HATCH": {"color": 253, "rgb": (190, 190, 190), "lineweight": 9, "description": "Sombreados suaves de piso o detalle"},
    "A-DETALLES": {"color": 7, "lineweight": 20, "description": "Marcos de lamina, subrayados y grilla de cajetin"},
    "A-MEMBRETE-MARCO": {"color": 40, "rgb": (214, 150, 48), "lineweight": 30, "description": "Marco exterior ocre/ambar del membrete"},
    "A-CIELO-RASO": {"color": 8, "rgb": (95, 95, 95), "lineweight": 18, "description": "Contornos de falso cielo raso, foseados y niveles N.F.C.R."},
    "A-LED-PERFIL": {"color": 30, "rgb": (220, 140, 40), "lineweight": 15, "description": "Tiras LED indirectas y luminarias lineales en cielo raso"},
    "A-SEGURIDAD": {"color": 1, "rgb": (200, 38, 38), "lineweight": 20, "description": "Simbologia INDECI de seguridad (extintor, luces emergencia, botiquin)"},
    "A-SEGURIDAD-RUTA": {"color": 3, "rgb": (24, 148, 66), "lineweight": 25, "description": "Rutas de evacuacion, flechas de salida y zona segura"},
}

ARCH_DIMSTYLE_NAME = "ARCH_METROS"
ARCH_DIMSTYLE_ATTRIBS: dict[str, Any] = {
    "dimtxt": 0.085,    # 8.5 cm modelspace -> ~1.7 mm at 1:50 scale
    "dimasz": 0.055,    # Tick reference size
    "dimtsz": 0.045,    # 45-degree architectural oblique tick
    "dimblk": "ARCHTICK",
    "dimdec": 2,        # 2 exact decimal places (4.00, 3.50, 0.90)
    "dimrnd": 0.01,     # 1 cm precision (ezdxf xround treats 0.0 as integer rounding!)
    "dimzin": 0,        # Keep trailing zeros (4.00)
    "dimexo": 0.04,     # Extension line offset
    "dimexe": 0.05,     # Extension line overshoot
    "dimgap": 0.035,    # Gap between dimension line and text
    "dimtad": 1,        # Text centered above dimension line
    "dimtih": 0,        # Align text with dimension line
    "dimtoh": 0,        # Align text with dimension line outside
    "dimclrd": 8,       # Soft architectural gray dim line
    "dimclre": 8,       # Soft architectural gray extension lines
    "dimclrt": 8,       # Soft architectural gray dim text
    "dimscale": 1.0,    # 1:1 meters
    "dimdsep": ord("."),
}

ARCH_DETAIL_DIMSTYLE_NAME = "ARCH_DETALLE"
ARCH_DETAIL_DIMSTYLE_ATTRIBS: dict[str, Any] = {
    **ARCH_DIMSTYLE_ATTRIBS,
    "dimtxt": 0.058,
    "dimasz": 0.04,
    "dimtsz": 0.035,
    "dimgap": 0.025,
    "dimclrd": 7,       # Crisp dark interior detail dimensions
    "dimclre": 7,
    "dimclrt": 7,
}


class AutoCADError(RuntimeError):
    """Raised when AutoCAD COM or DXF operations fail."""


def _ensure_arch_standards(doc: ezdxf.document.Drawing) -> None:
    """Configure meter units, SENCICO linetypes, 3-tone architectural layers, and ARCHTICK metric dimstyles."""
    doc.header["$INSUNITS"] = 6  # Meters
    doc.header["$LUNITS"] = 2    # Decimal
    doc.header["$LUPREC"] = 2    # 2 decimal precision
    doc.header["$LWDISPLAY"] = 1 # Show lineweights cleanly
    doc.header["$LTSCALE"] = 0.25

    # Ensure SENCICO architectural linetypes exist
    for lt_name, pattern in (
        ("DASHED", [0.30, 0.18, -0.12]),
        ("CENTER", [0.60, 0.36, -0.08, 0.08, -0.08]),
        ("DASHDOT", [0.50, 0.30, -0.08, 0.04, -0.08]),
    ):
        if lt_name not in doc.linetypes:
            doc.linetypes.add(lt_name, pattern=pattern, description=f"SENCICO {lt_name}")

    for name, spec in INTERIOR_LAYERS.items():
        if name not in doc.layers:
            lyr = doc.layers.add(
                name=name,
                color=spec["color"],
                lineweight=spec["lineweight"],
            )
        else:
            lyr = doc.layers.get(name)
            lyr.dxf.color = spec["color"]
            lyr.dxf.lineweight = spec["lineweight"]
        if "rgb" in spec:
            lyr.rgb = spec["rgb"]
        if "linetype" in spec and spec["linetype"] in doc.linetypes:
            lyr.dxf.linetype = spec["linetype"]

    for style_name, attrs in (
        (ARCH_DIMSTYLE_NAME, ARCH_DIMSTYLE_ATTRIBS),
        (ARCH_DETAIL_DIMSTYLE_NAME, ARCH_DETAIL_DIMSTYLE_ATTRIBS),
    ):
        if style_name not in doc.dimstyles:
            doc.dimstyles.new(style_name, dxfattribs=attrs)
        else:
            ds = doc.dimstyles.get(style_name)
            for k, v in attrs.items():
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


_COM_BUSY_HRESULTS = (-2147418111, -2147417846)  # RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER


def _com_retry(fn: Any, retries: int = 6, base_delay: float = 0.30) -> Any:
    """Retry Windows COM calls when AutoCAD is momentarily busy (e.g. user clicked or panned)."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            hresult = getattr(exc, "hresult", None)
            is_busy = (
                hresult in _COM_BUSY_HRESULTS
                or any(str(code) in msg for code in _COM_BUSY_HRESULTS)
                or "rejected by callee" in msg.lower()
                or "server is busy" in msg.lower()
            )
            if not is_busy or attempt >= retries - 1:
                raise
            time.sleep(base_delay * (attempt + 1))
    if last_exc:  # pragma: no cover
        raise last_exc
    return None


class AutoCADClient:
    """Bridges to live AutoCAD 2024 on Windows (COM with anti-busy retry) and clean 2D DXF authoring via ezdxf."""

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
            return _com_retry(lambda: win32com.client.GetActiveObject("AutoCAD.Application"))
        except Exception:
            try:
                app = _com_retry(lambda: win32com.client.Dispatch("AutoCAD.Application"))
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

    def build_2d_elevation_from_sketchup(
        self,
        elev_data: dict[str, Any],
        dxf_path: Path,
        title: str | None = None,
        subtitle: str = "ESCALA 1:25 / 1:50  |  COTAS EN METROS",
    ) -> dict[str, Any]:
        """Build a crisp flat 2D (Z=0) architectural interior elevation DXF with Hidden Line Removal (HLR)."""
        from .hlr_engine import apply_hlr_to_view_data

        elev_data = apply_hlr_to_view_data(elev_data)
        dxf_path.parent.mkdir(parents=True, exist_ok=True)
        doc = ezdxf.new("R2018", setup=True)
        _ensure_arch_standards(doc)
        msp = doc.modelspace()

        direction = str(elev_data.get("direction", "north")).upper()
        elev_title = title or f"ELEVACION INTERIOR - MURO {direction}"
        items = elev_data.get("items") or []
        overall = elev_data.get("overall_bounds_2d")

        segments_drawn = 0
        for item in items:
            tag = str(item.get("tag", "")).upper()
            if "MURO" in tag or "PISO" in tag or "TECHO" in tag:
                layer = "A-MUROS"
            elif "VANO" in tag or "PUERTA" in tag or "VENTANA" in tag:
                layer = "A-PUERTAS-VENTANAS"
            elif "CARPINT" in tag or "TV" in str(item.get("name", "")).upper():
                layer = "A-CARPINTERIA"
            elif "ILUM" in tag:
                layer = "A-ILUMINACION"
            else:
                layer = "A-MOBILIARIO"

            for seg in item.get("segments_2d") or []:
                if len(seg) == 4:
                    msp.add_line(
                        (float(seg[0]), float(seg[1])),
                        (float(seg[2]), float(seg[3])),
                        dxfattribs={"layer": layer},
                    )
                    segments_drawn += 1

        dims_drawn = 0
        if overall:
            min_u = float(overall["min_u"])
            max_u = float(overall["max_u"])
            min_v = float(overall["min_v"])
            max_v = float(overall["max_v"])
            mid_u = (min_u + max_u) / 2.0

            # Finished floor baseline (N.P.T. ±0.00) extending 0.35m on each side
            msp.add_line((min_u - 0.35, 0.0), (max_u + 0.35, 0.0), dxfattribs={"layer": "A-EJES"})
            t_npt = msp.add_text("N.P.T. ±0.00", height=0.075, dxfattribs={"layer": "A-TEXTO"})
            t_npt.set_placement((max_u + 0.42, 0.04), align=TextEntityAlignment.MIDDLE_LEFT)

            # Exterior total width (top) and total height (left)
            d_top = msp.add_aligned_dim(
                p1=(min_u, max_v),
                p2=(max_u, max_v),
                distance=0.40,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d_top.render()

            d_left = msp.add_aligned_dim(
                p1=(min_u, max(0.0, min_v)),
                p2=(min_u, max_v),
                distance=0.40,
                dimstyle=ARCH_DIMSTYLE_NAME,
                dxfattribs={"layer": "A-COTAS"},
            )
            d_left.render()
            dims_drawn += 2

            # Clean title block below baseline
            t_main = msp.add_text(elev_title.upper(), height=0.13, dxfattribs={"layer": "A-TEXTO"})
            t_main.set_placement((mid_u, min_v - 0.45), align=TextEntityAlignment.MIDDLE_CENTER)
            t_sub = msp.add_text(subtitle.upper(), height=0.075, dxfattribs={"layer": "A-TEXTO"})
            t_sub.set_placement((mid_u, min_v - 0.65), align=TextEntityAlignment.MIDDLE_CENTER)

        from .cad_cleanup import cleanup_modelspace_lines

        cleanup_stats = cleanup_modelspace_lines(msp, tol=0.002, join=True)
        doc.saveas(str(dxf_path))
        return {
            "dxf_path": str(dxf_path),
            "direction": direction,
            "dimstyle": ARCH_DIMSTYLE_NAME,
            "items_drawn": len(items),
            "segments_drawn": segments_drawn,
            "dimensions": dims_drawn,
            "cleanup_stats": cleanup_stats,
        }

    def add_sheet_title_block_dxf(
        self,
        dxf_path: Path,
        project_name: str = "PROYECTO DE DISENO INTERIOR",
        sheet_title: str = "PLANTA DE DISTRIBUCION AMOBLADA",
        sheet_code: str = "A-01",
        paper_size: str = "A3",
        scale: int = 50,
        designer: str = "ARQUITECTURA E INTERIORISMO",
        date_str: str | None = None,
    ) -> dict[str, Any]:
        """Wrap an existing 2D DXF drawing with an architectural A3/A2 sheet border and cajetin (title block)."""
        if not dxf_path.exists():
            raise AutoCADError(f"DXF file not found: {dxf_path}")

        from datetime import date as _date

        doc = ezdxf.readfile(str(dxf_path))
        _ensure_arch_standards(doc)
        msp = doc.modelspace()

        # Paper size in meters at requested scale (e.g. A3 = 0.420 x 0.297 m -> at 1:50 = 21.0 x 14.85 m)
        sizes_m = {"A3": (0.420, 0.297), "A2": (0.594, 0.420), "A1": (0.841, 0.594)}
        pw_mm, ph_mm = sizes_m.get(paper_size.upper(), sizes_m["A3"])
        scale_factor = max(10, int(scale))
        sheet_w = round(pw_mm * scale_factor, 3)
        sheet_h = round(ph_mm * scale_factor, 3)

        # Compute bounding box of existing entities to center sheet cleanly around drawing
        xs: list[float] = []
        ys: list[float] = []
        for ent in msp:
            try:
                if ent.dxftype() == "LINE":
                    xs.extend([ent.dxf.start.x, ent.dxf.end.x])
                    ys.extend([ent.dxf.start.y, ent.dxf.end.y])
                elif ent.dxftype() == "LWPOLYLINE":
                    for pt in ent.get_points("xy"):
                        xs.append(pt[0])
                        ys.append(pt[1])
            except Exception:
                pass

        cx = (min(xs) + max(xs)) / 2.0 if xs else 0.0
        cy = (min(ys) + max(ys)) / 2.0 if ys else 0.0

        # Ensure sheet encloses drawing with breathing room
        if xs and ys:
            draw_w = max(xs) - min(xs)
            draw_h = max(ys) - min(ys)
            if draw_w + 2.0 > sheet_w or draw_h + 2.0 > sheet_h:
                ratio = max((draw_w + 3.0) / sheet_w, (draw_h + 3.0) / sheet_h)
                sheet_w = round(sheet_w * ratio, 3)
                sheet_h = round(sheet_h * ratio, 3)

        x0 = cx - sheet_w / 2.0
        y0 = cy - sheet_h / 2.0
        x1 = x0 + sheet_w
        y1 = y0 + sheet_h
        margin = round(0.010 * scale_factor, 3)  # 10 mm paper margin

        # Outer paper outline + inner architectural border
        msp.add_lwpolyline(
            [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)],
            dxfattribs={"layer": "A-EJES"},
        )
        bx0, by0, bx1, by1 = x0 + margin, y0 + margin, x1 - margin, y1 - margin
        msp.add_lwpolyline(
            [(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1), (bx0, by0)],
            dxfattribs={"layer": "A-DETALLES"},
        )

        # Cajetin (title block) in bottom-right corner (140mm x 36mm on paper)
        cb_w = round(0.145 * scale_factor, 3)
        cb_h = round(0.038 * scale_factor, 3)
        cx0 = bx1 - cb_w
        cy0 = by0
        cx1 = bx1
        cy1 = by0 + cb_h

        msp.add_lwpolyline(
            [(cx0, cy0), (cx1, cy0), (cx1, cy1), (cx0, cy1), (cx0, cy0)],
            dxfattribs={"layer": "A-DETALLES"},
        )
        # Horizontal dividers inside cajetin
        row1_y = cy0 + cb_h * 0.62
        row2_y = cy0 + cb_h * 0.30
        msp.add_line((cx0, row1_y), (cx1, row1_y), dxfattribs={"layer": "A-DETALLES"})
        msp.add_line((cx0, row2_y), (cx1, row2_y), dxfattribs={"layer": "A-DETALLES"})
        # Right code column divider
        code_x = cx1 - cb_w * 0.24
        msp.add_line((code_x, cy0), (code_x, cy1), dxfattribs={"layer": "A-DETALLES"})

        h_lg = round(0.0042 * scale_factor, 3)
        h_md = round(0.0030 * scale_factor, 3)
        h_sm = round(0.0022 * scale_factor, 3)
        pad = round(0.003 * scale_factor, 3)
        today = date_str or _date.today().isoformat()

        t_proj = msp.add_text(project_name.upper()[:38], height=h_lg, dxfattribs={"layer": "A-TEXTO"})
        t_proj.set_placement((cx0 + pad, (row1_y + cy1) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

        t_sheet = msp.add_text(sheet_title.upper()[:42], height=h_md, dxfattribs={"layer": "A-TEXTO"})
        t_sheet.set_placement((cx0 + pad, (row2_y + row1_y) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

        meta_line = f"{designer.upper()[:22]}  |  ESC 1:{scale_factor}  |  {today}"
        t_meta = msp.add_text(meta_line, height=h_sm, dxfattribs={"layer": "A-TEXTO"})
        t_meta.set_placement((cx0 + pad, (cy0 + row2_y) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

        t_code = msp.add_text(sheet_code.upper()[:8], height=round(h_lg * 1.35, 3), dxfattribs={"layer": "A-TEXTO"})
        t_code.set_placement(((code_x + cx1) / 2.0, (cy0 + cy1) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

        doc.saveas(str(dxf_path))
        return {
            "dxf_path": str(dxf_path),
            "paper_size": paper_size.upper(),
            "scale": f"1:{scale_factor}",
            "sheet_code": sheet_code.upper(),
            "sheet_bounds_m": {"width": sheet_w, "height": sheet_h},
        }

    def open_master_into_autocad_dwg(
        self,
        dxf_path: Path,
        dwg_path: Path,
        layout_name: str = "A-01_LAMINA",
        export_pdf_path: Path | None = None,
        paper_size: str = "A3",
        extra_pdf_layouts: list[tuple[str, Path]] | None = None,
    ) -> dict[str, Any]:
        """Open the unified Model+Layout DXF in AutoCAD 2024, save natively as ONE .dwg, activate the Layout, and optionally export PDF."""
        if not dxf_path.exists():
            raise AutoCADError(f"Master DXF file not found: {dxf_path}")
        if dwg_path.suffix.lower() != ".dwg":
            dwg_path = dwg_path.with_suffix(".dwg")
        dwg_path.parent.mkdir(parents=True, exist_ok=True)

        app = self._get_com_app()
        app.Visible = True

        # Remember empty default DrawingN.dwg so we can close it cleanly and leave only the single master DWG open
        empty_default_doc = None
        try:
            cur = app.ActiveDocument
            if cur.ModelSpace.Count == 0 and cur.Name.lower().startswith("drawing"):
                empty_default_doc = cur
        except Exception:
            pass

        doc = _com_retry(lambda: app.Documents.Open(str(dxf_path.resolve())))
        time.sleep(0.6)

        if empty_default_doc is not None:
            try:
                _com_retry(lambda: empty_default_doc.Close(False))
            except Exception:
                pass

        # Ensure Model Space is Top 2D Wireframe before switching to Paper Space Layout
        try:
            doc.ActiveSpace = 1  # acModelSpace
            _com_retry(lambda: doc.SendCommand("-VIEW _TOP _VSCURRENT _2 _ZOOM _E "))
            time.sleep(0.3)
        except Exception:
            pass

        # Save natively as ONE single .dwg file (64 = ac2018_dwg)
        try:
            _com_retry(lambda: doc.SaveAs(str(dwg_path.resolve()), 64))
        except Exception:
            _com_retry(lambda: doc.SaveAs(str(dwg_path.resolve())))

        # Switch to the Paper Space Layout tab so the user sees the framed A3/A2 sheet with all viewports
        layout_activated = False
        try:
            doc.ActiveLayout = doc.Layouts.Item(layout_name)
            doc.ActiveSpace = 0  # acPaperSpace
            doc.MSpace = False
            layout_activated = True
            time.sleep(0.3)
            _com_retry(lambda: doc.SendCommand("_ZOOM _E "))
            try:
                app.ZoomExtents()
            except Exception:
                pass
        except Exception:
            pass

        res: dict[str, Any] = {
            "opened_master_dwg": True,
            "dwg_path": str(dwg_path.resolve()),
            "document_name": doc.Name,
            "layout_name": layout_name,
            "layout_activated": layout_activated,
        }

        if export_pdf_path is not None:
            res["pdf"] = self.export_active_to_pdf(
                export_pdf_path, paper_size=paper_size, layout_name=layout_name
            )
            if extra_pdf_layouts:
                extra_pdfs = []
                for ex_layout, ex_pdf in extra_pdf_layouts:
                    try:
                        extra_pdfs.append(
                            self.export_active_to_pdf(ex_pdf, paper_size=paper_size, layout_name=ex_layout)
                        )
                    except Exception as exc:
                        extra_pdfs.append({"layout_name": ex_layout, "exported_pdf": False, "error": str(exc)})
                res["extra_pdfs"] = extra_pdfs
                # Restore primary layout active
                try:
                    doc.ActiveLayout = doc.Layouts.Item(layout_name)
                except Exception:
                    pass

        return res

    def export_active_to_pdf(
        self,
        pdf_path: Path,
        paper_size: str = "A3",
        layout_name: str | None = None,
    ) -> dict[str, Any]:
        """Plot/export the active AutoCAD 2024 drawing (or specific Paper Space Layout) cleanly to PDF via Windows COM."""
        if pdf_path.suffix.lower() != ".pdf":
            pdf_path = pdf_path.with_suffix(".pdf")
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        resolved = str(pdf_path.resolve())

        app = self._get_com_app()
        doc = _com_retry(lambda: app.ActiveDocument)
        if layout_name:
            try:
                doc.ActiveLayout = doc.Layouts.Item(layout_name)
                time.sleep(0.2)
            except Exception:
                pass
        layout = doc.ActiveLayout

        paper_map = {
            "A3": "ISO_full_bleed_A3_(420.00_x_297.00_MM)",
            "A2": "ISO_full_bleed_A2_(594.00_x_420.00_MM)",
            "A1": "ISO_full_bleed_A1_(841.00_x_594.00_MM)",
        }
        canonical_media = paper_map.get(paper_size.upper(), paper_map["A3"])

        try:
            layout.ConfigName = "DWG To PDF.pc3"
            try:
                layout.StyleSheet = "acad.ctb"
                layout.PlotWithLineweights = True
                layout.PlotWithPlotStyles = True
            except Exception:
                pass
            try:
                layout.CanonicalMediaName = canonical_media
            except Exception:
                pass
            layout.PlotType = 1  # acExtents
            layout.UseStandardScale = True
            layout.StandardScale = 0  # acScaleToFit
            layout.CenterPlot = True
            layout.PlotRotation = 0  # Landscape (0 deg for wide media)
            _com_retry(lambda: doc.Plot.PlotToFile(resolved, "DWG To PDF.pc3"))
            return {
                "exported_pdf": True,
                "path": resolved,
                "paper_size": paper_size.upper(),
                "layout_name": layout.Name,
                "document_name": doc.Name,
            }
        except Exception:
            escaped = resolved.replace("\\", "/")
            _com_retry(lambda: doc.SendCommand(f'-EXPORT _PDF _C _E _Y "{escaped}"\n'))
            time.sleep(1.0)
            return {
                "exported_pdf": pdf_path.exists(),
                "path": resolved,
                "paper_size": paper_size.upper(),
                "layout_name": layout.Name,
                "document_name": doc.Name,
                "method": "send_command_fallback",
            }

    def setup_layers_live(self) -> dict[str, Any]:
        app = self._get_com_app()
        doc = _com_retry(lambda: app.ActiveDocument)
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
        doc = _com_retry(lambda: app.ActiveDocument)
        cmd = command if command.endswith((" ", "\n")) else f"{command}\n"
        _com_retry(lambda: doc.SendCommand(cmd))
        return {"active_document": doc.Name, "sent": command}

    def overkill_and_purge_live(self) -> dict[str, Any]:
        """Run AutoCAD native `-OVERKILL` + `-PURGE` + `AUDIT` on the active DWG via COM."""
        app = self._get_com_app()
        doc = _com_retry(lambda: app.ActiveDocument)
        # Switch to Model Space cleanly before running OVERKILL on all entities
        try:
            doc.ActiveSpace = 1  # acModelSpace
        except Exception:
            pass
        _com_retry(lambda: doc.SendCommand("_-OVERKILL _ALL \n_DONE\n"))
        time.sleep(0.4)
        _com_retry(lambda: doc.SendCommand("_-PURGE _ALL * _N\n"))
        time.sleep(0.3)
        _com_retry(lambda: doc.SendCommand("_AUDIT _Y\n"))
        return {
            "active_document": doc.Name,
            "commands_executed": ["_-OVERKILL _ALL _DONE", "_-PURGE _ALL * _N", "_AUDIT _Y"],
        }
