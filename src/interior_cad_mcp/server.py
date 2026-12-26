"""Unified MCP server (v0.7.0) for SketchUp 2025 (+ LayOut Vector HLR), AutoCAD 2024 (Multi-Sheet Single-DWG, 2D Blocks, External Plan Ingestion, Visual QA), and Gemini Rendering."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # pragma: no cover - compatibility with mcp 1.x
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from .autocad_client import AutoCADClient
from .cad_qa import audit_all_layouts, audit_dxf_quality, render_pdf_to_png
from .config import Settings
from .external_plan import lift_plan_to_sketchup, parse_external_plan
from .gemini_render import GeminiRenderer
from .master_sheet import build_master_project_dxf
from .sketchup_client import SketchUpClient

settings = Settings.from_env()
su = SketchUpClient(
    host=settings.sketchup_host,
    port=settings.sketchup_port,
    timeout_sec=settings.sketchup_timeout_sec,
)
acad = AutoCADClient()
renderer = GeminiRenderer(
    api_key=settings.gemini_api_key,
    model=settings.gemini_image_model,
)

mcp = _MCPServer("interior-cad-mcp")


def _slug(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_\-]+", "_", text.strip())
    return clean.strip("_") or "item"


def _as_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


# =============================================================================
# SKETCHUP 2025 TOOLS (All dimensions & coordinates in METERS)
# =============================================================================


@mcp.tool()
def su_ping() -> str:
    """Verify connection to SketchUp 2025 Ruby MCP Bridge and get active model info."""
    return _as_json(su.call("ping"))


@mcp.tool()
def su_get_model_info() -> str:
    """Inspect active SketchUp 2025 model: entity counts, tags, scenes, selection count, and bounds (meters)."""
    return _as_json(su.call("get_model_info"))


@mcp.tool()
def su_list_entities(tag: str | None = None) -> str:
    """List top-level Groups and ComponentInstances in SketchUp with bounding boxes (meters)."""
    params = {"tag": tag} if tag else {}
    return _as_json(su.call("list_entities", params))


@mcp.tool()
def su_get_selection() -> str:
    """Inspect whatever entities the user currently selected with the mouse in SketchUp 2025."""
    return _as_json(su.call("get_selection"))


@mcp.tool()
def su_inspect_model_deep(max_depth: int = 2) -> str:
    """Deeply inspect an existing SketchUp model: nested groups/components, materials, tags, scenes, and bounds."""
    return _as_json(su.call("inspect_model_deep", {"max_depth": max_depth}))


@mcp.tool()
def su_create_tag(name: str) -> str:
    """Create or ensure a SketchUp Tag (layer) exists."""
    return _as_json(su.call("create_tag", {"name": name}))


@mcp.tool()
def su_set_tag_visibility(name: str, visible: bool) -> str:
    """Show or hide a SketchUp Tag (layer) cleanly."""
    return _as_json(su.call("set_tag_visibility", {"name": name, "visible": visible}))


@mcp.tool()
def su_save_model(filename: str | None = None, backup_copy: bool = True) -> str:
    """Save the active SketchUp .skp model or write a timestamped backup copy before major edits/redesigns."""
    if backup_copy or filename:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = filename or f"sketchup_backup_{stamp}.skp"
        if not fname.lower().endswith(".skp"):
            fname += ".skp"
        out_path = settings.output_dir / "backups" / fname
        return _as_json(su.call("save_model", {"output_path": str(out_path)}))
    return _as_json(su.call("save_model", {}))


@mcp.tool()
def su_create_room_shell(
    width: float,
    depth: float,
    height: float = 2.60,
    wall_thickness: float = 0.15,
    name_prefix: str = "Room",
    origin_x: float = 0.0,
    origin_y: float = 0.0,
    origin_z: float = 0.0,
    include_ceiling: bool = True,
) -> str:
    """Create a complete room shell in SketchUp (floor, 4 perimeter walls, optional ceiling) in METERS."""
    return _as_json(
        su.call(
            "create_room_shell",
            {
                "width": width,
                "depth": depth,
                "height": height,
                "wall_thickness": wall_thickness,
                "name_prefix": name_prefix,
                "origin_x": origin_x,
                "origin_y": origin_y,
                "origin_z": origin_z,
                "include_ceiling": include_ceiling,
            },
        )
    )


@mcp.tool()
def su_create_wall(
    name: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    thickness: float = 0.15,
    height: float = 2.60,
    z: float = 0.0,
    tag: str = "01_ARQ_MUROS",
    color_hex: str | None = None,
) -> str:
    """Create an individual wall segment from (x1, y1) to (x2, y2) in METERS."""
    params: dict[str, Any] = {
        "name": name,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "thickness": thickness,
        "height": height,
        "z": z,
        "tag": tag,
    }
    if color_hex:
        params["color_hex"] = color_hex
    return _as_json(su.call("create_wall", params))


@mcp.tool()
def su_cut_opening(
    wall_name: str,
    offset_m: float,
    width_m: float,
    height_m: float,
    sill_height_m: float = 0.0,
) -> str:
    """Cut a door (sill_height_m=0) or window opening through an existing named wall group (METERS)."""
    return _as_json(
        su.call(
            "cut_opening",
            {
                "wall_name": wall_name,
                "offset_m": offset_m,
                "width_m": width_m,
                "height_m": height_m,
                "sill_height_m": sill_height_m,
            },
        )
    )


@mcp.tool()
def su_create_box_furniture(
    name: str,
    x: float,
    y: float,
    width: float,
    depth: float,
    height: float,
    z: float = 0.0,
    rotation_deg: float = 0.0,
    tag: str = "02_INT_MOBILIARIO",
    color_hex: str | None = None,
) -> str:
    """Create grouped parametric box furniture or carpentry volume in METERS."""
    params: dict[str, Any] = {
        "name": name,
        "x": x,
        "y": y,
        "z": z,
        "width": width,
        "depth": depth,
        "height": height,
        "rotation_deg": rotation_deg,
        "tag": tag,
    }
    if color_hex:
        params["color_hex"] = color_hex
    return _as_json(su.call("create_box_furniture", params))


@mcp.tool()
def su_transform_entity(
    entity_name: str,
    move_m: list[float] | None = None,
    set_position_m: list[float] | None = None,
    rotate_deg: float | None = None,
    scale: list[float] | None = None,
) -> str:
    """Move (delta or absolute min-corner), rotate around Z, or scale an existing SketchUp group/component."""
    params: dict[str, Any] = {"entity_name": entity_name}
    if move_m is not None:
        params["move_m"] = move_m
    if set_position_m is not None:
        params["set_position_m"] = set_position_m
    if rotate_deg is not None:
        params["rotate_deg"] = rotate_deg
    if scale is not None:
        params["scale"] = scale
    return _as_json(su.call("transform_entity", params))


@mcp.tool()
def su_clear_non_structural(
    preserve_tags: list[str] | None = None,
    preserve_names: list[str] | None = None,
) -> str:
    """Clear furniture/decor for a full interior redesign while preserving structural tags (walls, floor, ceiling, openings).

    Pass `preserve_tags=[]` to wipe everything cleanly. Always call `su_save_model(backup_copy=True)` first!
    """
    default_keep = ["01_ARQ_MUROS", "01_ARQ_PISO", "01_ARQ_TECHO", "01_ARQ_VANOS"]
    keep_tags = default_keep if preserve_tags is None else preserve_tags
    return _as_json(
        su.call(
            "clear_non_structural",
            {
                "preserve_tags": keep_tags,
                "preserve_names": preserve_names or [],
            },
        )
    )


@mcp.tool()
def su_list_skp_library(category: str | None = None) -> str:
    """List available local .skp furniture/component files inside SKP_LIBRARY_DIR."""
    base = settings.skp_library_dir
    search_root = (base / category) if category else base
    if not search_root.exists():
        return _as_json(
            {
                "library_dir": str(base),
                "exists": False,
                "files": [],
                "note": "Drop .skp models into category subfolders under SKP_LIBRARY_DIR.",
            }
        )
    files = sorted(
        str(p.relative_to(base))
        for p in search_root.rglob("*.skp")
        if p.is_file()
    )
    return _as_json({"library_dir": str(base), "count": len(files), "files": files})


@mcp.tool()
def su_place_skp_component(
    skp_path: str,
    x: float,
    y: float,
    z: float = 0.0,
    rotation_deg: float = 0.0,
    name: str | None = None,
    tag: str = "02_INT_MOBILIARIO",
    target_width_m: float | None = None,
    target_depth_m: float | None = None,
    target_height_m: float | None = None,
) -> str:
    """Import and place a local .skp model (absolute path or relative to SKP_LIBRARY_DIR) in METERS."""
    candidate = Path(skp_path)
    if not candidate.is_absolute():
        candidate = settings.skp_library_dir / candidate
    params: dict[str, Any] = {
        "skp_path": str(candidate.resolve()),
        "x": x,
        "y": y,
        "z": z,
        "rotation_deg": rotation_deg,
        "tag": tag,
    }
    if name:
        params["name"] = name
    if target_width_m is not None:
        params["target_width_m"] = target_width_m
    if target_depth_m is not None:
        params["target_depth_m"] = target_depth_m
    if target_height_m is not None:
        params["target_height_m"] = target_height_m
    return _as_json(su.call("place_skp_component", params))


@mcp.tool()
def su_save_entity_to_library(
    entity_name: str,
    category: str = "decoracion",
    filename: str | None = None,
) -> str:
    """Save a SketchUp furniture/carpentry group or component as a reusable .skp file inside SKP_LIBRARY_DIR/<category>/."""
    cat_slug = _slug(category).lower()
    raw_name = (filename or entity_name).strip()
    if raw_name.lower().endswith(".skp"):
        raw_name = raw_name[:-4]
    fname = _slug(raw_name).lower() + ".skp"
    dest = (settings.skp_library_dir / cat_slug / fname).resolve()
    return _as_json(
        su.call(
            "save_entity_to_library",
            {
                "entity_name": entity_name,
                "output_path": str(dest),
            },
        )
    )


@mcp.tool()
def su_apply_material(
    entity_name: str,
    material_name: str,
    color_hex: str | None = None,
    texture_path: str | None = None,
    tile_width_m: float | None = None,
    tile_height_m: float | None = None,
    alpha: float | None = None,
) -> str:
    """Apply a solid hex color or image texture to a named SketchUp group or component."""
    params: dict[str, Any] = {
        "entity_name": entity_name,
        "material_name": material_name,
    }
    if color_hex:
        params["color_hex"] = color_hex
    if texture_path:
        params["texture_path"] = str(Path(texture_path).expanduser().resolve())
    if tile_width_m is not None:
        params["tile_width_m"] = tile_width_m
    if tile_height_m is not None:
        params["tile_height_m"] = tile_height_m
    if alpha is not None:
        params["alpha"] = alpha
    return _as_json(su.call("apply_material", params))


@mcp.tool()
def su_create_scene_camera(
    name: str,
    eye_m: list[float],
    target_m: list[float],
    fov_deg: float = 58.0,
    perspective: bool = True,
    two_point_perspective: bool = True,
    hide_tags: list[str] | None = None,
) -> str:
    """Create/update a named SketchUp camera scene (interior perspective or orthographic plan)."""
    up = (
        [0.0, 1.0, 0.0]
        if not perspective
        and abs(eye_m[0] - target_m[0]) < 1e-3
        and abs(eye_m[1] - target_m[1]) < 1e-3
        else [0.0, 0.0, 1.0]
    )
    params: dict[str, Any] = {
        "name": name,
        "eye_m": eye_m,
        "target_m": target_m,
        "up": up,
        "fov_deg": fov_deg,
        "perspective": perspective,
        "two_point_perspective": two_point_perspective,
    }
    if hide_tags:
        params["hide_tags"] = hide_tags
    return _as_json(su.call("create_scene_camera", params))


@mcp.tool()
def su_capture_viewport(
    scene_name: str | None = None,
    filename: str | None = None,
    width: int = 1600,
    height: int = 1000,
) -> str:
    """Export a high-resolution PNG screenshot of a SketchUp scene for visual inspection or AI rendering."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"{_slug(scene_name or 'viewport')}_{stamp}.png"
    out_path = settings.output_dir / "viewports" / fname
    return _as_json(
        su.call(
            "capture_viewport",
            {
                "scene_name": scene_name,
                "output_path": str(out_path),
                "width": width,
                "height": height,
            },
        )
    )


@mcp.tool()
def su_extract_2d_plan(
    exclude_tags: list[str] | None = None,
) -> str:
    """Extract clean flat 2D (Z=0) architectural wall, opening, and furniture footprints from SketchUp."""
    params: dict[str, Any] = {}
    if exclude_tags is not None:
        params["exclude_tags"] = exclude_tags
    return _as_json(su.call("extract_2d_plan", params))


@mcp.tool()
def su_export_2d_dxf(
    scene_name: str | None = None,
    filename: str | None = None,
) -> str:
    """Export a raw DXF file from SketchUp (note: prefer su_extract_2d_plan + acad_build_2d_plan_from_sketchup for clean flat 2D plans)."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"{_slug(scene_name or 'plan')}_{stamp}.dxf"
    if not fname.lower().endswith(".dxf"):
        fname += ".dxf"
    out_path = settings.output_dir / "dxf" / fname
    return _as_json(
        su.call(
            "export_2d_dxf",
            {
                "scene_name": scene_name,
                "output_path": str(out_path),
            },
        )
    )


@mcp.tool()
def su_export_dwg(
    scene_name: str | None = None,
    filename: str | None = None,
) -> str:
    """Export a native .dwg file directly from SketchUp 2025 Pro."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"{_slug(scene_name or 'model')}_{stamp}.dwg"
    if not fname.lower().endswith(".dwg"):
        fname += ".dwg"
    out_path = settings.output_dir / "dwg" / fname
    return _as_json(
        su.call(
            "export_dwg",
            {
                "scene_name": scene_name,
                "output_path": str(out_path),
            },
        )
    )


@mcp.tool()
def su_extract_2d_elevation(
    direction: str = "north",
    depth_slice_m: float | None = None,
    exclude_tags: list[str] | None = None,
) -> str:
    """Extract a flat 2D interior elevation (XZ/YZ projection) from SketchUp looking north/south/east/west.

    Optional `depth_slice_m` filters only elements within that distance of the target wall (e.g., 1.2 m
    for a focal TV wall or kitchen run).
    """
    params: dict[str, Any] = {"direction": direction}
    if depth_slice_m is not None:
        params["depth_slice_m"] = depth_slice_m
    if exclude_tags is not None:
        params["exclude_tags"] = exclude_tags
    return _as_json(su.call("extract_2d_elevation", params))


@mcp.tool()
def su_extract_2d_section(
    orientation: str = "horizontal",
    look_direction: str | None = None,
    cut_coord_m: float | None = None,
    label: str | None = None,
    exclude_tags: list[str] | None = None,
) -> str:
    """Extract a true architectural 2D section cut (horizontal A-A' or vertical B-B') from SketchUp 2025.

    Separates sliced structural walls/slabs (`is_cut=True`) from projected background furniture/carpentry.
    """
    params: dict[str, Any] = {"orientation": orientation}
    if look_direction:
        params["look_direction"] = look_direction
    if cut_coord_m is not None:
        params["cut_coord_m"] = cut_coord_m
    if label:
        params["label"] = label
    if exclude_tags is not None:
        params["exclude_tags"] = exclude_tags
    return _as_json(su.call("extract_2d_section", params))


@mcp.tool()
def su_compute_takeoff_boq(
    export_csv_filename: str | None = None,
) -> str:
    """Compute automatic architectural quantity takeoff (metrado BOQ) from SketchUp: floor/ceiling m2, net wall paint m2, baseboard ml, openings, and furniture inventory.

    Always exports an Excel-ready CSV file under OUTPUT_DIR/metrados/.
    """
    boq = su.call("compute_takeoff_boq", {})
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = export_csv_filename or f"metrado_boq_{stamp}.csv"
    if not fname.lower().endswith(".csv"):
        fname += ".csv"
    csv_path = settings.output_dir / "metrados" / fname
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    summary = boq.get("summary") or {}
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["CATEGORIA", "ELEMENTO", "UNIDAD", "CANTIDAD / MEDIDAS", "OBSERVACION"])
        writer.writerow(["RESUMEN", "Area de piso", "m2", summary.get("floor_area_m2", 0), ""])
        writer.writerow(["RESUMEN", "Area de techo / cielo raso", "m2", summary.get("ceiling_area_m2", 0), ""])
        writer.writerow(["RESUMEN", "Muros brutos", "m2", summary.get("walls_gross_area_m2", 0), ""])
        writer.writerow(["RESUMEN", "Descuento de vanos", "m2", summary.get("openings_area_m2", 0), ""])
        writer.writerow(["RESUMEN", "Muros netos (pintura/acabado)", "m2", summary.get("walls_net_paint_area_m2", 0), ""])
        writer.writerow(["RESUMEN", "Zocalo perimetral neto", "ml", summary.get("baseboard_perimeter_ml", 0), "Descontando puertas"])
        for w in boq.get("walls") or []:
            writer.writerow([
                "MURO",
                w.get("name"),
                "m2",
                w.get("net_paint_area_m2"),
                f"L={w.get('length_m')}m x H={w.get('height_m')}m | Zocalo={w.get('baseboard_ml')}ml",
            ])
        for op in boq.get("openings") or []:
            writer.writerow([
                "VANO",
                f"{op.get('kind')} ({op.get('wall')})",
                "und",
                f"{op.get('width_m')} x {op.get('height_m')} m",
                f"Antepecho={op.get('sill_height_m')}m | Area={op.get('area_m2')}m2",
            ])
        for item in boq.get("furniture") or []:
            writer.writerow([
                "MOBILIARIO",
                item.get("name"),
                "und",
                f"{item.get('width_m')} x {item.get('depth_m')} x {item.get('height_m')} m",
                f"Tag={item.get('tag')} | Mat={item.get('material')}",
            ])

    boq["csv_path"] = str(csv_path)
    return _as_json(boq)


@mcp.tool()
def su_add_dimension_3d(
    start_m: list[float],
    end_m: list[float],
    offset_m: list[float] | None = None,
    tag: str = "05_ARQ_COTAS",
) -> str:
    """Add a native 3D linear dimension in SketchUp placed on a dedicated hideable tag (`05_ARQ_COTAS`)."""
    return _as_json(
        su.call(
            "add_dimension_3d",
            {
                "start_m": start_m,
                "end_m": end_m,
                "offset_m": offset_m or [0.0, 0.0, 0.25],
                "tag": tag,
            },
        )
    )


@mcp.tool()
def su_toggle_dimensions(
    visible: bool,
    tag: str = "05_ARQ_COTAS",
    clear: bool = False,
) -> str:
    """Show or hide all SketchUp 3D dimensions on `05_ARQ_COTAS` in one click (set clear=True to delete them)."""
    return _as_json(
        su.call(
            "toggle_dimensions",
            {
                "visible": visible,
                "tag": tag,
                "clear": clear,
            },
        )
    )


@mcp.tool()
def su_export_layout_vector(
    base_name: str = "proyecto_hlr",
    scenes: list[str] | None = None,
    paper_size: str = "A3",
    scale: int = 50,
    render_mode: str = "vector",
    export_pdf: bool = True,
    export_dwg: bool = False,
) -> str:
    """Export SketchUp 2025 Pro scenes through native LayOut Ruby API with true Vector/Hybrid Hidden Line Removal (HLR).

    Produces a calibrated `.layout` document + optional crisp vector `.pdf`/`.dwg` with zero back-face wireframe bleed
    under `OUTPUT_DIR/layout/`. `render_mode` accepts `"vector"` (pure CAD hidden-line removal) or `"hybrid"` (textures + crisp vector edges).
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = settings.output_dir / "layout"
    out_dir.mkdir(parents=True, exist_ok=True)
    return _as_json(
        su.call(
            "export_layout_vector",
            {
                "output_dir": str(out_dir),
                "base_name": f"{_slug(base_name)}_{stamp}",
                "scenes": scenes or [],
                "paper_size": paper_size,
                "scale": scale,
                "render_mode": render_mode,
                "export_pdf": export_pdf,
                "export_dwg": export_dwg,
            },
        )
    )


@mcp.tool()
def su_delete_entity(entity_name: str) -> str:
    """Delete a SketchUp group or component instance by name or persistent_id."""
    return _as_json(su.call("delete_entity", {"entity_name": entity_name}))


@mcp.tool()
def su_undo() -> str:
    """Undo the last atomic operation in SketchUp 2025."""
    return _as_json(su.call("undo"))


@mcp.tool()
def su_run_ruby(code: str) -> str:
    """Execute custom SketchUp Ruby code inside an undoable operation (advanced escape hatch)."""
    return _as_json(su.call("run_ruby", {"code": code}))


# =============================================================================
# AUTOCAD 2024 TOOLS (Clean Flat 2D Z=0 Plans + Live Active DWG COM)
# =============================================================================


@mcp.tool()
def acad_status() -> str:
    """Check AutoCAD 2024 Windows COM connectivity and DXF toolchain availability."""
    return _as_json(acad.status())


@mcp.tool()
def acad_setup_interior_layers(
    dxf_path: str | None = None,
    apply_to_live_autocad: bool = False,
) -> str:
    """Create standard interior architecture layers and ARCH_METROS dimension style."""
    result: dict[str, Any] = {}
    if dxf_path:
        result["dxf"] = acad.setup_layers_dxf(Path(dxf_path).expanduser().resolve())
    if apply_to_live_autocad:
        result["live_autocad"] = acad.setup_layers_live()
    if not result:
        default_dxf = settings.output_dir / "dxf" / "interior_plan.dxf"
        result["dxf"] = acad.setup_layers_dxf(default_dxf)
    return _as_json(result)


@mcp.tool()
def acad_build_2d_plan_from_sketchup(
    room_title: str = "PLANTA DE DISTRIBUCION AMOBLADA",
    subtitle: str = "ESCALA 1:50  |  COTAS EN METROS",
    filename: str | None = None,
    include_wall_hatch: bool = True,
    include_furniture_labels: bool = True,
    insert_into_active_dwg: bool = True,
    save_dwg_filename: str | None = None,
    exclude_tags: list[str] | None = None,
) -> str:
    """One-step clean flat 2D (Z=0) architectural plan from SketchUp 2025 -> AutoCAD 2024 (.dwg).

    Extracts flat 2D walls, doors/windows, and furniture from SketchUp (zero 3D tilt, zero shadows),
    applies proportional metric ARCH_METROS dimensions (2 decimals) outside the walls, and inserts
    directly into the open AutoCAD 2024 drawing (optionally saving natively as .dwg).
    """
    params: dict[str, Any] = {}
    if exclude_tags is not None:
        params["exclude_tags"] = exclude_tags
    plan_data = su.call("extract_2d_plan", params)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"planta_2d_{_slug(room_title)}_{stamp}.dxf"
    if not fname.lower().endswith(".dxf"):
        fname += ".dxf"
    dxf_path = settings.output_dir / "dxf" / fname

    build_res = acad.build_2d_plan_from_sketchup(
        plan_data=plan_data,
        dxf_path=dxf_path,
        room_title=room_title,
        subtitle=subtitle,
        include_wall_hatch=include_wall_hatch,
        include_furniture_labels=include_furniture_labels,
    )

    out: dict[str, Any] = {"plan_2d": build_res}
    if insert_into_active_dwg:
        try:
            out["autocad_live"] = acad.insert_plan_into_active_dwg(dxf_path, explode=True)
            if save_dwg_filename:
                dwg_name = save_dwg_filename if save_dwg_filename.lower().endswith(".dwg") else f"{save_dwg_filename}.dwg"
                dwg_path = settings.output_dir / "dwg" / dwg_name
                out["saved_dwg"] = acad.save_active_as_dwg(dwg_path)
        except Exception as exc:
            out["autocad_live_note"] = str(exc)

    return _as_json(out)


@mcp.tool()
def acad_add_plan_elements_dxf(
    dxf_path: str,
    rectangles: list[dict[str, Any]] | None = None,
    lines: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    dimensions: list[dict[str, Any]] | None = None,
) -> str:
    """Add 2D walls/furniture rectangles, lines, proportional labels, and ARCH_METROS dimensions to a DXF plan (METERS)."""
    return _as_json(
        acad.add_plan_elements_dxf(
            dxf_path=Path(dxf_path).expanduser().resolve(),
            rectangles=rectangles,
            lines=lines,
            labels=labels,
            dimensions=dimensions,
        )
    )


@mcp.tool()
def acad_insert_plan_into_active_dwg(
    plan_path: str,
    insert_x: float = 0.0,
    insert_y: float = 0.0,
    explode: bool = True,
) -> str:
    """Insert a 2D DXF/DWG plan directly into the user's currently open Drawing in AutoCAD 2024 (Top 2D Wireframe view)."""
    return _as_json(
        acad.insert_plan_into_active_dwg(
            plan_path=Path(plan_path).expanduser().resolve(),
            insert_x=insert_x,
            insert_y=insert_y,
            explode=explode,
        )
    )


@mcp.tool()
def acad_save_active_as_dwg(filename: str) -> str:
    """Save the active AutoCAD 2024 drawing natively as a .dwg file under OUTPUT_DIR/dwg/ (or absolute path)."""
    candidate = Path(filename)
    if not candidate.is_absolute():
        candidate = settings.output_dir / "dwg" / filename
    return _as_json(acad.save_active_as_dwg(candidate))


@mcp.tool()
def acad_build_2d_elevation_from_sketchup(
    direction: str = "north",
    title: str | None = None,
    depth_slice_m: float | None = 1.5,
    filename: str | None = None,
    insert_into_active_dwg: bool = True,
    insert_x: float = 0.0,
    insert_y: float = 0.0,
    save_dwg_filename: str | None = None,
) -> str:
    """One-step interior 2D elevation (XZ/YZ projection) from SketchUp 2025 -> AutoCAD 2024 (.dwg) for carpentry/TV/kitchen walls."""
    params: dict[str, Any] = {"direction": direction}
    if depth_slice_m is not None:
        params["depth_slice_m"] = depth_slice_m
    elev_data = su.call("extract_2d_elevation", params)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"elevacion_{_slug(direction)}_{stamp}.dxf"
    if not fname.lower().endswith(".dxf"):
        fname += ".dxf"
    dxf_path = settings.output_dir / "dxf" / fname

    build_res = acad.build_2d_elevation_from_sketchup(
        elev_data=elev_data,
        dxf_path=dxf_path,
        title=title,
    )
    out: dict[str, Any] = {"elevation_2d": build_res}
    if insert_into_active_dwg:
        try:
            out["autocad_live"] = acad.insert_plan_into_active_dwg(
                dxf_path, insert_x=insert_x, insert_y=insert_y, explode=True
            )
            if save_dwg_filename:
                dwg_name = (
                    save_dwg_filename
                    if save_dwg_filename.lower().endswith(".dwg")
                    else f"{save_dwg_filename}.dwg"
                )
                out["saved_dwg"] = acad.save_active_as_dwg(settings.output_dir / "dwg" / dwg_name)
        except Exception as exc:
            out["autocad_live_note"] = str(exc)
    return _as_json(out)


@mcp.tool()
def acad_add_title_block(
    dxf_path: str,
    project_name: str = "PROYECTO DE DISENO INTERIOR",
    sheet_title: str = "PLANTA DE DISTRIBUCION AMOBLADA",
    sheet_code: str = "A-01",
    paper_size: str = "A3",
    scale: int = 50,
    designer: str = "ARQUITECTURA E INTERIORISMO",
) -> str:
    """Wrap a 2D DXF plan/elevation with an architectural A3/A2/A1 border and cajetin (title block)."""
    return _as_json(
        acad.add_sheet_title_block_dxf(
            dxf_path=Path(dxf_path).expanduser().resolve(),
            project_name=project_name,
            sheet_title=sheet_title,
            sheet_code=sheet_code,
            paper_size=paper_size,
            scale=scale,
            designer=designer,
        )
    )


@mcp.tool()
def acad_build_master_project_dwg(
    project_name: str = "PROYECTO DE DISENO INTERIOR",
    sheet_title: str = "PLANTA AMOBLADA Y CORTES",
    sheet_code: str = "01",
    dwg_filename: str | None = None,
    sections: list[dict[str, Any]] | None = None,
    elevations: list[dict[str, Any]] | None = None,
    extra_sheets: list[str] | None = None,
    ceiling_spec: dict[str, Any] | None = None,
    safety_spec: dict[str, Any] | None = None,
    paper_size: str = "A3",
    preferred_scale: int = 50,
    layout_name: str = "A-01_LAMINA",
    owner: str = "",
    address: str = "",
    designer: str = "",
    drafter: str = "",
    floor_finish_note: str = "Piso laminado / porcelanato",
    include_title_block: bool = True,
    include_furniture_labels: bool = False,
    use_clean_2d_blocks: bool = True,
    template_dxf_path: str | None = None,
    run_visual_qa: bool = True,
    open_in_autocad: bool = True,
    export_pdf: bool = True,
) -> str:
    """Build ONE studio-grade architectural .dwg containing Model Space + 1 to 4 Paper Space Layout sheets (v0.7.0).

    Primary Layout (`A-01_LAMINA`): Planta Amoblada + Cortes A-A'/B-B' (+ optional Elevaciones).
    Optional `extra_sheets` (all added as Layout tabs inside the SAME single `.dwg`!):
      - `"ceiling"` / `"A-02"`: `A-02_CIELO_RASO` — Reflected Ceiling Plan (drywall drop, LED cove, spots, N.F.C.R.) + Detail Sections C-C' / D-D'.
      - `"carpentry"` / `"A-03"`: `A-03_CARPINTERIA` — Interior cabinetry elevations with `ARCH_DETALLE` dims + Paper Space `CUADRO DE VANOS`.
      - `"safety"` / `"S-01"`: `S-01_SEGURIDAD` — INDECI Peru Safety & Evacuation plan (extinguisher, emergency light, exit, route, safe zone) + Legend.
    Also runs automated Visual QA (`run_visual_qa=True`) across EVERY generated Layout tab!
    """
    plan_data = su.call("extract_2d_plan", {})

    sec_specs = (
        [
            {"label": "A-A'", "orientation": "horizontal", "look_direction": "north"},
            {"label": "B-B'", "orientation": "vertical", "look_direction": "east"},
        ]
        if sections is None
        else sections
    )
    elev_specs = [] if elevations is None else elevations

    extracted_sections: list[dict[str, Any]] = []
    for sp in sec_specs:
        sec_params: dict[str, Any] = {
            "orientation": sp.get("orientation", "horizontal"),
            "label": sp.get("label", "A-A'"),
        }
        if sp.get("look_direction"):
            sec_params["look_direction"] = sp["look_direction"]
        if sp.get("cut_coord_m") is not None:
            sec_params["cut_coord_m"] = sp["cut_coord_m"]
        extracted_sections.append(su.call("extract_2d_section", sec_params))

    extracted_elevations: list[dict[str, Any]] = []
    for ep in elev_specs:
        ev_params: dict[str, Any] = {"direction": ep.get("direction", "north")}
        if ep.get("depth_slice_m") is not None:
            ev_params["depth_slice_m"] = ep["depth_slice_m"]
        ev_data = su.call("extract_2d_elevation", ev_params)
        if ep.get("title"):
            ev_data["title"] = ep["title"]
        extracted_elevations.append(ev_data)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_slug = _slug(dwg_filename[:-4] if dwg_filename and dwg_filename.lower().endswith(".dwg") else (dwg_filename or project_name))
    dxf_path = settings.output_dir / "dxf" / f"{base_slug}_master_{stamp}.dxf"
    dwg_path = settings.output_dir / "dwg" / f"{base_slug}.dwg"
    pdf_path = (settings.output_dir / "pdf" / f"{base_slug}_{_slug(sheet_code)}.pdf") if export_pdf else None
    qa_dir = settings.output_dir / "qa"
    qa_png_path = (qa_dir / f"{base_slug}_{_slug(sheet_code)}_qa_{stamp}.png") if run_visual_qa else None

    eff_template = (
        Path(template_dxf_path).expanduser().resolve()
        if template_dxf_path
        else settings.cad_template_path
    )

    build_res = build_master_project_dxf(
        plan_data=plan_data,
        sections=extracted_sections,
        elevations=extracted_elevations,
        dxf_path=dxf_path,
        project_name=project_name,
        sheet_title=sheet_title,
        sheet_code=sheet_code,
        layout_name=layout_name,
        paper_size=paper_size,
        preferred_scale=preferred_scale,
        designer=designer,
        drafter=drafter,
        owner=owner,
        address=address,
        floor_finish_note=floor_finish_note,
        include_title_block=include_title_block,
        include_furniture_labels=include_furniture_labels,
        use_clean_2d_blocks=use_clean_2d_blocks,
        template_dxf_path=eff_template,
        extra_sheets=extra_sheets,
        ceiling_spec=ceiling_spec,
        safety_spec=safety_spec,
    )

    out: dict[str, Any] = {"master_sheet": build_res}
    if run_visual_qa:
        try:
            if build_res.get("extra_sheets"):
                out["visual_qa"] = audit_all_layouts(
                    dxf_path=dxf_path,
                    output_dir=qa_dir,
                    base_slug=f"{base_slug}_{stamp}",
                )
            elif qa_png_path is not None:
                out["visual_qa"] = audit_dxf_quality(
                    dxf_path=dxf_path,
                    layout_name=layout_name,
                    preview_png_path=qa_png_path,
                )
        except Exception as exc:
            out["visual_qa_note"] = str(exc)

    if open_in_autocad:
        extra_pdf_layouts: list[tuple[str, Path]] = []
        if export_pdf:
            for ex in build_res.get("extra_sheets") or []:
                ex_lname = ex["layout_name"]
                ex_code = _slug(ex.get("sheet_code", ex_lname))
                extra_pdf_layouts.append(
                    (ex_lname, settings.output_dir / "pdf" / f"{base_slug}_{ex_code}.pdf")
                )
        try:
            out["autocad_live"] = acad.open_master_into_autocad_dwg(
                dxf_path=dxf_path,
                dwg_path=dwg_path,
                layout_name=layout_name,
                export_pdf_path=pdf_path,
                paper_size=paper_size,
                extra_pdf_layouts=extra_pdf_layouts or None,
            )
        except Exception as exc:
            out["autocad_live_note"] = str(exc)

    return _as_json(out)


@mcp.tool()
def cad_parse_external_plan(
    file_path: str,
    page_index: int = 0,
    scale_denominator: int | None = None,
    roi_normalized: list[float] | None = None,
    wall_layers: list[str] | None = None,
    units_override: str | None = None,
    min_wall_length_m: float = 0.30,
    max_wall_thickness_m: float = 0.45,
) -> str:
    """Parse an external `.dxf` or vector `.pdf` architectural floorplan into meter-scale walls, openings, and labels.

    - For `.dxf`: auto-detects units (`$INSUNITS` or heuristic), filters architectural wall layers, detects double-line
      wall centerlines + thicknesses + door swing `ARC` openings.
    - For `.pdf`: auto-detects architectural scale (`ESC 1/50`, `1:100`, etc.) unless `scale_denominator` is given,
      extracts solid wall poché or parallel vector lines, and supports `roi_normalized=[x0, y0, x1, y1]` (0..1 PDF
      top-left coords, e.g. `[0, 0, 1, 0.56]`) to isolate the Floorplan viewport on a multi-view sheet.
    """
    src = Path(file_path).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fallback_png = settings.output_dir / "qa" / f"raster_plan_{_slug(src.stem)}_{stamp}.png"
    res = parse_external_plan(
        file_path=src,
        page_index=page_index,
        scale_denominator=scale_denominator,
        roi_normalized=roi_normalized,
        wall_layers=wall_layers,
        units_override=units_override,
        min_wall_length_m=min_wall_length_m,
        max_wall_thickness_m=max_wall_thickness_m,
        raster_fallback_png=fallback_png,
    )
    return _as_json(res)


@mcp.tool()
def su_build_3d_from_external_plan(
    file_path: str,
    wall_height_m: float = 2.60,
    page_index: int = 0,
    scale_denominator: int | None = None,
    roi_normalized: list[float] | None = None,
    wall_layers: list[str] | None = None,
    units_override: str | None = None,
    add_floor_slab: bool = True,
    add_ceiling_slab: bool = False,
    wall_color_hex: str = "#F2EFE9",
    floor_color_hex: str = "#D7C6B2",
) -> str:
    """One-step bidirectional CAD -> 3D pipeline: parse an external `.dxf` or vector `.pdf` floorplan and lift walls + floor + openings into SketchUp 2025."""
    src = Path(file_path).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fallback_png = settings.output_dir / "qa" / f"raster_plan_{_slug(src.stem)}_{stamp}.png"
    parsed = parse_external_plan(
        file_path=src,
        page_index=page_index,
        scale_denominator=scale_denominator,
        roi_normalized=roi_normalized,
        wall_layers=wall_layers,
        units_override=units_override,
        raster_fallback_png=fallback_png,
    )
    lifted = lift_plan_to_sketchup(
        su_client=su,
        parsed_plan=parsed,
        wall_height_m=wall_height_m,
        add_floor_slab=add_floor_slab,
        add_ceiling_slab=add_ceiling_slab,
        wall_color_hex=wall_color_hex,
        floor_color_hex=floor_color_hex,
    )
    return _as_json({"parsed_plan_summary": {k: v for k, v in parsed.items() if k != "walls"}, "sketchup_3d": lifted})


@mcp.tool()
def acad_visual_qa_sheet(
    file_path: str,
    layout_name: str | None = None,
    page_index: int = 0,
    width_px: int = 2200,
    dpi: int = 180,
) -> str:
    """Render a `.dxf` (Model or Paper Space Layout with live Viewports) or `.pdf` sheet to PNG and run automated architectural QA checks (text overlaps, empty viewports, standards)."""
    src = Path(file_path).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_png = settings.output_dir / "qa" / f"qa_{_slug(src.stem)}_{stamp}.png"

    if src.suffix.lower() == ".pdf":
        render_info = render_pdf_to_png(pdf_path=src, output_png_path=out_png, page_index=page_index, dpi=dpi)
        return _as_json({"source_type": "pdf", "source_path": str(src), "preview_png": render_info})
    if src.suffix.lower() == ".dxf":
        return _as_json(
            audit_dxf_quality(
                dxf_path=src,
                layout_name=layout_name,
                preview_png_path=out_png,
                width_px=width_px,
            )
        )
    raise ValueError(f"Unsupported QA file format '{src.suffix}'. Supported: .dxf and .pdf.")


@mcp.tool()
def acad_export_active_to_pdf(
    filename: str | None = None,
    paper_size: str = "A3",
    layout_name: str | None = None,
) -> str:
    """Plot/export the active AutoCAD 2024 drawing (or specific Paper Space Layout) directly to PDF under OUTPUT_DIR/pdf/."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"lamina_{stamp}.pdf"
    candidate = Path(fname)
    if not candidate.is_absolute():
        candidate = settings.output_dir / "pdf" / fname
    return _as_json(acad.export_active_to_pdf(candidate, paper_size=paper_size, layout_name=layout_name))


@mcp.tool()
def acad_open_dxf_live(dxf_path: str) -> str:
    """Open a DXF/DWG file inside AutoCAD 2024 on Windows 11 and switch to Top 2D Wireframe view."""
    return _as_json(acad.open_dxf_in_autocad(Path(dxf_path).expanduser().resolve()))


@mcp.tool()
def acad_send_command(command: str) -> str:
    """Send a native AutoCAD command string to the active AutoCAD 2024 document (Windows COM)."""
    return _as_json(acad.send_command_live(command))


# =============================================================================
# GOOGLE GEMINI IMAGE API (NANO BANANA) POST-RENDER TOOLS
# =============================================================================


@mcp.tool()
def render_perspective_gemini(
    viewport_image_path: str,
    instructions: str,
    style: str = "modern contemporary warm minimalism",
    lighting: str = "soft natural daylight with warm indirect LED accents",
    reference_image_paths: list[str] | None = None,
    output_filename: str | None = None,
    preserve_geometry: bool = True,
) -> str:
    """Generate a photorealistic interior render from a SketchUp PNG screenshot via Google Gemini Image API."""
    src = Path(viewport_image_path).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = output_filename or f"render_{_slug(src.stem)}_{stamp}.png"
    out_path = settings.output_dir / "renders" / fname
    refs = [Path(p).expanduser().resolve() for p in (reference_image_paths or [])]

    return _as_json(
        renderer.render_from_viewport(
            viewport_image_path=src,
            instructions=instructions,
            output_path=out_path,
            style=style,
            lighting=lighting,
            reference_images=refs,
            preserve_geometry=preserve_geometry,
        )
    )


@mcp.tool()
def render_relight_existing(
    anchor_render_path: str,
    lighting_instructions: str,
    viewport_image_path: str | None = None,
    extra_instructions: str = "",
    output_filename: str | None = None,
) -> str:
    """Relight an already-approved photorealistic render (e.g. Day -> Night) while locking 100% of furniture, decor, and plant details."""
    anchor = Path(anchor_render_path).expanduser().resolve()
    vp = Path(viewport_image_path).expanduser().resolve() if viewport_image_path else None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = output_filename or f"relight_{_slug(anchor.stem)}_{stamp}.png"
    out_path = settings.output_dir / "renders" / fname

    return _as_json(
        renderer.relight_from_anchor(
            anchor_render_path=anchor,
            lighting_instructions=lighting_instructions,
            output_path=out_path,
            viewport_image_path=vp,
            extra_instructions=extra_instructions,
        )
    )


@mcp.tool()
def render_style_variations(
    viewport_image_path: str,
    base_instructions: str,
    variants: list[dict[str, str]],
    reference_image_paths: list[str] | None = None,
    lock_to_first_render: bool = True,
) -> str:
    """Render lighting or style variants from one SketchUp perspective in batch.

    When `lock_to_first_render=True` (default), Variant 1 renders from the SketchUp viewport and
    Variants 2..N chain off Variant 1 via `relight_from_anchor` so every plant leaf, wood grain,
    vase, curtain fold, and furniture piece stays 100% visually consistent between Day & Night renders.
    """
    src = Path(viewport_image_path).expanduser().resolve()
    refs = [Path(p).expanduser().resolve() for p in (reference_image_paths or [])]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    outputs = []
    anchor_path: Path | None = None

    for idx, var in enumerate(variants, start=1):
        vname = _slug(var.get("name", f"variant_{idx}"))
        out_path = settings.output_dir / "renders" / f"render_{_slug(src.stem)}_{vname}_{stamp}.png"
        extra = var.get("extra_instructions", "")

        if idx == 1 or not lock_to_first_render or anchor_path is None:
            combined = f"{base_instructions}. {extra}".strip()
            res = renderer.render_from_viewport(
                viewport_image_path=src,
                instructions=combined,
                output_path=out_path,
                style=var.get("style", "modern contemporary warm minimalism"),
                lighting=var.get("lighting", "soft natural daylight"),
                reference_images=refs,
                preserve_geometry=True,
            )
            if idx == 1:
                anchor_path = out_path
        else:
            lighting_desc = var.get("lighting", "warm evening interior lighting with 3000K indirect LEDs")
            res = renderer.relight_from_anchor(
                anchor_render_path=anchor_path,
                lighting_instructions=lighting_desc,
                output_path=out_path,
                viewport_image_path=src,
                extra_instructions=extra,
            )
        outputs.append({"variant": vname, **res})

    return _as_json({"count": len(outputs), "locked_to_anchor": lock_to_first_render, "renders": outputs})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
