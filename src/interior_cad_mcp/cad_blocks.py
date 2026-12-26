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

    return created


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
