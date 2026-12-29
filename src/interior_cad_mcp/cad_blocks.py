"""Clean 2D Architectural CAD Block Library & External DXF Template Loader (v0.6.0).

Defines reusable, studio-grade 2D DXF blocks (unit-normalized 1.0 x 1.0 m centered at (0,0)
so each INSERT scales cleanly via xscale=width_m, yscale=depth_m without geometric distortion):
  - BLK_SOFA           : Sofa with backrest, side armrests, and cushion divisions
  - BLK_POLTRONA       : Accent armchair / lounge chair with curved/chamfered backrest
  - BLK_CAMA           : Bed with headboard, dual pillows, and folded duvet line
  - BLK_ESCRITORIO     : Desk / workstation with screen outline and ergonomic chair
  - BLK_MESA_COMEDOR   : Dining table with clean perimeter and surrounding chairs
  - BLK_MESA_CENTRO    : Coffee table with chamfered corners and inner detail
  - BLK_SILLA          : Architectural dining/task chair
  - BLK_PUF            : Round pouf / ottoman
  - BLK_INODORO        : Toilet (cistern + oval bowl)
  - BLK_LAVATORIO      : Bathroom vanity + basin + faucet dot
  - BLK_PLANTA         : Architectural indoor plant (pot circle + radial leaves)
  - BLK_LAMPARA        : Floor/pendant lighting symbol (circle + fine crosshair)
  - BLK_NORTE          : Crisp minimalist architectural North arrow symbol

Also provides `load_or_create_dxf_document(template_dxf_path)` to load an external studio
`.dxf` template (preserving existing studio layers, text styles, blocks, and title blocks).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment


# Keyword matcher -> block name (checked in order; custom built-in carpentry is excluded upstream)
FURNITURE_BLOCK_RULES: list[tuple[tuple[str, ...], str]] = [
    (("SOFA", "SILLON", "SECCIONAL", "COUCH", "LOVESEAT"), "BLK_SOFA"),
    (("POLTRONA", "BUTACA", "ARMCHAIR", "LOUNGE"), "BLK_POLTRONA"),
    (("CAMA", "BED", "CAMAROTE", "LITERA"), "BLK_CAMA"),
    (("ESCRITORIO", "DESK", "WORKSTATION"), "BLK_ESCRITORIO"),
    (("COMEDOR", "DINING"), "BLK_MESA_COMEDOR"),
    (("MESA_CENTRO", "MESA DE CENTRO", "COFFEE", "MESITA", "VELADOR", "NIGHTSTAND"), "BLK_MESA_CENTRO"),
    (("SILLA", "CHAIR", "BANCO", "TABURETE", "STOOL"), "BLK_SILLA"),
    (("PUF", "PUFF", "OTTOMAN", "POUF", "BANQUETA"), "BLK_PUF"),
    (("INODORO", "WC", "TOILET", "SANITA"), "BLK_INODORO"),
    (("LAVATORIO", "LAVABO", "SINK", "VANITY", "OVALIN"), "BLK_LAVATORIO"),
    (("PLANTA", "OLIVO", "MACETA", "FICUS", "PLANT", "ARBOL"), "BLK_PLANTA"),
    (("LAMPARA", "LUMINARIA", "PENDANT", "LAMP", "COLGANTE"), "BLK_LAMPARA"),
]

# Keywords that indicate custom built-in millwork/carpentry that should keep exact projected 2D edges
CUSTOM_CARPENTRY_KEYWORDS = (
    "CARPINT",
    "EMPOTR",
    "LIBRERO",
    "ESTANT",
    "MUEBLE_TV",
    "MUEBLE TV",
    "LISTON",
    "CLOSET",
    "ROPERO",
    "COCINA",
    "REPOSTERO",
    "ISLA",
    "BARRA",
    "CREDENZA",
    "CONSOLA",
    "REPISA",
)


def classify_furniture_block(name: str, tag: str = "") -> str | None:
    """Return a clean 2D block name for recognized loose furniture, or None to keep projected edges."""
    combined = f"{name} {tag}".upper()
    # Custom built-in carpentry keeps its exact 3D-projected geometry (except desks which look crisp as blocks unless empotrado)
    if any(kw in combined for kw in CUSTOM_CARPENTRY_KEYWORDS):
        return None
    if "ALFOMBRA" in combined or "RUG" in combined or "TAPETE" in combined:
        return None
    for keywords, blk_name in FURNITURE_BLOCK_RULES:
        if any(kw in combined for kw in keywords):
            return blk_name
    return None


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def _ellipse_pts(cx: float, cy: float, rx: float, ry: float, n: int = 24) -> list[tuple[float, float]]:
    pts = [
        (cx + rx * math.cos(2.0 * math.pi * i / n), cy + ry * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    ]
    pts.append(pts[0])
    return pts


def ensure_arch_2d_blocks(doc: Any) -> list[str]:
    """Register all standard 2D architectural furniture & symbol blocks in `doc.blocks` (unit 1x1 m, layer '0')."""
    created: list[str] = []
    # Layer '0' inside blocks inherits the INSERT's layer (ByBlock/ByLayer standard in AutoCAD!)
    attr = {"layer": "0"}

    # 1. BLK_SOFA (backrest along +Y, front along -Y)
    if "BLK_SOFA" not in doc.blocks:
        b = doc.blocks.new("BLK_SOFA")
        b.add_lwpolyline(_rect(-0.5, -0.5, 0.5, 0.5), dxfattribs=attr)
        # Backrest (top 22%)
        b.add_lwpolyline(_rect(-0.5, 0.28, 0.5, 0.5), dxfattribs=attr)
        # Left & right armrests (10% each side)
        b.add_lwpolyline(_rect(-0.5, -0.45, -0.40, 0.28), dxfattribs=attr)
        b.add_lwpolyline(_rect(0.40, -0.45, 0.5, 0.28), dxfattribs=attr)
        # Seat cushion divisions (3 seats)
        b.add_line((-0.133, -0.5), (-0.133, 0.28), dxfattribs=attr)
        b.add_line((0.133, -0.5), (0.133, 0.28), dxfattribs=attr)
        # Cushion back seam
        b.add_line((-0.40, 0.22), (0.40, 0.22), dxfattribs=attr)
        created.append("BLK_SOFA")

    # 2. BLK_POLTRONA
    if "BLK_POLTRONA" not in doc.blocks:
        b = doc.blocks.new("BLK_POLTRONA")
        b.add_lwpolyline(_rect(-0.5, -0.5, 0.5, 0.5), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.5, 0.26, 0.5, 0.5), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.5, -0.42, -0.36, 0.26), dxfattribs=attr)
        b.add_lwpolyline(_rect(0.36, -0.42, 0.5, 0.26), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.34, -0.46, 0.34, 0.22), dxfattribs=attr)
        created.append("BLK_POLTRONA")

    # 3. BLK_CAMA (headboard along +Y)
    if "BLK_CAMA" not in doc.blocks:
        b = doc.blocks.new("BLK_CAMA")
        b.add_lwpolyline(_rect(-0.5, -0.5, 0.5, 0.5), dxfattribs=attr)
        # Headboard
        b.add_lwpolyline(_rect(-0.5, 0.42, 0.5, 0.5), dxfattribs=attr)
        # Two pillows
        b.add_lwpolyline(_rect(-0.44, 0.16, -0.04, 0.38), dxfattribs=attr)
        b.add_lwpolyline(_rect(0.04, 0.16, 0.44, 0.38), dxfattribs=attr)
        # Folded duvet / blanket lines
        b.add_line((-0.5, 0.04), (0.5, 0.04), dxfattribs=attr)
        b.add_line((-0.5, -0.04), (0.5, -0.04), dxfattribs=attr)
        created.append("BLK_CAMA")

    # 4. BLK_ESCRITORIO
    if "BLK_ESCRITORIO" not in doc.blocks:
        b = doc.blocks.new("BLK_ESCRITORIO")
        b.add_lwpolyline(_rect(-0.5, -0.5, 0.5, 0.5), dxfattribs=attr)
        # Subtle inner desktop edge + monitor bar
        b.add_lwpolyline(_rect(-0.47, -0.45, 0.47, 0.45), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.22, 0.26, 0.22, 0.34), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.16, -0.10, 0.16, 0.04), dxfattribs=attr)
        created.append("BLK_ESCRITORIO")

    # 5. BLK_MESA_COMEDOR
    if "BLK_MESA_COMEDOR" not in doc.blocks:
        b = doc.blocks.new("BLK_MESA_COMEDOR")
        b.add_lwpolyline(_rect(-0.5, -0.38, 0.5, 0.38), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.46, -0.34, 0.46, 0.34), dxfattribs=attr)
        # Subtle chair backs on long sides
        for cx in (-0.28, 0.0, 0.28):
            b.add_lwpolyline(_rect(cx - 0.10, 0.38, cx + 0.10, 0.50), dxfattribs=attr)
            b.add_lwpolyline(_rect(cx - 0.10, -0.50, cx + 0.10, -0.38), dxfattribs=attr)
        created.append("BLK_MESA_COMEDOR")

    # 6. BLK_MESA_CENTRO
    if "BLK_MESA_CENTRO" not in doc.blocks:
        b = doc.blocks.new("BLK_MESA_CENTRO")
        c = 0.06
        pts = [
            (-0.5 + c, -0.5),
            (0.5 - c, -0.5),
            (0.5, -0.5 + c),
            (0.5, 0.5 - c),
            (0.5 - c, 0.5),
            (-0.5 + c, 0.5),
            (-0.5, 0.5 - c),
            (-0.5, -0.5 + c),
            (-0.5 + c, -0.5),
        ]
        b.add_lwpolyline(pts, dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.43, -0.43, 0.43, 0.43), dxfattribs=attr)
        created.append("BLK_MESA_CENTRO")

    # 7. BLK_SILLA
    if "BLK_SILLA" not in doc.blocks:
        b = doc.blocks.new("BLK_SILLA")
        b.add_lwpolyline(_rect(-0.46, -0.46, 0.46, 0.46), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.46, 0.32, 0.46, 0.50), dxfattribs=attr)
        created.append("BLK_SILLA")

    # 8. BLK_PUF
    if "BLK_PUF" not in doc.blocks:
        b = doc.blocks.new("BLK_PUF")
        b.add_lwpolyline(_ellipse_pts(0.0, 0.0, 0.48, 0.48, 24), dxfattribs=attr)
        b.add_lwpolyline(_ellipse_pts(0.0, 0.0, 0.38, 0.38, 20), dxfattribs=attr)
        created.append("BLK_PUF")

    # 9. BLK_INODORO
    if "BLK_INODORO" not in doc.blocks:
        b = doc.blocks.new("BLK_INODORO")
        # Cistern tank at +Y
        b.add_lwpolyline(_rect(-0.46, 0.20, 0.46, 0.50), dxfattribs=attr)
        # Elongated bowl
        b.add_lwpolyline(_ellipse_pts(0.0, -0.14, 0.38, 0.35, 24), dxfattribs=attr)
        b.add_lwpolyline(_ellipse_pts(0.0, -0.15, 0.25, 0.24, 20), dxfattribs=attr)
        created.append("BLK_INODORO")

    # 10. BLK_LAVATORIO
    if "BLK_LAVATORIO" not in doc.blocks:
        b = doc.blocks.new("BLK_LAVATORIO")
        b.add_lwpolyline(_rect(-0.5, -0.5, 0.5, 0.5), dxfattribs=attr)
        b.add_lwpolyline(_ellipse_pts(0.0, -0.05, 0.36, 0.32, 24), dxfattribs=attr)
        b.add_circle((0.0, 0.34), radius=0.05, dxfattribs=attr)
        b.add_circle((0.0, -0.05), radius=0.04, dxfattribs=attr)
        created.append("BLK_LAVATORIO")

    # 11. BLK_PLANTA
    if "BLK_PLANTA" not in doc.blocks:
        b = doc.blocks.new("BLK_PLANTA")
        b.add_circle((0.0, 0.0), radius=0.48, dxfattribs=attr)
        b.add_circle((0.0, 0.0), radius=0.18, dxfattribs=attr)
        for i in range(8):
            ang = i * math.pi / 4.0
            b.add_line(
                (0.10 * math.cos(ang), 0.10 * math.sin(ang)),
                (0.46 * math.cos(ang), 0.46 * math.sin(ang)),
                dxfattribs=attr,
            )
        created.append("BLK_PLANTA")

    # 12. BLK_LAMPARA
    if "BLK_LAMPARA" not in doc.blocks:
        b = doc.blocks.new("BLK_LAMPARA")
        b.add_circle((0.0, 0.0), radius=0.45, dxfattribs=attr)
        b.add_circle((0.0, 0.0), radius=0.14, dxfattribs=attr)
        b.add_line((-0.45, 0.0), (0.45, 0.0), dxfattribs=attr)
        b.add_line((0.0, -0.45), (0.0, 0.45), dxfattribs=attr)
        created.append("BLK_LAMPARA")

    # 13. BLK_NORTE (minimalist architectural north arrow, 1.0 unit diameter)
    if "BLK_NORTE" not in doc.blocks:
        b = doc.blocks.new("BLK_NORTE")
        b.add_circle((0.0, 0.0), radius=0.38, dxfattribs=attr)
        b.add_line((0.0, -0.50), (0.0, 0.55), dxfattribs=attr)
        b.add_line((-0.46, 0.0), (0.46, 0.0), dxfattribs=attr)
        # Arrowhead pointing North (+Y)
        b.add_lwpolyline([(-0.14, 0.22), (0.0, 0.55), (0.14, 0.22), (-0.14, 0.22)], dxfattribs=attr)
        t = b.add_text("N", height=0.22, dxfattribs=attr)
        t.set_placement((0.0, 0.68), align=TextEntityAlignment.BOTTOM_CENTER)
        created.append("BLK_NORTE")

    # --- Ceiling / Lighting (RCP A-02) Blocks ---
    # 14. BLK_SPOT_LED (recessed circular downlight, 1.0 unit diameter)
    if "BLK_SPOT_LED" not in doc.blocks:
        b = doc.blocks.new("BLK_SPOT_LED")
        b.add_circle((0.0, 0.0), radius=0.45, dxfattribs=attr)
        b.add_circle((0.0, 0.0), radius=0.24, dxfattribs=attr)
        b.add_line((-0.55, 0.0), (0.55, 0.0), dxfattribs=attr)
        b.add_line((0.0, -0.55), (0.0, 0.55), dxfattribs=attr)
        created.append("BLK_SPOT_LED")

    # 15. BLK_PANEL_LED (recessed rectangular/square LED panel)
    if "BLK_PANEL_LED" not in doc.blocks:
        b = doc.blocks.new("BLK_PANEL_LED")
        b.add_lwpolyline(_rect(-0.5, -0.5, 0.5, 0.5), dxfattribs=attr)
        b.add_lwpolyline(_rect(-0.42, -0.42, 0.42, 0.42), dxfattribs=attr)
        b.add_line((-0.42, -0.42), (0.42, 0.42), dxfattribs=attr)
        b.add_line((-0.42, 0.42), (0.42, -0.42), dxfattribs=attr)
        created.append("BLK_PANEL_LED")

    # 16. BLK_INTERRUPTOR (wall switch symbol 'S')
    if "BLK_INTERRUPTOR" not in doc.blocks:
        b = doc.blocks.new("BLK_INTERRUPTOR")
        b.add_circle((0.0, 0.0), radius=0.35, dxfattribs=attr)
        t = b.add_text("S", height=0.42, dxfattribs=attr)
        t.set_placement((0.0, 0.0), align=TextEntityAlignment.MIDDLE_CENTER)
        created.append("BLK_INTERRUPTOR")

    # --- INDECI Safety / Evacuation (S-01) Blocks ---
    # 17. BLK_EXTINTOR (fire extinguisher symbol)
    if "BLK_EXTINTOR" not in doc.blocks:
        b = doc.blocks.new("BLK_EXTINTOR")
        b.add_lwpolyline(_rect(-0.48, -0.48, 0.48, 0.48), dxfattribs=attr)
        b.add_circle((0.0, -0.06), radius=0.24, dxfattribs=attr)
        t = b.add_text("EXT", height=0.22, dxfattribs=attr)
        t.set_placement((0.0, 0.28), align=TextEntityAlignment.MIDDLE_CENTER)
        created.append("BLK_EXTINTOR")

    # 18. BLK_LUZ_EMERG (emergency twin-head luminaire)
    if "BLK_LUZ_EMERG" not in doc.blocks:
        b = doc.blocks.new("BLK_LUZ_EMERG")
        b.add_lwpolyline(_rect(-0.50, -0.26, 0.50, 0.26), dxfattribs=attr)
        b.add_circle((-0.26, 0.0), radius=0.14, dxfattribs=attr)
        b.add_circle((0.26, 0.0), radius=0.14, dxfattribs=attr)
        t = b.add_text("LE", height=0.18, dxfattribs=attr)
        t.set_placement((0.0, -0.42), align=TextEntityAlignment.MIDDLE_CENTER)
        created.append("BLK_LUZ_EMERG")

    # 19. BLK_SALIDA (exit sign box)
    if "BLK_SALIDA" not in doc.blocks:
        b = doc.blocks.new("BLK_SALIDA")
        b.add_lwpolyline(_rect(-0.55, -0.26, 0.55, 0.26), dxfattribs=attr)
        t = b.add_text("SALIDA", height=0.22, dxfattribs=attr)
        t.set_placement((0.0, 0.0), align=TextEntityAlignment.MIDDLE_CENTER)
        created.append("BLK_SALIDA")

    # 20. BLK_BOTIQUIN (first aid cross box)
    if "BLK_BOTIQUIN" not in doc.blocks:
        b = doc.blocks.new("BLK_BOTIQUIN")
        b.add_lwpolyline(_rect(-0.45, -0.45, 0.45, 0.45), dxfattribs=attr)
        b.add_line((-0.26, 0.0), (0.26, 0.0), dxfattribs=attr)
        b.add_line((0.0, -0.26), (0.0, 0.26), dxfattribs=attr)
        created.append("BLK_BOTIQUIN")

    # 21. BLK_ZONA_SEGURA (INDECI 'S' safe zone symbol)
    if "BLK_ZONA_SEGURA" not in doc.blocks:
        b = doc.blocks.new("BLK_ZONA_SEGURA")
        b.add_lwpolyline(_rect(-0.48, -0.48, 0.48, 0.48), dxfattribs=attr)
        t = b.add_text("S", height=0.52, dxfattribs=attr)
        t.set_placement((0.0, 0.0), align=TextEntityAlignment.MIDDLE_CENTER)
        created.append("BLK_ZONA_SEGURA")

    # --- SENCICO Peru Normative Level, Elevation & Electrical Blocks (v1.2.0) ---
    # 22. BLK_NIVEL_PLANTA (classic 4-quadrant circle with 2 opposite filled quadrants, unit diameter 1.0)
    if "BLK_NIVEL_PLANTA" not in doc.blocks:
        b = doc.blocks.new("BLK_NIVEL_PLANTA")
        r = 0.42
        b.add_circle((0.0, 0.0), radius=r, dxfattribs=attr)
        b.add_line((-0.58, 0.0), (0.58, 0.0), dxfattribs=attr)
        b.add_line((0.0, -0.58), (0.0, 0.58), dxfattribs=attr)
        # Fill Q1 (0..90 deg) and Q3 (180..270 deg) solid
        for ang0, ang1 in ((0.0, math.pi / 2.0), (math.pi, 1.5 * math.pi)):
            pts = [(0.0, 0.0)]
            for k in range(9):
                a = ang0 + (ang1 - ang0) * (k / 8.0)
                pts.append((r * math.cos(a), r * math.sin(a)))
            h = b.add_hatch(dxfattribs=attr)
            h.set_solid_fill(color=7)
            h.paths.add_polyline_path(pts, is_closed=True)
        created.append("BLK_NIVEL_PLANTA")

    # 23. BLK_NIVEL_CORTE (SENCICO inverted datum triangle, tip at (0,0), half solid black)
    if "BLK_NIVEL_CORTE" not in doc.blocks:
        b = doc.blocks.new("BLK_NIVEL_CORTE")
        b.add_lwpolyline([(0.0, 0.0), (-0.42, 0.58), (0.42, 0.58), (0.0, 0.0)], dxfattribs=attr)
        b.add_line((0.0, 0.0), (0.0, 0.58), dxfattribs=attr)
        b.add_line((-0.55, 0.0), (0.55, 0.0), dxfattribs=attr)
        h = b.add_hatch(dxfattribs=attr)
        h.set_solid_fill(color=7)
        h.paths.add_polyline_path([(0.0, 0.0), (0.0, 0.58), (0.42, 0.58)], is_closed=True)
        created.append("BLK_NIVEL_CORTE")

    # 24. BLK_ELEV_TAG (SENCICO elevation oval marker)
    if "BLK_ELEV_TAG" not in doc.blocks:
        b = doc.blocks.new("BLK_ELEV_TAG")
        b.add_lwpolyline(_ellipse_pts(0.0, 0.0, 0.55, 0.30, 24), dxfattribs=attr)
        created.append("BLK_ELEV_TAG")

    # 25. BLK_ALUMBRADO_TECHO (SENCICO ceiling light outlet OCT 100x40)
    if "BLK_ALUMBRADO_TECHO" not in doc.blocks:
        b = doc.blocks.new("BLK_ALUMBRADO_TECHO")
        b.add_circle((0.0, 0.0), radius=0.32, dxfattribs=attr)
        for ang in (0.0, math.pi / 2.0, math.pi, 1.5 * math.pi):
            b.add_line((0.32 * math.cos(ang), 0.32 * math.sin(ang)), (0.56 * math.cos(ang), 0.56 * math.sin(ang)), dxfattribs=attr)
        created.append("BLK_ALUMBRADO_TECHO")

    # 26. BLK_BRAQUETE (SENCICO wall light sconce h=2.10 m)
    if "BLK_BRAQUETE" not in doc.blocks:
        b = doc.blocks.new("BLK_BRAQUETE")
        b.add_line((-0.45, -0.45), (0.45, -0.45), dxfattribs=attr)
        b.add_line((0.0, -0.45), (0.0, -0.10), dxfattribs=attr)
        b.add_circle((0.0, 0.16), radius=0.26, dxfattribs=attr)
        b.add_line((-0.40, 0.16), (0.40, 0.16), dxfattribs=attr)
        b.add_line((0.0, -0.10), (0.0, 0.52), dxfattribs=attr)
        created.append("BLK_BRAQUETE")

    # 27. BLK_TOMACORRIENTE (SENCICO grounded duplex power outlet h=0.30/1.10 m)
    if "BLK_TOMACORRIENTE" not in doc.blocks:
        b = doc.blocks.new("BLK_TOMACORRIENTE")
        b.add_circle((0.0, 0.0), radius=0.32, dxfattribs=attr)
        b.add_line((-0.14, 0.10), (-0.14, 0.54), dxfattribs=attr)
        b.add_line((0.14, 0.10), (0.14, 0.54), dxfattribs=attr)
        b.add_line((0.0, -0.32), (0.0, -0.54), dxfattribs=attr)
        b.add_line((-0.18, -0.54), (0.18, -0.54), dxfattribs=attr)
        created.append("BLK_TOMACORRIENTE")

    # 28. BLK_TABLERO_TD (SENCICO electrical distribution panel h=1.80 m B.S.)
    if "BLK_TABLERO_TD" not in doc.blocks:
        b = doc.blocks.new("BLK_TABLERO_TD")
        b.add_lwpolyline(_rect(-0.55, -0.26, 0.55, 0.26), dxfattribs=attr)
        b.add_line((-0.55, -0.26), (0.55, 0.26), dxfattribs=attr)
        h = b.add_hatch(dxfattribs=attr)
        h.set_solid_fill(color=7)
        h.paths.add_polyline_path([(-0.55, -0.26), (0.55, -0.26), (0.55, 0.26)], is_closed=True)
        created.append("BLK_TABLERO_TD")

    return created


def place_level_marker_plan(
    msp: Any,
    x: float,
    y: float,
    level_text: str = "N.P.T. +0.00",
    scale: float = 0.13,
    layer: str = "A-NIVELES",
) -> None:
    """Place a SENCICO plan level symbol (`BLK_NIVEL_PLANTA`) + right-side `N.P.T.` label."""
    msp.add_blockref(
        "BLK_NIVEL_PLANTA",
        insert=(x, y),
        dxfattribs={"layer": layer, "xscale": scale, "yscale": scale, "zscale": 1.0},
    )
    t = msp.add_text(level_text.upper(), height=round(scale * 0.44, 3), dxfattribs={"layer": layer})
    t.set_placement((x + scale * 0.78, y), align=TextEntityAlignment.MIDDLE_LEFT)


def place_level_marker_section(
    msp: Any,
    x: float,
    y: float,
    level_text: str = "N.P.T. +0.00",
    scale: float = 0.15,
    align_left: bool = False,
    layer: str = "A-NIVELES",
) -> None:
    """Place a SENCICO section/elevation datum triangle (`BLK_NIVEL_CORTE`) + extended horizontal line + label."""
    msp.add_blockref(
        "BLK_NIVEL_CORTE",
        insert=(x, y),
        dxfattribs={"layer": layer, "xscale": scale, "yscale": scale, "zscale": 1.0},
    )
    ext_dir = -1.0 if align_left else 1.0
    line_end = x + ext_dir * (scale * 4.8)
    msp.add_line((x, y), (line_end, y), dxfattribs={"layer": layer})
    txt_h = round(scale * 0.42, 3)
    t = msp.add_text(level_text.upper(), height=txt_h, dxfattribs={"layer": layer})
    t.set_placement(
        (x + ext_dir * (scale * 0.65), y + scale * 0.18),
        align=TextEntityAlignment.BOTTOM_RIGHT if align_left else TextEntityAlignment.BOTTOM_LEFT,
    )


def place_axis_bubble(
    msp: Any,
    x: float,
    y: float,
    label: str = "1",
    radius: float = 0.13,
    layer: str = "A-EJES",
) -> None:
    """Draw a SENCICO structural axis circle bubble (`1, 2, 3...` or `A, B, C...`)."""
    msp.add_circle((x, y), radius=radius, dxfattribs={"layer": layer})
    t = msp.add_text(str(label).upper()[:3], height=round(radius * 0.95, 3), dxfattribs={"layer": "A-TEXTO"})
    t.set_placement((x, y), align=TextEntityAlignment.MIDDLE_CENTER)


def draw_cuadro_de_acabados(
    space: Any,
    x0: float,
    y0: float,
    width: float,
    finishes: list[dict[str, str]] | None = None,
) -> float:
    """Draw a SENCICO Paper Space `CUADRO DE ACABADOS` table (in mm). Returns total height drawn."""
    rows_data = finishes or [
        {
            "ambiente": "AMBIENTE PRINCIPAL",
            "pisos": "Porcelanato / Laminado AC4",
            "zocalos": "Madera / MDF h=0.10m",
            "muros": "Tarrajeo + Latex Satinado",
            "cielo_raso": "Drywall + Pintura Mate",
            "carpinteria": "Melamina 18mm",
        }
    ]
    row_h = 5.2
    header_h = 6.0
    title_h = 6.0
    total_h = title_h + header_h + row_h * len(rows_data)
    y_top = y0 + total_h

    # Outer box & title bar
    space.add_lwpolyline([(x0, y0), (x0 + width, y0), (x0 + width, y_top), (x0, y_top), (x0, y0)], dxfattribs={"layer": "A-DETALLES"})
    space.add_line((x0, y_top - title_h), (x0 + width, y_top - title_h), dxfattribs={"layer": "A-DETALLES"})
    t_title = space.add_text("CUADRO DE ACABADOS (SENCICO / RNE)", height=2.6, dxfattribs={"layer": "A-TEXTO"})
    t_title.set_placement((x0 + width / 2.0, y_top - title_h / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

    cols = [
        ("AMBIENTE", 0.17),
        ("PISOS", 0.17),
        ("ZOCALOS", 0.15),
        ("MUROS", 0.18),
        ("CIELO RASO", 0.17),
        ("CARPINTERIA", 0.16),
    ]
    y_hdr_bot = y_top - title_h - header_h
    space.add_line((x0, y_hdr_bot), (x0 + width, y_hdr_bot), dxfattribs={"layer": "A-DETALLES"})

    cx = x0
    col_bounds: list[tuple[float, float, str]] = []
    for title_c, frac in cols:
        cw = width * frac
        col_bounds.append((cx, cx + cw, title_c.lower().replace(" ", "_")))
        if cx > x0 + 0.1:
            space.add_line((cx, y0), (cx, y_top - title_h), dxfattribs={"layer": "A-DETALLES"})
        th = space.add_text(title_c, height=1.9, dxfattribs={"layer": "A-TEXTO"})
        th.set_placement((cx + cw / 2.0, y_hdr_bot + header_h / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)
        cx += cw

    for idx, r in enumerate(rows_data):
        ry_top = y_hdr_bot - idx * row_h
        ry_bot = ry_top - row_h
        if idx > 0:
            space.add_line((x0, ry_top), (x0 + width, ry_top), dxfattribs={"layer": "A-COTAS"})
        for c0, c1, key in col_bounds:
            val = str(r.get(key) or "-").strip()[:26]
            tv = space.add_text(val, height=1.65, dxfattribs={"layer": "A-TEXTO"})
            tv.set_placement((c0 + 1.4, (ry_top + ry_bot) / 2.0), align=TextEntityAlignment.MIDDLE_LEFT)

    return total_h


def place_furniture_2d_block(
    msp: Any,
    block_name: str,
    bbox_2d: dict[str, float],
    layer: str,
    rotation_deg: float = 0.0,
) -> tuple[float, float]:
    """Insert a unit-normalized 2D CAD block scaled to fit `bbox_2d` exactly. Returns center (cx, cy)."""
    min_x = float(bbox_2d["min_x"])
    max_x = float(bbox_2d["max_x"])
    min_y = float(bbox_2d["min_y"])
    max_y = float(bbox_2d["max_y"])
    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0
    w = max(0.15, max_x - min_x)
    d = max(0.15, max_y - min_y)

    # For sofas/desks/beds where depth > width (vertical orientation in plan), rotate 90° so backrest aligns with long wall
    eff_rot = float(rotation_deg)
    sx, sy = w, d
    if block_name in ("BLK_SOFA", "BLK_ESCRITORIO", "BLK_MESA_COMEDOR") and d > w * 1.15 and abs(eff_rot) < 1.0:
        sx, sy = d, w
        eff_rot = 90.0

    msp.add_blockref(
        block_name,
        insert=(cx, cy),
        dxfattribs={
            "layer": layer,
            "xscale": round(sx, 4),
            "yscale": round(sy, 4),
            "zscale": 1.0,
            "rotation": eff_rot,
        },
    )
    return (cx, cy)


def load_or_create_dxf_document(template_dxf_path: Path | None = None) -> tuple[Any, bool]:
    """Load an external studio `.dxf` template if provided and valid, else create fresh R2018 DXF.

    Returns `(doc, used_template)`.
    """
    if template_dxf_path is not None:
        tpl = Path(template_dxf_path).expanduser().resolve()
        if not tpl.exists():
            raise FileNotFoundError(f"External DXF template not found: {tpl}")
        if tpl.suffix.lower() != ".dxf":
            raise ValueError(
                f"CAD template must be a .dxf file (got '{tpl.suffix}'). Export your .dwt/.dwg template to .dxf once in AutoCAD."
            )
        doc = ezdxf.readfile(str(tpl))
        return doc, True

    return ezdxf.new("R2018", setup=True), False


# =============================================================================
# v1.8.0: SENCICO MULTI-ROOM LABELS, DETAILED OPENINGS & STAIRS 2D
# =============================================================================


def draw_room_annotation_2d(
    msp: Any,
    name: str,
    x: float,
    y: float,
    npt: str = "+0.00",
    area_m2: float | None = None,
    finish: str = "",
) -> None:
    """Draw a SENCICO architectural room stamp: Name + optional Area (m2) + N.P.T. marker + Floor finish."""
    t_room = msp.add_text(name.strip().upper()[:24], height=0.10, dxfattribs={"layer": "A-TEXTO"})
    t_room.set_placement((x, y + 0.10), align=TextEntityAlignment.MIDDLE_CENTER)

    y_cursor = y - 0.04
    if area_m2 is not None and float(area_m2) > 0:
        t_area = msp.add_text(f"A = {float(area_m2):.2f} m2", height=0.052, dxfattribs={"layer": "A-COTAS"})
        t_area.set_placement((x, y_cursor), align=TextEntityAlignment.MIDDLE_CENTER)
        y_cursor -= 0.12

    clean_npt = str(npt or "+0.00").strip()
    npt_label = clean_npt if clean_npt.upper().startswith("N.") else f"N.P.T. {clean_npt}"
    place_level_marker_plan(msp, x - 0.30, y_cursor, level_text=npt_label, scale=0.10)

    if finish and finish.strip():
        t_fin = msp.add_text(finish.strip()[:30], height=0.044, dxfattribs={"layer": "A-COTAS"})
        t_fin.set_placement((x, y_cursor - 0.13), align=TextEntityAlignment.MIDDLE_CENTER)


def draw_sencico_opening_2d(
    msp: Any,
    x1: float,
    y1: float,
    ux: float,
    uy: float,
    nx: float,
    ny: float,
    o_start: float,
    o_end: float,
    half_t: float,
    opening: dict[str, Any],
    default_code: str,
    show_dimensions: bool = True,
) -> dict[str, Any]:
    """Draw a detailed SENCICO door or window symbol (swing/double/sliding/high-window dashed) + technical code/dims."""
    o_kind = str(opening.get("kind", "door")).lower()
    o_style = str(opening.get("style", opening.get("opening_type", ""))).lower()
    o_width = max(0.05, o_end - o_start)
    o_height = float(opening.get("height_m") or (1.20 if o_kind == "window" else 2.10))
    o_sill = float(opening.get("sill_m") or (1.00 if o_kind == "window" else 0.0))
    lbl_code = str(opening.get("code") or default_code).upper()
    o_mid = (o_start + o_end) / 2.0

    def pt(along: float, perp: float) -> tuple[float, float]:
        return (x1 + ux * along + nx * perp, y1 + uy * along + ny * perp)

    if o_kind == "window":
        is_high = o_style in ("high", "alta", "ventana_alta") or o_sill >= 1.50
        layer = "A-PROYECCION" if is_high else "A-PUERTAS-VENTANAS"
        attribs: dict[str, Any] = {"layer": layer}
        if is_high:
            attribs["linetype"] = "DASHED"

        # Outer sill/frame box
        frame = [
            pt(o_start, -half_t),
            pt(o_end, -half_t),
            pt(o_end, half_t),
            pt(o_start, half_t),
            pt(o_start, -half_t),
        ]
        msp.add_lwpolyline(frame, dxfattribs=attribs)

        if o_style in ("sliding", "corrediza") and not is_high:
            # Two overlapping sliding sash panes
            msp.add_line(pt(o_start, half_t * 0.22), pt(o_mid + 0.04, half_t * 0.22), dxfattribs=attribs)
            msp.add_line(pt(o_mid - 0.04, -half_t * 0.22), pt(o_end, -half_t * 0.22), dxfattribs=attribs)
        else:
            # Double glass pane lines
            for off in (-half_t * 0.22, half_t * 0.22):
                msp.add_line(pt(o_start, off), pt(o_end, off), dxfattribs=attribs)

        # SENCICO technical label: V-1 (+ 1.50x1.20/h=1.00)
        tx, ty = pt(o_mid, -(half_t + 0.14))
        t_code = msp.add_text(lbl_code, height=0.058, dxfattribs={"layer": "A-TEXTO"})
        t_code.set_placement((tx, ty), align=TextEntityAlignment.MIDDLE_CENTER)
        if show_dimensions and o_width >= 0.65:
            dx_sub, dy_sub = pt(o_mid, -(half_t + 0.23))
            dim_txt = f"{o_width:.2f}x{o_height:.2f}/h={o_sill:.2f}"
            t_dim = msp.add_text(dim_txt, height=0.038, dxfattribs={"layer": "A-COTAS"})
            t_dim.set_placement((dx_sub, dy_sub), align=TextEntityAlignment.MIDDLE_CENTER)
        return {"kind": "window", "code": lbl_code, "is_high_window": is_high, "layer": layer}

    # --- DOORS (swing 1-leaf, double-leaf, sliding/mampara) ---
    jamb = min(0.045, o_width * 0.08)
    # Draw crisp left & right door jambs
    for j_start, j_end in ((o_start, o_start + jamb), (o_end - jamb, o_end)):
        j_poly = [pt(j_start, -half_t), pt(j_end, -half_t), pt(j_end, half_t), pt(j_start, half_t), pt(j_start, -half_t)]
        msp.add_lwpolyline(j_poly, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})

    if o_style in ("sliding", "corrediza", "mampara"):
        # Overlapping sliding panels + directional arrows
        msp.add_line(pt(o_start + jamb, half_t * 0.28), pt(o_mid + 0.05, half_t * 0.28), dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        msp.add_line(pt(o_mid - 0.05, -half_t * 0.28), pt(o_end - jamb, -half_t * 0.28), dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        # Subtle dashed threshold line
        msp.add_line(pt(o_start, -half_t), pt(o_end, -half_t), dxfattribs={"layer": "A-PROYECCION", "linetype": "DASHED"})
        tx, ty = pt(o_mid, half_t + 0.16)
    elif o_style in ("double", "doble", "doble_hoja") or o_width >= 1.45:
        # Two opposing 90-degree door leaves meeting at center
        leaf_w = max(0.20, (o_width - 2.0 * jamb) / 2.0)
        h_left = pt(o_start + jamb, half_t)
        h_right = pt(o_end - jamb, half_t)
        msp.add_line(h_left, pt(o_start + jamb, half_t + leaf_w), dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        msp.add_line(h_right, pt(o_end - jamb, half_t + leaf_w), dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        base_ang = math.degrees(math.atan2(uy, ux))
        msp.add_arc(center=h_left, radius=leaf_w, start_angle=base_ang, end_angle=base_ang + 90.0, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        msp.add_arc(center=h_right, radius=leaf_w, start_angle=base_ang + 90.0, end_angle=base_ang + 180.0, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        tx, ty = pt(o_mid, half_t + leaf_w * 0.55)
    else:
        # Standard single-leaf swing door (left or right hinge, inward/outward)
        swing_sign = -1.0 if str(opening.get("swing_side", "inward")).lower() in ("out", "outward", "exterior") else 1.0
        hinge_right = str(opening.get("hinge", "left")).lower() in ("right", "derecha")
        leaf_w = max(0.20, o_width - 2.0 * jamb)
        base_ang = math.degrees(math.atan2(uy, ux))
        if hinge_right:
            hinge = pt(o_end - jamb, half_t * swing_sign)
            tip = pt(o_end - jamb, half_t * swing_sign + leaf_w * swing_sign)
            msp.add_line(hinge, tip, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
            a0, a1 = (base_ang + 90.0, base_ang + 180.0) if swing_sign > 0 else (base_ang + 180.0, base_ang + 270.0)
            msp.add_arc(center=hinge, radius=leaf_w, start_angle=a0, end_angle=a1, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        else:
            hinge = pt(o_start + jamb, half_t * swing_sign)
            tip = pt(o_start + jamb, half_t * swing_sign + leaf_w * swing_sign)
            msp.add_line(hinge, tip, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
            a0, a1 = (base_ang, base_ang + 90.0) if swing_sign > 0 else (base_ang - 90.0, base_ang)
            msp.add_arc(center=hinge, radius=leaf_w, start_angle=a0, end_angle=a1, dxfattribs={"layer": "A-PUERTAS-VENTANAS"})
        tx, ty = pt(o_mid, (half_t + leaf_w * 0.45) * swing_sign)

    t_code = msp.add_text(lbl_code, height=0.058, dxfattribs={"layer": "A-TEXTO"})
    t_code.set_placement((tx, ty), align=TextEntityAlignment.MIDDLE_CENTER)
    if show_dimensions and o_width >= 0.65:
        t_dim = msp.add_text(f"{o_width:.2f}x{o_height:.2f}", height=0.038, dxfattribs={"layer": "A-COTAS"})
        t_dim.set_placement((tx, ty - 0.085), align=TextEntityAlignment.MIDDLE_CENTER)

    return {"kind": "door", "style": o_style or "swing", "code": lbl_code}


def draw_sencico_stair_2d(
    msp: Any,
    stair_spec: dict[str, Any],
) -> dict[str, Any]:
    """Draw a SENCICO-compliant 2D architectural stair in plan (`straight`, `L`, or `U`).

    Includes:
      - Solid lines (`A-MOBILIARIO`) for treads below cut height (`step <= cut_step`, ~1.20 m)
      - Diagonal double break/cut line (`A-DETALLES`) across `cut_step`
      - Dashed lines (`A-PROYECCION`, `DASHED`) for projected upper treads above cut height
      - Sequential step numbering (`1, 2, 3... N`)
      - Centerline walking path with start dot, arrowhead, and `SUBE` / `BAJA` label
    """
    shape = str(stair_spec.get("shape", "straight")).strip().upper()
    ox = float(stair_spec.get("x", 0.0))
    oy = float(stair_spec.get("y", 0.0))
    width_m = max(0.75, float(stair_spec.get("width_m", 1.00)))
    tread_m = max(0.22, float(stair_spec.get("tread_m", 0.25)))
    riser_count = max(4, int(stair_spec.get("riser_count", 16)))
    cut_step = max(2, min(riser_count - 1, int(stair_spec.get("cut_step", min(7, riser_count // 2)))))
    rot_deg = float(stair_spec.get("rotation_deg", 0.0))
    dir_label = str(stair_spec.get("direction_label", "SUBE")).strip().upper()
    start_num = int(stair_spec.get("start_number", 1))
    well_m = max(0.05, float(stair_spec.get("well_m", 0.10)))

    rad = math.radians(rot_deg)
    ca, sa = math.cos(rad), math.sin(rad)

    def xform(lx: float, ly: float) -> tuple[float, float]:
        return (round(ox + lx * ca - ly * sa, 4), round(oy + lx * sa + ly * ca, 4))

    def draw_seg(p0: tuple[float, float], p1: tuple[float, float], dashed: bool = False, layer: str | None = None) -> None:
        if dashed:
            msp.add_line(xform(*p0), xform(*p1), dxfattribs={"layer": layer or "A-PROYECCION", "linetype": "DASHED"})
        else:
            msp.add_line(xform(*p0), xform(*p1), dxfattribs={"layer": layer or "A-MOBILIARIO"})

    def draw_step_num(lx: float, ly: float, num: int) -> None:
        t = msp.add_text(str(num), height=0.052, dxfattribs={"layer": "A-TEXTO"})
        t.set_placement(xform(lx, ly), align=TextEntityAlignment.MIDDLE_CENTER)

    def draw_cut_break_line(x_left: float, x_right: float, y_cut: float) -> None:
        # SENCICO diagonal double break line with slight slope across flight width
        dy_diag = tread_m * 0.65
        for off in (-0.022, 0.022):
            p_a = (x_left - 0.04, y_cut - dy_diag * 0.5 + off)
            p_b = (x_right + 0.04, y_cut + dy_diag * 0.5 + off)
            msp.add_line(xform(*p_a), xform(*p_b), dxfattribs={"layer": "A-DETALLES"})

    def draw_arrow_head(tip: tuple[float, float], ux: float, uy: float, size: float = 0.14) -> None:
        nx, ny = -uy, ux
        p_tip = tip
        p_l = (tip[0] - ux * size + nx * size * 0.45, tip[1] - uy * size + ny * size * 0.45)
        p_r = (tip[0] - ux * size - nx * size * 0.45, tip[1] - uy * size - ny * size * 0.45)
        msp.add_line(xform(*p_tip), xform(*p_l), dxfattribs={"layer": "A-DETALLES"})
        msp.add_line(xform(*p_tip), xform(*p_r), dxfattribs={"layer": "A-DETALLES"})

    dashed_count = 0
    solid_count = 0
    walk_pts: list[tuple[float, float]] = []

    if shape == "U":
        n1 = max(2, riser_count // 2)
        n2 = max(2, riser_count - n1)
        len1 = n1 * tread_m
        len2 = n2 * tread_m
        land_y0 = max(len1, len2)
        land_d = width_m
        total_w = 2.0 * width_m + well_m

        # Flight 1 (x in [0, width_m], going +Y from 0 to len1)
        for i in range(n1 + 1):
            y_i = i * tread_m
            is_dash = i > cut_step
            draw_seg((0.0, y_i), (width_m, y_i), dashed=is_dash)
            if i < n1:
                step_no = start_num + i
                draw_step_num(width_m * 0.28, y_i + tread_m * 0.5, step_no)
                if is_dash:
                    dashed_count += 1
                else:
                    solid_count += 1
        # Flight 1 stringers (split at cut_step)
        y_cut1 = min(cut_step, n1) * tread_m
        for sx in (0.0, width_m):
            draw_seg((sx, 0.0), (sx, y_cut1), dashed=False)
            if y_cut1 < land_y0:
                draw_seg((sx, y_cut1), (sx, land_y0), dashed=True)

        # Landing box (top, projected dashed if cut_step < n1)
        land_dash = cut_step < n1
        draw_seg((0.0, land_y0), (0.0, land_y0 + land_d), dashed=land_dash)
        draw_seg((0.0, land_y0 + land_d), (total_w, land_y0 + land_d), dashed=land_dash)
        draw_seg((total_w, land_y0 + land_d), (total_w, land_y0), dashed=land_dash)
        draw_seg((width_m, land_y0), (width_m + well_m, land_y0), dashed=land_dash)

        # Flight 2 (x in [width_m + well_m, total_w], returning -Y from land_y0 down to land_y0 - len2)
        fx2_0 = width_m + well_m
        fx2_1 = total_w
        for j in range(n2 + 1):
            step_idx = n1 + j
            y_j = land_y0 - j * tread_m
            is_dash = step_idx > cut_step
            draw_seg((fx2_0, y_j), (fx2_1, y_j), dashed=is_dash)
            if j < n2:
                step_no = start_num + n1 + j
                draw_step_num(fx2_0 + width_m * 0.72, y_j - tread_m * 0.5, step_no)
                if is_dash:
                    dashed_count += 1
                else:
                    solid_count += 1
        draw_seg((fx2_0, land_y0), (fx2_0, land_y0 - len2), dashed=(n1 + 1 > cut_step))
        draw_seg((fx2_1, land_y0), (fx2_1, land_y0 - len2), dashed=(n1 + 1 > cut_step))

        # Cut break line on flight 1 (or flight 2)
        if cut_step <= n1:
            draw_cut_break_line(0.0, width_m, cut_step * tread_m)
        else:
            draw_cut_break_line(fx2_0, fx2_1, land_y0 - (cut_step - n1) * tread_m)

        # Walk centerline + start circle + arrowhead + SUBE label
        c1x = width_m * 0.58
        c2x = fx2_0 + width_m * 0.42
        walk_pts = [(c1x, tread_m * 0.5), (c1x, land_y0 + land_d * 0.5), (c2x, land_y0 + land_d * 0.5), (c2x, land_y0 - len2 + tread_m * 0.5)]
        msp.add_circle(xform(*walk_pts[0]), radius=0.045, dxfattribs={"layer": "A-DETALLES"})
        for pa, pb in zip(walk_pts[:-1], walk_pts[1:]):
            msp.add_line(xform(*pa), xform(*pb), dxfattribs={"layer": "A-DETALLES"})
        draw_arrow_head(walk_pts[-1], 0.0, -1.0)
        t_dir = msp.add_text(dir_label, height=0.065, dxfattribs={"layer": "A-TEXTO"})
        t_dir.set_placement(xform(width_m * 0.5, -0.14), align=TextEntityAlignment.MIDDLE_CENTER)

    elif shape == "L":
        n1 = max(2, riser_count // 2)
        n2 = max(2, riser_count - n1)
        len1 = n1 * tread_m
        len2 = n2 * tread_m

        # Flight 1 (+Y)
        for i in range(n1 + 1):
            y_i = i * tread_m
            is_dash = i > cut_step
            draw_seg((0.0, y_i), (width_m, y_i), dashed=is_dash)
            if i < n1:
                draw_step_num(width_m * 0.28, y_i + tread_m * 0.5, start_num + i)
                if is_dash:
                    dashed_count += 1
                else:
                    solid_count += 1
        y_cut1 = min(cut_step, n1) * tread_m
        for sx in (0.0, width_m):
            draw_seg((sx, 0.0), (sx, y_cut1), dashed=False)
            if y_cut1 < len1:
                draw_seg((sx, y_cut1), (sx, len1), dashed=True)

        # Corner landing [0..width_m] x [len1..len1+width_m]
        land_dash = cut_step < n1
        draw_seg((0.0, len1), (0.0, len1 + width_m), dashed=land_dash)
        draw_seg((0.0, len1 + width_m), (width_m, len1 + width_m), dashed=land_dash)

        # Flight 2 (+X from x=width_m to width_m + len2, y in [len1, len1 + width_m])
        for j in range(n2 + 1):
            step_idx = n1 + j
            x_j = width_m + j * tread_m
            is_dash = step_idx > cut_step
            draw_seg((x_j, len1), (x_j, len1 + width_m), dashed=is_dash)
            if j < n2:
                draw_step_num(x_j + tread_m * 0.5, len1 + width_m * 0.28, start_num + n1 + j)
                if is_dash:
                    dashed_count += 1
                else:
                    solid_count += 1
        draw_seg((width_m, len1), (width_m + len2, len1), dashed=(n1 + 1 > cut_step))
        draw_seg((width_m, len1 + width_m), (width_m + len2, len1 + width_m), dashed=(n1 + 1 > cut_step))

        if cut_step <= n1:
            draw_cut_break_line(0.0, width_m, cut_step * tread_m)
        else:
            x_c = width_m + (cut_step - n1) * tread_m
            for off in (-0.022, 0.022):
                msp.add_line(xform(x_c - tread_m * 0.3 + off, len1 - 0.04), xform(x_c + tread_m * 0.3 + off, len1 + width_m + 0.04), dxfattribs={"layer": "A-DETALLES"})

        walk_pts = [(width_m * 0.55, tread_m * 0.5), (width_m * 0.55, len1 + width_m * 0.55), (width_m + len2 - tread_m * 0.5, len1 + width_m * 0.55)]
        msp.add_circle(xform(*walk_pts[0]), radius=0.045, dxfattribs={"layer": "A-DETALLES"})
        for pa, pb in zip(walk_pts[:-1], walk_pts[1:]):
            msp.add_line(xform(*pa), xform(*pb), dxfattribs={"layer": "A-DETALLES"})
        draw_arrow_head(walk_pts[-1], 1.0, 0.0)
        t_dir = msp.add_text(dir_label, height=0.065, dxfattribs={"layer": "A-TEXTO"})
        t_dir.set_placement(xform(width_m * 0.5, -0.14), align=TextEntityAlignment.MIDDLE_CENTER)

    else:
        # STRAIGHT single flight along +Y
        total_len = riser_count * tread_m
        for i in range(riser_count + 1):
            y_i = i * tread_m
            is_dash = i > cut_step
            draw_seg((0.0, y_i), (width_m, y_i), dashed=is_dash)
            if i < riser_count:
                draw_step_num(width_m * 0.26, y_i + tread_m * 0.5, start_num + i)
                if is_dash:
                    dashed_count += 1
                else:
                    solid_count += 1

        y_cut = cut_step * tread_m
        for sx in (0.0, width_m):
            draw_seg((sx, 0.0), (sx, y_cut), dashed=False)
            draw_seg((sx, y_cut), (sx, total_len), dashed=True)

        draw_cut_break_line(0.0, width_m, y_cut)

        cx = width_m * 0.58
        walk_pts = [(cx, tread_m * 0.5), (cx, total_len - tread_m * 0.5)]
        msp.add_circle(xform(*walk_pts[0]), radius=0.045, dxfattribs={"layer": "A-DETALLES"})
        msp.add_line(xform(*walk_pts[0]), xform(*walk_pts[1]), dxfattribs={"layer": "A-DETALLES"})
        draw_arrow_head(walk_pts[1], 0.0, 1.0)
        t_dir = msp.add_text(dir_label, height=0.065, dxfattribs={"layer": "A-TEXTO"})
        t_dir.set_placement(xform(width_m * 0.5, -0.14), align=TextEntityAlignment.MIDDLE_CENTER)

    return {
        "shape": shape,
        "riser_count": riser_count,
        "cut_step": cut_step,
        "solid_treads": solid_count,
        "dashed_treads": dashed_count,
        "direction_label": dir_label,
    }

