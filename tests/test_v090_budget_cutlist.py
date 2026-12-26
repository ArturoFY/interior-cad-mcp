"""Tests for v0.9.0 Peruvian Budget Estimator (PEN/USD) & 18 mm Melamine Cutlist Optimizer."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from interior_cad_mcp.boq_budget import (
    compute_melamine_cutlist,
    compute_preliminary_budget,
    load_or_create_price_catalog,
)


def test_melamine_cutlist_2d_packing_and_diagram(tmp_path: Path):
    specs = [
        {"name": "Librero_Estudio", "width_m": 2.40, "depth_m": 0.35, "height_m": 2.20, "shelves": 4, "vertical_dividers": 2, "doors": 2},
        {"name": "Escritorio_Doble", "width_m": 2.20, "depth_m": 0.60, "height_m": 0.75, "shelves": 1, "vertical_dividers": 1, "drawers": 3},
    ]
    csv_out = tmp_path / "despiece.csv"
    png_out = tmp_path / "plan_corte.png"
    res = compute_melamine_cutlist(specs, output_csv_path=csv_out, diagram_png_path=png_out)

    assert res["furniture_count"] == 2
    assert res["total_pieces_18mm"] >= 30
    assert res["sheets_melamina_18mm"] >= 2
    assert res["sheets_mdf_3mm"] >= 1
    assert res["tapacanto_2mm_buy_ml"] > res["tapacanto_2mm_net_ml"] > 0
    assert csv_out.exists()
    assert png_out.exists()
    img = Image.open(png_out)
    assert img.width > 800 and img.height > 500


def test_preliminary_budget_pen_and_usd_with_custom_catalog(tmp_path: Path):
    cat_path = tmp_path / "precios_unitarios.json"
    cat = load_or_create_price_catalog(cat_path)
    assert cat_path.exists()
    assert cat["items"]["pintura_muros_m2"]["price"] == 28.0

    boq = {
        "summary": {
            "floor_area_m2": 18.0,
            "ceiling_area_m2": 18.0,
            "net_wall_paint_area_m2": 42.0,
            "net_baseboard_length_ml": 15.5,
        },
        "openings_schedule": [
            {"kind": "door", "width_m": 0.90, "height_m": 2.10},
            {"kind": "window", "width_m": 2.00, "height_m": 1.30},
        ],
    }
    mel = {"sheets_melamina_18mm": 4, "sheets_mdf_3mm": 1, "tapacanto_2mm_buy_ml": 32.0, "tapacanto_045mm_buy_ml": 25.0}

    bud_pen = compute_preliminary_budget(
        boq, cat_path, tmp_path / "presupuesto_pen.csv",
        currency="PEN", led_cove_ml=14.0, lighting_points=6, melamine_summary=mel, include_igv=True,
    )
    assert bud_pen["currency"] == "PEN"
    assert bud_pen["grand_total"] > bud_pen["direct_cost"] > 5000.0
    assert bud_pen["igv_amount"] > 0
    assert (tmp_path / "presupuesto_pen.csv").exists()

    bud_usd = compute_preliminary_budget(
        boq, cat_path, tmp_path / "presupuesto_usd.csv",
        currency="USD", led_cove_ml=14.0, lighting_points=6, melamine_summary=mel, include_igv=False,
    )
    assert bud_usd["currency"] == "USD"
    assert bud_usd["igv_amount"] == 0.0
    assert bud_usd["grand_total"] < bud_pen["grand_total"]
