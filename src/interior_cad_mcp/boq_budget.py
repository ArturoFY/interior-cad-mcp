"""Peruvian Interior Preliminary Budget Estimator & 18 mm Melamine Cutlist Optimizer (v0.9.0).

Provides two production-grade commercial interior deliverables:
  1. `compute_preliminary_budget(...)`: Connects SketchUp BOQ quantity takeoffs (`su_compute_takeoff_boq`)
     with an editable unit-price catalog (`precios_unitarios.json` in PEN S/ or USD $) to generate
     an itemized Excel-ready CSV budget (drywall, paint, flooring, baseboards, doors/windows, lighting,
     optional melamine carpentry, contingency, and optional IGV 18%).
  2. `compute_melamine_cutlist(...)`: Breaks custom carpentry cabinets/desks/bookcases into exact
     18 mm melamine boards + 3 mm MDF backs (in mm), calculates 2 mm & 0.45 mm edge-banding (tapacanto ml),
     packs all pieces onto standard 2440 x 1830 mm boards (4 mm kerf, 15 mm edge trim) using a 2D
     shelf/guillotine bin-packer, exports a Placacentro/Sodimac-ready cutlist CSV, and renders a
     crisp PNG cutting layout diagram via Pillow.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

STANDARD_SHEET_W_MM = 2440
STANDARD_SHEET_H_MM = 1830
DEFAULT_KERF_MM = 4
DEFAULT_TRIM_MM = 15

DEFAULT_UNIT_PRICES_PEN: dict[str, Any] = {
    "_comment": "Catalogo editable de precios unitarios referenciales (Peru, Soles PEN). Edita libremente tus tarifas.",
    "currency_base": "PEN",
    "exchange_rate_usd_pen": 3.75,
    "items": {
        "piso_laminado_porcelanato_m2": {"unit": "m2", "price": 115.0, "label": "Suministro e instalacion de piso (porcelanato/laminado)"},
        "cielo_raso_drywall_m2": {"unit": "m2", "price": 95.0, "label": "Falso cielo raso drywall 12.7 mm (estructura + masillado)"},
        "pintura_muros_m2": {"unit": "m2", "price": 28.0, "label": "Pintura muros interiores (imprimante + 2 manos latex satinado)"},
        "zocalo_ml": {"unit": "ml", "price": 24.0, "label": "Zocalo MDF / madera h=10 cm instalado"},
        "foseado_led_ml": {"unit": "ml", "price": 85.0, "label": "Foseado perimetral drywall + perfil aluminio + tira LED 3000K"},
        "puerta_contraplacada_und": {"unit": "und", "price": 650.0, "label": "Puerta interior contraplacada con marco y cerrajeria"},
        "ventana_aluminio_vidrio_m2": {"unit": "m2", "price": 320.0, "label": "Ventana aluminio/vidrio templado instalada"},
        "punto_iluminacion_und": {"unit": "und", "price": 120.0, "label": "Punto de iluminacion + spot LED empotrado"},
        "melamina_18mm_plancha": {"unit": "plancha", "price": 265.0, "label": "Plancha melamina 18 mm (2.44 x 1.83 m)"},
        "fondo_mdf_3mm_plancha": {"unit": "plancha", "price": 75.0, "label": "Plancha fondo MDF/HDF 3 mm (2.44 x 1.83 m)"},
        "tapacanto_grueso_ml": {"unit": "ml", "price": 6.5, "label": "Tapacanto PVC grueso 2 mm (suministro + enchapado)"},
        "tapacanto_delgado_ml": {"unit": "ml", "price": 3.5, "label": "Tapacanto PVC delgado 0.45 mm (suministro + enchapado)"},
        "servicio_corte_plancha": {"unit": "plancha", "price": 45.0, "label": "Servicio de corte optimizado por plancha"},
        "armado_instalacion_plancha": {"unit": "plancha", "price": 180.0, "label": "Mano de obra armado, herrajes e instalacion por plancha"},
    },
}


def load_or_create_price_catalog(catalog_path: Path) -> dict[str, Any]:
    """Load editable JSON unit-price catalog from disk, creating defaults if absent."""
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    if not catalog_path.exists():
        catalog_path.write_text(json.dumps(DEFAULT_UNIT_PRICES_PEN, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return json.loads(json.dumps(DEFAULT_UNIT_PRICES_PEN))
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    # Merge any missing default keys non-destructively
    items = data.setdefault("items", {})
    for k, v in DEFAULT_UNIT_PRICES_PEN["items"].items():
        if k not in items:
            items[k] = v
    data.setdefault("exchange_rate_usd_pen", 3.75)
    return data


def _generate_cabinet_pieces(spec: dict[str, Any], board_thick_mm: int = 18) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Decompose one melamine furniture cabinet spec into 18mm board pieces & 3mm MDF back panels (mm)."""
    name = str(spec.get("name") or "Mueble_Melamina").strip()
    w_mm = max(200, int(round(float(spec.get("width_m", 1.20)) * 1000)))
    d_mm = max(180, int(round(float(spec.get("depth_m", 0.45)) * 1000)))
    h_mm = max(250, int(round(float(spec.get("height_m", 0.80)) * 1000)))
    t = int(spec.get("thickness_mm", board_thick_mm))

    shelves = int(spec.get("shelves", max(1, int(h_mm // 400) - 1)))
    dividers = int(spec.get("vertical_dividers", max(0, int(w_mm // 750) - 1)))
    doors = int(spec.get("doors", 0))
    drawers = int(spec.get("drawers", 0))
    has_back = bool(spec.get("has_back_mdf", True))
    has_plinth = bool(spec.get("has_plinth", h_mm >= 650))
    plinth_h = 80 if has_plinth else 0

    carcass_h = max(150, h_mm - plinth_h)
    inner_w = max(100, w_mm - 2 * t)
    inner_h = max(100, carcass_h - 2 * t)
    inner_d = max(120, d_mm - (4 if has_back else 0))

    pieces_18: list[dict[str, Any]] = []
    pieces_3: list[dict[str, Any]] = []

    def _add(part: str, length_mm: int, width_mm: int, qty: int, edge_thick_mm: int, edge_thin_mm: int) -> None:
        if length_mm <= 40 or width_mm <= 40 or qty <= 0:
            return
        for idx in range(qty):
            pieces_18.append(
                {
                    "furniture": name,
                    "part": f"{part}_{idx + 1}" if qty > 1 else part,
                    "length_mm": int(length_mm),
                    "width_mm": int(width_mm),
                    "thickness_mm": t,
                    "edge_2mm_ml": round(edge_thick_mm / 1000.0, 3),
                    "edge_045mm_ml": round(edge_thin_mm / 1000.0, 3),
                }
            )

    # 1. Two side panels (laterales)
    _add("Lateral", carcass_h, d_mm, 2, edge_thick_mm=carcass_h, edge_thin_mm=carcass_h + 2 * d_mm)
    # 2. Top & bottom horizontal boards (techo y base)
    _add("Techo_Base", inner_w, d_mm, 2, edge_thick_mm=inner_w, edge_thin_mm=inner_w)
    # 3. Interior shelves (repisas)
    if shelves > 0:
        if dividers > 0:
            bay_w = max(100, int((inner_w - dividers * t) / (dividers + 1)))
            _add("Repisa", bay_w, inner_d - 15, shelves * (dividers + 1), edge_thick_mm=bay_w, edge_thin_mm=0)
        else:
            _add("Repisa", inner_w, inner_d - 15, shelves, edge_thick_mm=inner_w, edge_thin_mm=0)
    # 4. Vertical dividers (divisiones)
    if dividers > 0:
        _add("Division_Vert", inner_h, inner_d - 10, dividers, edge_thick_mm=inner_h, edge_thin_mm=0)
    # 5. Front & back plinth rails (zocalo inferior)
    if has_plinth:
        _add("Zocalo_Mueble", inner_w, plinth_h, 2, edge_thick_mm=0, edge_thin_mm=2 * inner_w)
    # 6. Hinged doors (puertas con 2 mm PVC en los 4 lados)
    if doors > 0:
        door_w = max(150, int((w_mm - (doors + 1) * 3) / doors))
        door_h = max(200, carcass_h - 4)
        _add("Puerta", door_h, door_w, doors, edge_thick_mm=2 * (door_h + door_w), edge_thin_mm=0)
    # 7. Drawers (frente 2mm PVC 4 lados + laterales/trasera)
    if drawers > 0:
        dr_w = max(180, int(inner_w / max(1, dividers + 1)) - 26)
        dr_h = min(220, max(120, int(inner_h / max(2, drawers + 1))))
        dr_d = max(250, min(500, inner_d - 45))
        _add("Frente_Cajon", dr_w + 22, dr_h, drawers, edge_thick_mm=2 * (dr_w + 22 + dr_h), edge_thin_mm=0)
        _add("Lateral_Cajon", dr_d, max(90, dr_h - 35), drawers * 2, edge_thick_mm=0, edge_thin_mm=dr_d)
        _add("Trasera_Cajon", max(120, dr_w - 2 * t), max(90, dr_h - 35), drawers * 2, edge_thick_mm=0, edge_thin_mm=max(120, dr_w - 2 * t))
    # 8. 3 mm MDF/HDF back panel
    if has_back:
        pieces_3.append(
            {
                "furniture": name,
                "part": "Fondo_MDF_3mm",
                "length_mm": max(100, carcass_h - 6),
                "width_mm": max(100, w_mm - 6),
                "thickness_mm": 3,
            }
        )

    return pieces_18, pieces_3


def _pack_pieces_on_sheets(
    pieces: list[dict[str, Any]],
    sheet_w_mm: int = STANDARD_SHEET_W_MM,
    sheet_h_mm: int = STANDARD_SHEET_H_MM,
    kerf_mm: int = DEFAULT_KERF_MM,
    trim_mm: int = DEFAULT_TRIM_MM,
    respect_grain: bool = False,
) -> list[dict[str, Any]]:
    """2D Shelf/Guillotine bin-packer placing pieces onto standard 2440 x 1830 mm sheets."""
    usable_w = sheet_w_mm - 2 * trim_mm
    usable_h = sheet_h_mm - 2 * trim_mm

    # Sort descending by largest side / area (First-Fit Decreasing Height)
    ordered = sorted(pieces, key=lambda p: (max(p["length_mm"], p["width_mm"]), p["length_mm"] * p["width_mm"]), reverse=True)

    sheets: list[dict[str, Any]] = []

    def _new_sheet() -> dict[str, Any]:
        return {
            "sheet_index": len(sheets) + 1,
            "sheet_w_mm": sheet_w_mm,
            "sheet_h_mm": sheet_h_mm,
            "shelves": [],  # list of {y, height, x_cursor}
            "placements": [],
        }

    for pc in ordered:
        pw, ph = int(pc["length_mm"]), int(pc["width_mm"])
        # Clamp oversized pieces gracefully to usable sheet dimensions
        if pw > usable_w and ph <= usable_w and not respect_grain:
            pw, ph = ph, pw
        pw = min(pw, usable_w)
        ph = min(ph, usable_h)

        orientations = [(pw, ph, False)]
        if not respect_grain and pw != ph and ph <= usable_w and pw <= usable_h:
            orientations.append((ph, pw, True))

        placed = False
        for sh in sheets:
            # Try fitting into existing shelf
            for shelf in sh["shelves"]:
                for ow, oh, rot in orientations:
                    if oh <= shelf["height"] and shelf["x_cursor"] + ow <= usable_w:
                        sh["placements"].append(
                            {
                                **pc,
                                "x_mm": trim_mm + shelf["x_cursor"],
                                "y_mm": trim_mm + shelf["y"],
                                "placed_w_mm": ow,
                                "placed_h_mm": oh,
                                "rotated": rot,
                            }
                        )
                        shelf["x_cursor"] += ow + kerf_mm
                        placed = True
                        break
                if placed:
                    break
            if placed:
                break

            # Try opening a new shelf on this sheet
            used_y = sum(s["height"] + kerf_mm for s in sh["shelves"])
            # Pick orientation that minimizes shelf height while fitting width
            best_ori = min(
                (o for o in orientations if o[0] <= usable_w and used_y + o[1] <= usable_h),
                key=lambda o: o[1],
                default=None,
            )
            if best_ori is not None:
                ow, oh, rot = best_ori
                sh["shelves"].append({"y": used_y, "height": oh, "x_cursor": ow + kerf_mm})
                sh["placements"].append(
                    {
                        **pc,
                        "x_mm": trim_mm,
                        "y_mm": trim_mm + used_y,
                        "placed_w_mm": ow,
                        "placed_h_mm": oh,
                        "rotated": rot,
                    }
                )
                placed = True
                break

        if not placed:
            sh = _new_sheet()
            # Choose orientation minimizing height for the first shelf
            best_ori = min((o for o in orientations if o[0] <= usable_w and o[1] <= usable_h), key=lambda o: o[1], default=(pw, ph, False))
            ow, oh, rot = best_ori
            sh["shelves"].append({"y": 0, "height": oh, "x_cursor": ow + kerf_mm})
            sh["placements"].append(
                {
                    **pc,
                    "x_mm": trim_mm,
                    "y_mm": trim_mm,
                    "placed_w_mm": ow,
                    "placed_h_mm": oh,
                    "rotated": rot,
                }
            )
            sheets.append(sh)

    # Compute utilization stats per sheet
    sheet_area = float(sheet_w_mm * sheet_h_mm)
    for sh in sheets:
        used_area = sum(p["placed_w_mm"] * p["placed_h_mm"] for p in sh["placements"])
        sh["utilization_pct"] = round(100.0 * used_area / sheet_area, 1)
        sh["waste_pct"] = round(100.0 - sh["utilization_pct"], 1)
        sh.pop("shelves", None)

    return sheets


def _render_cutlist_diagram_png(sheets: list[dict[str, Any]], png_path: Path) -> str | None:
    """Render a crisp visual 2D melamine cutting layout diagram (all packed sheets) via Pillow."""
    if not sheets:
        return None
    png_path.parent.mkdir(parents=True, exist_ok=True)
    n_sh = len(sheets)
    cols = 2 if n_sh > 1 else 1
    rows = math.ceil(n_sh / cols)

    pad = 40
    header_h = 54
    cell_w = 820
    cell_h = int(round(cell_w * STANDARD_SHEET_H_MM / STANDARD_SHEET_W_MM))
    img_w = cols * cell_w + (cols + 1) * pad
    img_h = rows * (cell_h + header_h) + (rows + 1) * pad

    img = Image.new("RGB", (img_w, img_h), (250, 250, 248))
    draw = ImageDraw.Draw(img)

    font_sm = ImageFont.load_default()
    font_hdr = ImageFont.load_default()
    for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"):
        if Path(fp).exists():
            try:
                font_sm = ImageFont.truetype(fp, 12)
                font_hdr = ImageFont.truetype(fp, 16)
                break
            except Exception:
                pass

    palette = [
        (232, 221, 205),
        (206, 226, 222),
        (228, 219, 234),
        (238, 228, 200),
        (210, 224, 240),
    ]
    furn_names = sorted({pl["furniture"] for sh in sheets for pl in sh["placements"]})
    furn_color = {fn: palette[i % len(palette)] for i, fn in enumerate(furn_names)}

    for idx, sh in enumerate(sheets):
        r, c = divmod(idx, cols)
        ox = pad + c * (cell_w + pad)
        oy = pad + r * (cell_h + header_h + pad) + header_h
        scale = cell_w / float(sh["sheet_w_mm"])

        draw.text(
            (ox, oy - 32),
            f"PLANCHA #{sh['sheet_index']}  ({sh['sheet_w_mm']}x{sh['sheet_h_mm']} mm)  |  Uso: {sh['utilization_pct']}%  |  Merma: {sh['waste_pct']}%",
            fill=(25, 25, 25),
            font=font_hdr,
        )
        # Sheet outline (light warm gray waste area)
        draw.rectangle([ox, oy, ox + cell_w, oy + cell_h], fill=(235, 235, 232), outline=(40, 40, 40), width=2)

        for pl in sh["placements"]:
            x0 = ox + int(round(pl["x_mm"] * scale))
            y0 = oy + int(round(pl["y_mm"] * scale))
            x1 = ox + int(round((pl["x_mm"] + pl["placed_w_mm"]) * scale))
            y1 = oy + int(round((pl["y_mm"] + pl["placed_h_mm"]) * scale))
            fill_c = furn_color.get(pl["furniture"], palette[0])
            draw.rectangle([x0, y0, x1, y1], fill=fill_c, outline=(45, 45, 45), width=1)
            bw, bh = x1 - x0, y1 - y0
            if bw > 65 and bh > 36:
                lbl = f"{pl['part'][:16]}\n{pl['placed_w_mm']}x{pl['placed_h_mm']}"
                draw.text((x0 + 5, y0 + 4), lbl, fill=(20, 20, 20), font=font_sm)
            elif bw > 110 and bh >= 16:
                lbl = f"{pl['part'][:12]} {pl['placed_w_mm']}x{pl['placed_h_mm']}"
                draw.text((x0 + 5, y0 + 2), lbl, fill=(20, 20, 20), font=font_sm)

    img.save(str(png_path), "PNG")
    return str(png_path)


def compute_melamine_cutlist(
    furniture_specs: list[dict[str, Any]],
    output_csv_path: Path,
    diagram_png_path: Path | None = None,
    sheet_w_mm: int = STANDARD_SHEET_W_MM,
    sheet_h_mm: int = STANDARD_SHEET_H_MM,
    kerf_mm: int = DEFAULT_KERF_MM,
    respect_grain: bool = False,
) -> dict[str, Any]:
    """Generate 18 mm melamine cutlist, 2D sheet optimization (2.44x1.83 m), tapacanto ml, CSV, and PNG diagram."""
    all_18: list[dict[str, Any]] = []
    all_3: list[dict[str, Any]] = []
    for sp in furniture_specs:
        p18, p3 = _generate_cabinet_pieces(sp)
        all_18.extend(p18)
        all_3.extend(p3)

    sheets_18 = _pack_pieces_on_sheets(all_18, sheet_w_mm=sheet_w_mm, sheet_h_mm=sheet_h_mm, kerf_mm=kerf_mm, respect_grain=respect_grain)
    sheets_3 = _pack_pieces_on_sheets(all_3, sheet_w_mm=sheet_w_mm, sheet_h_mm=sheet_h_mm, kerf_mm=kerf_mm, respect_grain=False)

    edge_2mm_net = round(sum(p["edge_2mm_ml"] for p in all_18), 2)
    edge_045mm_net = round(sum(p["edge_045mm_ml"] for p in all_18), 2)
    # Standard 10% workshop edge-banding allowance
    edge_2mm_buy = round(edge_2mm_net * 1.10, 2)
    edge_045mm_buy = round(edge_045mm_net * 1.10, 2)

    avg_util = round(sum(s["utilization_pct"] for s in sheets_18) / len(sheets_18), 1) if sheets_18 else 0.0

    output_csv_path.parent.mkdir(parents=True, exist_ok=True)
    with output_csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["MUEBLE", "PIEZA", "ESPESOR_MM", "LARGO_MM", "ANCHO_MM", "TAPACANTO_2MM_ML", "TAPACANTO_045MM_ML", "PLANCHA_#"])
        for sh in sheets_18:
            for pl in sh["placements"]:
                w.writerow([
                    pl["furniture"], pl["part"], pl["thickness_mm"],
                    pl["length_mm"], pl["width_mm"],
                    pl["edge_2mm_ml"], pl["edge_045mm_ml"], sh["sheet_index"],
                ])
        for sh in sheets_3:
            for pl in sh["placements"]:
                w.writerow([pl["furniture"], pl["part"], 3, pl["length_mm"], pl["width_mm"], 0.0, 0.0, f"MDF-{sh['sheet_index']}"])
        w.writerow([])
        w.writerow(["RESUMEN", "CANTIDAD", "UNIDAD", "DETALLE"])
        w.writerow(["Planchas Melamina 18mm", len(sheets_18), "plancha", f"{sheet_w_mm}x{sheet_h_mm} mm (uso promedio {avg_util}%)"])
        w.writerow(["Planchas Fondo MDF 3mm", len(sheets_3), "plancha", f"{sheet_w_mm}x{sheet_h_mm} mm"])
        w.writerow(["Tapacanto PVC 2mm (+10%)", edge_2mm_buy, "ml", f"Neto: {edge_2mm_net} ml"])
        w.writerow(["Tapacanto PVC 0.45mm (+10%)", edge_045mm_buy, "ml", f"Neto: {edge_045mm_net} ml"])

    png_saved = _render_cutlist_diagram_png(sheets_18, diagram_png_path) if diagram_png_path else None

    return {
        "furniture_count": len(furniture_specs),
        "total_pieces_18mm": len(all_18),
        "total_pieces_mdf_3mm": len(all_3),
        "sheets_melamina_18mm": len(sheets_18),
        "sheets_mdf_3mm": len(sheets_3),
        "sheet_size_mm": [sheet_w_mm, sheet_h_mm],
        "average_utilization_pct": avg_util,
        "tapacanto_2mm_net_ml": edge_2mm_net,
        "tapacanto_2mm_buy_ml": edge_2mm_buy,
        "tapacanto_045mm_net_ml": edge_045mm_net,
        "tapacanto_045mm_buy_ml": edge_045mm_buy,
        "csv_path": str(output_csv_path),
        "diagram_png_path": png_saved,
    }


def compute_preliminary_budget(
    boq_data: dict[str, Any],
    catalog_path: Path,
    output_csv_path: Path,
    currency: str = "PEN",
    include_ceiling_drywall: bool = True,
    led_cove_ml: float = 0.0,
    lighting_points: int = 6,
    melamine_summary: dict[str, Any] | None = None,
    contingency_pct: float = 10.0,
    include_igv: bool = False,
) -> dict[str, Any]:
    """Compute a Peruvian preliminary interior design budget from SketchUp BOQ + optional melamine cutlist."""
    catalog = load_or_create_price_catalog(catalog_path)
    items_cat = catalog["items"]
    fx = float(catalog.get("exchange_rate_usd_pen", 3.75) or 3.75)
    cur = currency.strip().upper()
    if cur not in ("PEN", "USD"):
        cur = "PEN"
    rate = 1.0 if cur == "PEN" else (1.0 / fx)
    sym = "S/" if cur == "PEN" else "US$"

    summary = boq_data.get("summary") or {}
    openings = boq_data.get("openings_schedule") or []

    floor_m2 = float(summary.get("floor_area_m2", 0.0))
    ceiling_m2 = float(summary.get("ceiling_area_m2", 0.0)) or floor_m2
    paint_m2 = float(summary.get("net_wall_paint_area_m2", 0.0))
    baseboard_ml = float(summary.get("net_baseboard_length_ml", 0.0))

    door_count = sum(1 for o in openings if str(o.get("kind", "door")).lower() == "door")
    window_m2 = sum(
        float(o.get("width_m", 1.2)) * float(o.get("height_m", 1.2))
        for o in openings
        if str(o.get("kind", "")).lower() == "window"
    )

    lines: list[dict[str, Any]] = []

    def _add_line(key: str, qty: float) -> None:
        if qty <= 0.001:
            return
        meta = items_cat.get(key)
        if not meta:
            return
        pu = round(float(meta["price"]) * rate, 2)
        sub = round(qty * pu, 2)
        lines.append(
            {
                "code": key,
                "partida": meta["label"],
                "unit": meta["unit"],
                "quantity": round(qty, 2),
                "unit_price": pu,
                "subtotal": sub,
            }
        )

    _add_line("piso_laminado_porcelanato_m2", floor_m2)
    if include_ceiling_drywall:
        _add_line("cielo_raso_drywall_m2", ceiling_m2)
    _add_line("pintura_muros_m2", paint_m2)
    _add_line("zocalo_ml", baseboard_ml)
    if led_cove_ml > 0:
        _add_line("foseado_led_ml", led_cove_ml)
    if door_count > 0:
        _add_line("puerta_contraplacada_und", float(door_count))
    if window_m2 > 0:
        _add_line("ventana_aluminio_vidrio_m2", window_m2)
    if lighting_points > 0:
        _add_line("punto_iluminacion_und", float(lighting_points))

    if melamine_summary:
        sh18 = int(melamine_summary.get("sheets_melamina_18mm", 0))
        sh3 = int(melamine_summary.get("sheets_mdf_3mm", 0))
        _add_line("melamina_18mm_plancha", float(sh18))
        _add_line("fondo_mdf_3mm_plancha", float(sh3))
        _add_line("tapacanto_grueso_ml", float(melamine_summary.get("tapacanto_2mm_buy_ml", 0.0)))
        _add_line("tapacanto_delgado_ml", float(melamine_summary.get("tapacanto_045mm_buy_ml", 0.0)))
        _add_line("servicio_corte_plancha", float(sh18 + sh3))
        _add_line("armado_instalacion_plancha", float(sh18))

    direct_cost = round(sum(ln["subtotal"] for ln in lines), 2)
    contingency = round(direct_cost * (contingency_pct / 100.0), 2)
    subtotal_pre_igv = round(direct_cost + contingency, 2)
    igv = round(subtotal_pre_igv * 0.18, 2) if include_igv else 0.0
    grand_total = round(subtotal_pre_igv + igv, 2)

    output_csv_path.parent.mkdir(parents=True, exist_ok=True)
    with output_csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["PARTIDA", "UNIDAD", "METRADO", f"P.U. ({sym})", f"SUBTOTAL ({sym})"])
        for ln in lines:
            w.writerow([ln["partida"], ln["unit"], ln["quantity"], f"{ln['unit_price']:.2f}", f"{ln['subtotal']:.2f}"])
        w.writerow([])
        w.writerow(["COSTO DIRECTO", "", "", "", f"{direct_cost:.2f}"])
        w.writerow([f"IMPREVISTOS ({contingency_pct:.0f}%)", "", "", "", f"{contingency:.2f}"])
        if include_igv:
            w.writerow(["IGV (18%)", "", "", "", f"{igv:.2f}"])
        w.writerow([f"TOTAL PRESUPUESTO ESTIMADO ({cur})", "", "", "", f"{grand_total:.2f}"])

    return {
        "currency": cur,
        "currency_symbol": sym,
        "catalog_path": str(catalog_path),
        "csv_path": str(output_csv_path),
        "line_items": lines,
        "direct_cost": direct_cost,
        "contingency_pct": contingency_pct,
        "contingency_amount": contingency,
        "igv_included": include_igv,
        "igv_amount": igv,
        "grand_total": grand_total,
    }
