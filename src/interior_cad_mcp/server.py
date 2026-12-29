"""Unified MCP server (v1.1.0 — 43 lean tools) for SketchUp 2025 (+ LayOut HLR, Web GLB & Multi-Instance), AutoCAD 2024 (Multi-Sheet DWG, 2D Blocks, External Plans, Visual QA, Melamine & Budget), Gemini Rendering, and VPS Client 3D Portal."""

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
from .boq_budget import compute_melamine_cutlist, compute_preliminary_budget
from .cad_qa import audit_all_layouts, audit_dxf_quality, render_pdf_to_png
from .config import Settings
from .external_plan import lift_plan_to_sketchup, parse_external_plan
from .gemini_render import GeminiRenderer
from .glb_exporter import build_glb_from_sketchup_mesh
from .master_sheet import build_master_project_dxf
from .portal_publisher import publish_project_to_portal, save_local_portal_bundle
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
def su_ping(discover_all: bool = False, switch_port: int | None = None) -> str:
    """Verify SketchUp 2025 Ruby MCP Bridge connection, discover multiple open SketchUp instances (`discover_all=True`), or switch active port (`switch_port=9877`)."""
    out: dict[str, Any] = {}
    if switch_port is not None:
        out["switched"] = su.switch_port(switch_port)
    if discover_all:
        out["instances"] = su.discover_instances()
        return _as_json(out)
    out["ping"] = su.call("ping")
    out["active_port"] = su.port
    return _as_json(out)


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
def su_manage_tag(name: str, action: str = "create") -> str:
    """Create, show, or hide a SketchUp Tag (layer). `action`: `create`, `show`, `hide`."""
    act = action.strip().lower()
    if act == "create":
        return _as_json(su.call("create_tag", {"name": name}))
    if act in ("show", "hide"):
        return _as_json(su.call("set_tag_visibility", {"name": name, "visible": act == "show"}))
    raise ValueError(f"Unknown su_manage_tag action '{action}'. Use: create, show, hide.")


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
def su_create_detailed_furniture(
    furniture_type: str,
    name: str | None = None,
    style: str = "japandi",
    x: float = 0.0,
    y: float = 0.0,
    z: float = 0.0,
    width_m: float | None = None,
    depth_m: float | None = None,
    height_m: float | None = None,
    rotation_deg: float = 0.0,
    primary_hex: str | None = None,
    secondary_hex: str | None = None,
    accent_hex: str | None = None,
    metal_hex: str | None = None,
    led_hex: str | None = None,
    shelves: int | None = None,
    dividers: int | None = None,
    tag: str | None = None,
    save_to_library: bool = False,
    library_category: str | None = None,
) -> str:
    """Create detailed multi-part studio-grade 3D furniture & architectural accents in SketchUp 2025 (v1.6.0).

    Prefer this tool over `su_create_box_furniture` whenever a real interior piece is modeled (after checking `su_list_skp_library`).
    Supported `furniture_type` presets (14 families):
      - Seating: `sofa`, `armchair`/`poltrona`, `chair`/`silla`, `gamer_chair`
      - Sleep & Work: `bed`/`cama`, `desk`/`escritorio`, `gamer_desk` (RGB LED bar, dual monitors, riser, tempered-glass PC tower)
      - Storage & Millwork: `bookshelf`/`librero`, `tv_unit`/`mueble_tv`, `wardrobe`/`closet`, `dining_table`/`comedor`, `coffee_table`/`mesa_centro`
      - Architectural Accents & Decor: `acoustic_panel`/`listonado`, `boiserie_wall`, `floor_lamp`, `pendant_lamp`, `plant`, `curtain`/`blackout`
    Supported `style` palettes (9 presets):
      `minimalista`, `japandi`, `japones`, `clasico`, `contemporaneo`, `industrial`, `nordico`, `wabi_sabi`, `gamer`.
    Set `save_to_library=True` to automatically save the generated component into `SKP_LIBRARY_DIR/<library_category>/`.
    """
    payload: dict[str, Any] = {
        "furniture_type": furniture_type,
        "style": style,
        "x": x,
        "y": y,
        "z": z,
        "rotation_deg": rotation_deg,
    }
    if name:
        payload["name"] = name
    for k, v in (
        ("width_m", width_m),
        ("depth_m", depth_m),
        ("height_m", height_m),
        ("primary_hex", primary_hex),
        ("secondary_hex", secondary_hex),
        ("accent_hex", accent_hex),
        ("metal_hex", metal_hex),
        ("led_hex", led_hex),
        ("shelves", shelves),
        ("dividers", dividers),
        ("tag", tag),
    ):
        if v is not None:
            payload[k] = v

    if save_to_library:
        cat_slug = _slug(library_category or furniture_type).lower()
        fname = _slug(name or f"{furniture_type}_{style}").lower() + ".skp"
        payload["save_to_library_path"] = str((settings.skp_library_dir / cat_slug / fname).resolve())

    return _as_json(su.call("create_detailed_furniture", payload))


@mcp.tool()
def su_list_skp_library(category: str | None = None, query: str | None = None) -> str:
    """List & smart-search local reusable .skp furniture/component files inside SKP_LIBRARY_DIR (v1.6.0).

    Always call this BEFORE modeling generic furniture to reuse existing studio components in `D:\\Libreria_SKP`.
    """
    base = settings.skp_library_dir
    search_root = (base / category) if category else base
    if not search_root.exists():
        return _as_json(
            {
                "library_dir": str(base),
                "exists": False,
                "count": 0,
                "files": [],
                "entries": [],
                "note": "Drop .skp models into category subfolders under SKP_LIBRARY_DIR or set save_to_library=True in su_create_detailed_furniture.",
            }
        )

    tokens = [tok for tok in (query or "").strip().lower().replace("-", " ").replace("_", " ").split() if tok]
    entries: list[dict[str, Any]] = []
    for p in sorted(search_root.rglob("*.skp")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(base)).replace("\\", "/")
        hay = rel.lower().replace("-", " ").replace("_", " ")
        if tokens and not any(tok in hay for tok in tokens):
            continue
        score = sum(1 for tok in tokens if tok in hay) if tokens else 0
        parts = rel.split("/")
        entries.append(
            {
                "relative_path": rel,
                "category": parts[0] if len(parts) > 1 else "root",
                "name": p.stem,
                "size_kb": round(p.stat().st_size / 1024.0, 1),
                "match_score": score,
            }
        )

    if tokens:
        entries.sort(key=lambda e: (-e["match_score"], e["relative_path"]))

    files = [e["relative_path"] for e in entries]
    return _as_json({"library_dir": str(base), "count": len(files), "query": query, "files": files, "entries": entries})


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
def su_extract_2d_view(
    view_type: str = "plan",
    direction: str = "north",
    orientation: str = "horizontal",
    look_direction: str | None = None,
    cut_coord_m: float | None = None,
    depth_slice_m: float | None = None,
    label: str | None = None,
    exclude_tags: list[str] | None = None,
    section_plane_name: str | None = None,
    flip: bool = False,
    export_native_dwg_path: str | None = None,
) -> str:
    """Extract clean flat 2D architectural geometry from SketchUp 2025.

    `view_type`:
      - `plan`: flat 2D floorplan (walls, openings, furniture).
      - `elevation`: interior wall elevation (`north`/`south`/`east`/`west`).
      - `section`: standard architectural section cut.
      - `section_plane` (v1.2.0): exact analytical slice + orthogonal parallel projection from a native SketchUp `SectionPlane` (with optional `export_native_dwg_path` for SketchUp Pro native 2D Graphic DWG/DXF export).
    """
    vt = view_type.strip().lower()
    params: dict[str, Any] = {}
    if exclude_tags is not None:
        params["exclude_tags"] = exclude_tags
    if vt == "plan":
        return _as_json(su.call("extract_2d_plan", params))
    if vt == "elevation":
        params["direction"] = direction
        if depth_slice_m is not None:
            params["depth_slice_m"] = depth_slice_m
        return _as_json(su.call("extract_2d_elevation", params))
    if vt == "section":
        params["orientation"] = orientation
        if look_direction:
            params["look_direction"] = look_direction
        if cut_coord_m is not None:
            params["cut_coord_m"] = cut_coord_m
        if label:
            params["label"] = label
        return _as_json(su.call("extract_2d_section", params))
    if vt in ("section_plane", "parallel_section", "corte_paralelo"):
        if section_plane_name:
            params["section_plane_name"] = section_plane_name
        params["orientation"] = orientation
        if cut_coord_m is not None:
            params["coord_m"] = cut_coord_m
        if flip:
            params["flip"] = True
        if depth_slice_m is not None:
            params["depth_limit_m"] = depth_slice_m
        if label:
            params["label"] = label
        if export_native_dwg_path:
            params["export_native_dwg_path"] = str(Path(export_native_dwg_path).expanduser().resolve())
        return _as_json(su.call("export_section_parallel_2d", params))
    raise ValueError(f"Unknown view_type '{view_type}'. Use: plan, elevation, section, section_plane.")


@mcp.tool()
def su_export_cad(
    format: str = "dxf",
    filename: str | None = None,
    scene_name: str | None = None,
    scenes: list[str] | None = None,
    paper_size: str = "A3",
    scale: int = 50,
    export_pdf: bool = True,
    export_dwg: bool = False,
) -> str:
    """Export from SketchUp 2025 Pro: `format` = `dxf`, `dwg`, `layout_vector` (native LayOut HLR), or `layout_hybrid`."""
    fmt = format.strip().lower()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if fmt in ("layout_vector", "layout_hybrid"):
        out_dir = settings.output_dir / "layout"
        out_dir.mkdir(parents=True, exist_ok=True)
        base = _slug(filename or "proyecto_hlr")
        return _as_json(
            su.call(
                "export_layout_vector",
                {
                    "output_dir": str(out_dir),
                    "base_name": f"{base}_{stamp}",
                    "scenes": scenes or ([scene_name] if scene_name else []),
                    "paper_size": paper_size,
                    "scale": scale,
                    "render_mode": "hybrid" if fmt == "layout_hybrid" else "vector",
                    "export_pdf": export_pdf,
                    "export_dwg": export_dwg,
                },
            )
        )
    if fmt == "dwg":
        fname = filename or f"{_slug(scene_name or 'model')}_{stamp}.dwg"
        if not fname.lower().endswith(".dwg"):
            fname += ".dwg"
        out_path = settings.output_dir / "dwg" / fname
        return _as_json(su.call("export_dwg", {"scene_name": scene_name, "output_path": str(out_path)}))
    if fmt == "dxf":
        fname = filename or f"{_slug(scene_name or 'plan')}_{stamp}.dxf"
        if not fname.lower().endswith(".dxf"):
            fname += ".dxf"
        out_path = settings.output_dir / "dxf" / fname
        return _as_json(su.call("export_2d_dxf", {"scene_name": scene_name, "output_path": str(out_path)}))
    raise ValueError(f"Unknown format '{format}'. Use: dxf, dwg, layout_vector, layout_hybrid.")


@mcp.tool()
def su_compute_takeoff_boq(
    export_csv_filename: str | None = None,
    include_budget: bool = False,
    currency: str = "PEN",
    include_ceiling_drywall: bool = True,
    led_cove_ml: float = 0.0,
    lighting_points: int = 6,
    contingency_pct: float = 10.0,
    include_igv: bool = False,
) -> str:
    """Compute SketchUp architectural quantity takeoff (BOQ CSV) + optional Peruvian preliminary budget CSV (`include_budget=True`, PEN S/ or USD $) using editable `precios_unitarios.json`."""
    boq = su.call("compute_takeoff_boq", {})
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = export_csv_filename or f"metrado_boq_{stamp}.csv"
    if not fname.lower().endswith(".csv"):
        fname += ".csv"
    metrados_dir = settings.output_dir / "metrados"
    csv_path = metrados_dir / fname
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

    if include_budget:
        # Normalize SketchUp BOQ keys for compute_preliminary_budget
        norm_boq = {
            "summary": {
                "floor_area_m2": summary.get("floor_area_m2", 0.0),
                "ceiling_area_m2": summary.get("ceiling_area_m2", 0.0),
                "net_wall_paint_area_m2": summary.get("walls_net_paint_area_m2", summary.get("net_wall_paint_area_m2", 0.0)),
                "net_baseboard_length_ml": summary.get("baseboard_perimeter_ml", summary.get("net_baseboard_length_ml", 0.0)),
            },
            "openings_schedule": boq.get("openings") or boq.get("openings_schedule") or [],
        }
        boq["budget"] = compute_preliminary_budget(
            boq_data=norm_boq,
            catalog_path=metrados_dir / "precios_unitarios.json",
            output_csv_path=metrados_dir / f"presupuesto_{_slug(currency)}_{stamp}.csv",
            currency=currency,
            include_ceiling_drywall=include_ceiling_drywall,
            led_cove_ml=led_cove_ml,
            lighting_points=lighting_points,
            contingency_pct=contingency_pct,
            include_igv=include_igv,
        )

    return _as_json(boq)


@mcp.tool()
def su_dimensions_3d(
    action: str = "add",
    start_m: list[float] | None = None,
    end_m: list[float] | None = None,
    offset_m: list[float] | None = None,
    tag: str = "05_ARQ_COTAS",
) -> str:
    """Manage toggleable SketchUp 3D dimensions on `05_ARQ_COTAS`. `action`: `add` (requires `start_m` & `end_m`), `show`, `hide`, or `clear`."""
    act = action.strip().lower()
    if act == "add":
        if not start_m or not end_m:
            raise ValueError("action='add' requires start_m and end_m [x, y, z] coordinates in meters.")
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
    if act in ("show", "hide", "clear"):
        return _as_json(
            su.call(
                "toggle_dimensions",
                {
                    "visible": act == "show",
                    "tag": tag,
                    "clear": act == "clear",
                },
            )
        )
    raise ValueError(f"Unknown su_dimensions_3d action '{action}'. Use: add, show, hide, clear.")


@mcp.tool()
def su_create_profile_extrusion(
    name: str,
    path_points_m: list[list[float]],
    profile_preset: str = "baseboard",
    profile_2d_m: list[list[float]] | None = None,
    closed_loop: bool = False,
    width_scale: float = 1.0,
    height_scale: float = 1.0,
    tag: str = "03_CARPINTERIA",
    color_hex: str | None = None,
) -> str:
    """Create a SketchUp 2025 Follow-Me architectural extrusion (baseboards/zócalos, crown moldings, LED coves, bullnose countertops, fluted slats, or custom 2D profile).

    Built-in `profile_preset` values: `baseboard`/`zocalo`, `crown_molding`/`cornisa`, `led_cove`/`foseado_led`, `countertop_bullnose`/`encimera`, `slat`/`liston`.
    """
    payload: dict[str, Any] = {
        "name": name,
        "path_points_m": path_points_m,
        "profile_preset": profile_preset,
        "closed_loop": closed_loop,
        "width_scale": width_scale,
        "height_scale": height_scale,
        "tag": tag,
    }
    if profile_2d_m:
        payload["profile_2d_m"] = profile_2d_m
    if color_hex:
        payload["color_hex"] = color_hex
    return _as_json(su.call("create_profile_extrusion", payload))


@mcp.tool()
def su_solid_boolean_or_niche(
    operation: str,
    target_name: str,
    tool_name: str | None = None,
    result_name: str | None = None,
    offset_m: float = 0.50,
    width_m: float = 0.80,
    height_m: float = 0.45,
    sill_m: float = 1.10,
    depth_m: float = 0.10,
    side: str = "front",
    color_hex: str | None = None,
) -> str:
    """Perform SketchUp 2025 Pro Solid Boolean (`union`, `subtract`, `intersect`) OR carve a `recessed_niche` into a wall (with automatic fallback if wall is non-manifold)."""
    payload: dict[str, Any] = {
        "operation": operation,
        "target_name": target_name,
        "offset_m": offset_m,
        "width_m": width_m,
        "height_m": height_m,
        "sill_m": sill_m,
        "depth_m": depth_m,
        "side": side,
    }
    if tool_name:
        payload["tool_name"] = tool_name
    if result_name:
        payload["result_name"] = result_name
    if color_hex:
        payload["color_hex"] = color_hex
    return _as_json(su.call("solid_boolean_or_niche", payload))


@mcp.tool()
def su_edit_group_interior(
    entity_name: str,
    action: str = "list_children",
    z_local_m: float | None = None,
    x_local_m: float | None = None,
    thickness_m: float = 0.018,
    inset_m: float = 0.018,
    target_width_m: float | None = None,
    target_depth_m: float | None = None,
    target_height_m: float | None = None,
    child_name: str | None = None,
    color_hex: str | None = None,
) -> str:
    """Non-destructively inspect or edit inside an existing SketchUp group/component (`list_children`, `add_shelf`, `add_vertical_divider`, `resize_bounds`, `recolor_child`)."""
    payload: dict[str, Any] = {
        "entity_name": entity_name,
        "action": action,
        "thickness_m": thickness_m,
        "inset_m": inset_m,
    }
    for k, v in (
        ("z_local_m", z_local_m),
        ("x_local_m", x_local_m),
        ("target_width_m", target_width_m),
        ("target_depth_m", target_depth_m),
        ("target_height_m", target_height_m),
        ("child_name", child_name),
        ("color_hex", color_hex),
    ):
        if v is not None:
            payload[k] = v
    return _as_json(su.call("edit_group_interior", payload))


@mcp.tool()
def su_manage_section_plane(
    action: str = "create",
    name: str = "Corte_AA",
    symbol: str = "A",
    orientation: str = "horizontal",
    coord_m: float = 1.50,
    flip: bool = False,
    activate: bool = True,
    show_plane_symbol: bool = False,
) -> str:
    """Create, list, activate, or delete native SketchUp 2025 `SectionPlane` objects (`horizontal`, `vertical_x`, `plan`)."""
    return _as_json(
        su.call(
            "manage_section_plane",
            {
                "action": action,
                "name": name,
                "symbol": symbol,
                "orientation": orientation,
                "coord_m": coord_m,
                "flip": flip,
                "activate": activate,
                "show_plane_symbol": show_plane_symbol,
            },
        )
    )


@mcp.tool()
def su_audit_ergonomics_collisions(
    min_walkway_m: float = 0.80,
    ignore_tags: list[str] | None = None,
    audit_feng_shui: bool = True,
) -> str:
    """Audit the active SketchUp 2025 model for 3D furniture/wall collisions, tight walkways (< `min_walkway_m`), floating items, and Feng Shui spatial alignment (`audit_feng_shui=True`)."""
    payload: dict[str, Any] = {
        "min_walkway_m": min_walkway_m,
        "audit_feng_shui": audit_feng_shui,
    }
    if ignore_tags is not None:
        payload["ignore_tags"] = ignore_tags
    return _as_json(su.call("audit_ergonomics_collisions", payload))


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
def acad_dxf_utility(
    action: str = "setup_layers",
    dxf_path: str | None = None,
    apply_to_live_autocad: bool = False,
    rectangles: list[dict[str, Any]] | None = None,
    lines: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    dimensions: list[dict[str, Any]] | None = None,
    project_name: str = "PROYECTO DE DISENO INTERIOR",
    sheet_title: str = "PLANTA DE DISTRIBUCION AMOBLADA",
    sheet_code: str = "A-01",
    paper_size: str = "A3",
    scale: int = 50,
    designer: str = "ARQUITECTURA E INTERIORISMO",
) -> str:
    """Low-level DXF utility: `action` = `setup_layers`, `add_elements` (walls/lines/labels/dims), or `add_title_block`."""
    act = action.strip().lower()
    if act == "setup_layers":
        result: dict[str, Any] = {}
        if dxf_path:
            result["dxf"] = acad.setup_layers_dxf(Path(dxf_path).expanduser().resolve())
        if apply_to_live_autocad:
            result["live_autocad"] = acad.setup_layers_live()
        if not result:
            result["dxf"] = acad.setup_layers_dxf(settings.output_dir / "dxf" / "interior_plan.dxf")
        return _as_json(result)
    if act == "add_elements":
        if not dxf_path:
            raise ValueError("action='add_elements' requires dxf_path.")
        return _as_json(
            acad.add_plan_elements_dxf(
                dxf_path=Path(dxf_path).expanduser().resolve(),
                rectangles=rectangles,
                lines=lines,
                labels=labels,
                dimensions=dimensions,
            )
        )
    if act == "add_title_block":
        if not dxf_path:
            raise ValueError("action='add_title_block' requires dxf_path.")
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
    raise ValueError(f"Unknown acad_dxf_utility action '{action}'. Use: setup_layers, add_elements, add_title_block.")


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
    """Standalone flat 2D (Z=0) architectural plan from SketchUp 2025 -> AutoCAD 2024 (.dwg) (prefer `acad_build_master_project_dwg` for full sheets)."""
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
    """Standalone interior 2D elevation (XZ/YZ projection) from SketchUp 2025 -> AutoCAD 2024 (.dwg)."""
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
    npt_level: str = "+0.00",
    include_structural_axes: bool = True,
    three_tier_dims: bool = True,
    rooms: list[dict[str, Any]] | None = None,
    stairs: list[dict[str, Any]] | None = None,
    run_overkill_join: bool = True,
    finishes_schedule: list[dict[str, str]] | None = None,
    use_sketchup_section_planes: bool = False,
    section_plane_names: list[str] | None = None,
    output_dir_override: str | None = None,
    include_title_block: bool = True,
    include_furniture_labels: bool = False,
    use_clean_2d_blocks: bool = True,
    template_dxf_path: str | None = None,
    run_visual_qa: bool = True,
    open_in_autocad: bool = True,
    export_pdf: bool = True,
) -> str:
    """Build ONE SENCICO studio-grade architectural .dwg containing Model Space + 1 to 4 Paper Space Layout sheets (v1.8.0).

    Primary Layout (`A-01_LAMINA`): Planta Amoblada (3-tier SENCICO dims: walls/openings + structural axes/columns + total, dynamic axes 1..N/A..Z, multi-room `rooms=[{name, x, y, npt, area_m2, finish}]`, detailed doors/windows incl. dashed high windows, SENCICO `stairs=[{shape, x, y, width_m, tread_m, riser_count, cut_step, direction_label}]`, solid black poché) + HLR-cleaned Cortes A-A'/B-B' + automatic analytical OVERKILL + JOIN (`LWPOLYLINE`) cleanup!
    Set `use_sketchup_section_planes=True` to extract true analytical cut contours + HLR-cleaned parallel-projected background geometry directly from SketchUp 2025 `SectionPlane` objects.
    Set `output_dir_override` to save `.dwg`, `.dxf`, `.pdf`, and QA PNGs directly inside an existing project folder.
    Optional `extra_sheets`: `"ceiling"` (`A-02`), `"carpentry"` (`A-03`), `"safety"` (`S-01`).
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
    if use_sketchup_section_planes:
        if section_plane_names:
            for sp_name in section_plane_names:
                extracted_sections.append(su.call("export_section_parallel_2d", {"section_plane_name": sp_name}))
        else:
            for sp in sec_specs:
                sp_params: dict[str, Any] = {
                    "orientation": sp.get("orientation", "horizontal"),
                    "label": sp.get("label", "A-A'"),
                }
                if sp.get("section_plane_name"):
                    sp_params["section_plane_name"] = sp["section_plane_name"]
                if sp.get("cut_coord_m") is not None:
                    sp_params["coord_m"] = sp["cut_coord_m"]
                if sp.get("flip"):
                    sp_params["flip"] = True
                extracted_sections.append(su.call("export_section_parallel_2d", sp_params))
    else:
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
    if output_dir_override and output_dir_override.strip():
        out_root = Path(output_dir_override).expanduser().resolve()
        out_root.mkdir(parents=True, exist_ok=True)
        dxf_path = out_root / f"{base_slug}_master_{stamp}.dxf"
        dwg_path = out_root / f"{base_slug}.dwg"
        pdf_dir = out_root
        qa_dir = out_root / "qa"
    else:
        dxf_path = settings.output_dir / "dxf" / f"{base_slug}_master_{stamp}.dxf"
        dwg_path = settings.output_dir / "dwg" / f"{base_slug}.dwg"
        pdf_dir = settings.output_dir / "pdf"
        qa_dir = settings.output_dir / "qa"

    pdf_path = (pdf_dir / f"{base_slug}_{_slug(sheet_code)}.pdf") if export_pdf else None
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
        npt_level=npt_level,
        include_structural_axes=include_structural_axes,
        finishes_schedule=finishes_schedule,
        three_tier_dims=three_tier_dims,
        rooms=rooms,
        stairs=stairs,
        run_overkill_join=run_overkill_join,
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
                extra_pdf_layouts.append((ex_lname, pdf_dir / f"{base_slug}_{ex_code}.pdf"))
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
def acad_live_action(
    action: str,
    file_path: str | None = None,
    command: str | None = None,
    insert_x: float = 0.0,
    insert_y: float = 0.0,
    explode: bool = True,
    paper_size: str = "A3",
    layout_name: str | None = None,
) -> str:
    """Control live AutoCAD 2024 on Windows (COM with anti-busy retry). `action`: `open`, `insert`, `save_dwg`, `export_pdf`, `send_command`, or `overkill_purge`."""
    act = action.strip().lower()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if act == "open":
        if not file_path:
            raise ValueError("action='open' requires file_path.")
        return _as_json(acad.open_dxf_in_autocad(Path(file_path).expanduser().resolve()))
    if act == "insert":
        if not file_path:
            raise ValueError("action='insert' requires file_path.")
        return _as_json(
            acad.insert_plan_into_active_dwg(
                plan_path=Path(file_path).expanduser().resolve(),
                insert_x=insert_x,
                insert_y=insert_y,
                explode=explode,
            )
        )
    if act == "save_dwg":
        fname = file_path or f"proyecto_{stamp}.dwg"
        candidate = Path(fname)
        if not candidate.is_absolute():
            candidate = settings.output_dir / "dwg" / fname
        return _as_json(acad.save_active_as_dwg(candidate))
    if act == "export_pdf":
        fname = file_path or f"lamina_{stamp}.pdf"
        candidate = Path(fname)
        if not candidate.is_absolute():
            candidate = settings.output_dir / "pdf" / fname
        return _as_json(acad.export_active_to_pdf(candidate, paper_size=paper_size, layout_name=layout_name))
    if act == "send_command":
        if not command:
            raise ValueError("action='send_command' requires command.")
        return _as_json(acad.send_command_live(command))
    if act in ("overkill_purge", "overkill", "purge"):
        return _as_json(acad.overkill_and_purge_live())
    raise ValueError(f"Unknown acad_live_action '{action}'. Use: open, insert, save_dwg, export_pdf, send_command, overkill_purge.")


@mcp.tool()
def cad_melamine_cutlist_and_budget(
    furniture_specs: list[dict[str, Any]] | None = None,
    from_active_sketchup: bool = False,
    project_name: str = "carpinteria",
    respect_grain: bool = False,
    include_preliminary_budget: bool = True,
    currency: str = "PEN",
    include_igv: bool = False,
    led_cove_ml: float = 0.0,
    lighting_points: int = 6,
) -> str:
    """Compute 18 mm melamine cutlist, 2D 2.44x1.83 m sheet optimization, tapacanto (2 mm / 0.45 mm) ml, PNG cutting diagram, and optional Peruvian budget CSV (PEN S/ or USD $).

    Pass `furniture_specs` (e.g. `[{"name": "Librero", "width_m": 2.4, "depth_m": 0.35, "height_m": 2.2, "shelves": 4, "vertical_dividers": 2, "doors": 2}]`)
    OR set `from_active_sketchup=True` to auto-extract carpentry items & room BOQ directly from SketchUp 2025!
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = _slug(project_name)
    metrados_dir = settings.output_dir / "metrados"
    metrados_dir.mkdir(parents=True, exist_ok=True)

    specs = list(furniture_specs or [])
    boq_raw: dict[str, Any] | None = None

    if from_active_sketchup or not specs:
        boq_raw = su.call("compute_takeoff_boq", {})
        if not specs:
            for item in boq_raw.get("furniture") or []:
                nm = str(item.get("name", ""))
                tag = str(item.get("tag", "")).upper()
                if "CARPINT" in tag or any(
                    k in nm.upper() for k in ("LIBRERO", "ESCRITORIO", "CLOSET", "MUEBLE", "TV", "COCINA", "REPOSTERO", "ESTANT", "CREDENZA")
                ):
                    specs.append(
                        {
                            "name": nm,
                            "width_m": float(item.get("width_m") or 1.20),
                            "depth_m": float(item.get("depth_m") or 0.45),
                            "height_m": float(item.get("height_m") or 0.80),
                        }
                    )

    if not specs:
        raise ValueError("No melamine furniture specs provided or detected in SketchUp.")

    cutlist = compute_melamine_cutlist(
        furniture_specs=specs,
        output_csv_path=metrados_dir / f"despiece_melamina_{slug}_{stamp}.csv",
        diagram_png_path=metrados_dir / f"plan_corte_{slug}_{stamp}.png",
        respect_grain=respect_grain,
    )

    out: dict[str, Any] = {"melamine_cutlist": cutlist}
    if include_preliminary_budget:
        summary = (boq_raw or {}).get("summary") or {}
        norm_boq = {
            "summary": {
                "floor_area_m2": summary.get("floor_area_m2", 0.0),
                "ceiling_area_m2": summary.get("ceiling_area_m2", 0.0),
                "net_wall_paint_area_m2": summary.get("walls_net_paint_area_m2", 0.0),
                "net_baseboard_length_ml": summary.get("baseboard_perimeter_ml", 0.0),
            },
            "openings_schedule": (boq_raw or {}).get("openings") or [],
        }
        out["budget"] = compute_preliminary_budget(
            boq_data=norm_boq,
            catalog_path=metrados_dir / "precios_unitarios.json",
            output_csv_path=metrados_dir / f"presupuesto_{slug}_{_slug(currency)}_{stamp}.csv",
            currency=currency,
            include_ceiling_drywall=bool(boq_raw),
            led_cove_ml=led_cove_ml,
            lighting_points=lighting_points if boq_raw else 0,
            melamine_summary=cutlist,
            include_igv=include_igv,
        )

    return _as_json(out)


# =============================================================================
# GOOGLE GEMINI IMAGE API (NANO BANANA) POST-RENDER TOOL
# =============================================================================


@mcp.tool()
def render_interior_gemini(
    mode: str = "perspective",
    viewport_image_path: str | None = None,
    anchor_render_path: str | None = None,
    instructions: str = "",
    style: str = "modern contemporary warm minimalism",
    lighting: str = "soft natural daylight with warm indirect LED accents",
    reference_image_paths: list[str] | None = None,
    variants: list[dict[str, str]] | None = None,
    lock_to_first_render: bool = True,
    preserve_geometry: bool = True,
    output_filename: str | None = None,
) -> str:
    """Photorealistic interior rendering via Google Gemini Image API (`mode` = `perspective`, `relight`, or `variations`).

    - `perspective`: Render a SketchUp viewport PNG with geometry lock.
    - `relight`: Relight an approved `anchor_render_path` (e.g. Day -> Night) while locking 100% of furniture/decor.
    - `variations`: Batch render lighting/style `variants` chained off Variant 1 when `lock_to_first_render=True`.
    """
    m = mode.strip().lower()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    refs = [Path(p).expanduser().resolve() for p in (reference_image_paths or [])]

    if m == "perspective":
        if not viewport_image_path:
            raise ValueError("mode='perspective' requires viewport_image_path.")
        src = Path(viewport_image_path).expanduser().resolve()
        fname = output_filename or f"render_{_slug(src.stem)}_{stamp}.png"
        out_path = settings.output_dir / "renders" / fname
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

    if m == "relight":
        if not anchor_render_path:
            raise ValueError("mode='relight' requires anchor_render_path.")
        anchor = Path(anchor_render_path).expanduser().resolve()
        vp = Path(viewport_image_path).expanduser().resolve() if viewport_image_path else None
        fname = output_filename or f"relight_{_slug(anchor.stem)}_{stamp}.png"
        out_path = settings.output_dir / "renders" / fname
        return _as_json(
            renderer.relight_from_anchor(
                anchor_render_path=anchor,
                lighting_instructions=lighting,
                output_path=out_path,
                viewport_image_path=vp,
                extra_instructions=instructions,
            )
        )

    if m == "variations":
        if not viewport_image_path or not variants:
            raise ValueError("mode='variations' requires viewport_image_path and non-empty variants list.")
        src = Path(viewport_image_path).expanduser().resolve()
        outputs = []
        anchor_p: Path | None = None
        for idx, var in enumerate(variants, start=1):
            vname = _slug(var.get("name", f"variant_{idx}"))
            out_path = settings.output_dir / "renders" / f"render_{_slug(src.stem)}_{vname}_{stamp}.png"
            extra = var.get("extra_instructions", "")
            if idx == 1 or not lock_to_first_render or anchor_p is None:
                res = renderer.render_from_viewport(
                    viewport_image_path=src,
                    instructions=f"{instructions}. {extra}".strip(),
                    output_path=out_path,
                    style=var.get("style", style),
                    lighting=var.get("lighting", lighting),
                    reference_images=refs,
                    preserve_geometry=preserve_geometry,
                )
                if idx == 1:
                    anchor_p = out_path
            else:
                res = renderer.relight_from_anchor(
                    anchor_render_path=anchor_p,
                    lighting_instructions=var.get("lighting", "warm evening interior lighting with 3000K indirect LEDs"),
                    output_path=out_path,
                    viewport_image_path=src,
                    extra_instructions=extra,
                )
            outputs.append({"variant": vname, **res})
        return _as_json({"count": len(outputs), "locked_to_anchor": lock_to_first_render, "renders": outputs})

    raise ValueError(f"Unknown render_interior_gemini mode '{mode}'. Use: perspective, relight, variations.")


# =============================================================================
# CLIENT 3D SHOWCASE PORTAL PUBLISHER (v1.1.0 — 1 unified tool)
# =============================================================================


@mcp.tool()
def cad_publish_client_portal(
    project_slug: str,
    title: str,
    client_name: str = "",
    location: str = "",
    description: str = "",
    include_3d_from_sketchup: bool = True,
    hide_ceiling_in_3d: bool = False,
    floor_height_m: float = 2.85,
    model_glb_path: str | None = None,
    render_paths: list[str] | None = None,
    render_labels: list[str] | None = None,
    render_scenes: list[str] | None = None,
    render_modes: list[str] | None = None,
    render_floors: list[str] | None = None,
    render_rooms: list[str] | None = None,
    plan_pdf_paths: list[str] | None = None,
    plan_labels: list[str] | None = None,
    plan_floors: list[str] | None = None,
    floors: list[dict[str, Any]] | None = None,
    rooms: list[dict[str, Any]] | None = None,
    boq_summary: dict[str, Any] | None = None,
    budget_data: dict[str, Any] | None = None,
    melamine_data: dict[str, Any] | None = None,
    melamine_diagram_path: str | None = None,
    access_pin: str | None = None,
    show_budget: bool = False,
    show_melamine: bool = False,
    portal_url: str | None = None,
    publish_token: str | None = None,
    dry_run_local: bool = False,
) -> str:
    """Publish a complete Multi-Floor & Multi-Room 3D interactive presentation to the VPS Client Portal (v1.4.0).

    Automatically extracts triangulated 3D meshes tagged by Floor (`Piso 1`, `Piso 2`, `Azotea`...),
    saved SketchUp cameras, active `SectionPlane`s, and 3D Room Hotspots into a glTF 2.0 `.glb`.
    Supports in-place Day/Night render switching (`render_scenes`, `render_modes`, `render_floors`,
    `render_rooms`), floor-filtered PDF plans (`plan_floors`), Auto-Tour video player, and admin-gated
    budget & melamine panels (hidden by default).
    """
    slug = _slug(project_slug or title or "proyecto")
    bundle_dir = settings.output_dir / "portal_bundles" / slug
    bundle_dir.mkdir(parents=True, exist_ok=True)

    resolved_glb: Path | None = None
    extracted_cameras: list[dict[str, Any]] = []
    extracted_section_planes: list[dict[str, Any]] = []
    extracted_floors: list[dict[str, Any]] = []
    origin_offset_su: list[float] = [0.0, 0.0, 0.0]
    glb_stats: dict[str, Any] | None = None

    if model_glb_path:
        p = Path(model_glb_path).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"model_glb_path not found: {p}")
        resolved_glb = p
    elif include_3d_from_sketchup:
        mesh_payload = su.call(
            "extract_web_mesh",
            {"hide_ceiling": hide_ceiling_in_3d, "floor_height_m": floor_height_m},
        )
        out_glb = bundle_dir / "model.glb"
        glb_stats = build_glb_from_sketchup_mesh(mesh_payload, out_glb)
        resolved_glb = out_glb
        extracted_cameras = glb_stats.get("cameras") or []
        extracted_section_planes = glb_stats.get("section_planes") or []
        extracted_floors = glb_stats.get("floors") or []
        origin_offset_su = glb_stats.get("origin_offset_su") or [0.0, 0.0, 0.0]

    # Build final floors & rooms (3D Hotspots) metadata
    final_floors = floors if floors is not None else extracted_floors
    cx_su, cy_su, min_z_su = origin_offset_su
    cam_by_name = {str(c.get("name", "")).strip().lower(): c for c in extracted_cameras}

    final_rooms: list[dict[str, Any]] = []
    if rooms:
        for idx, rm in enumerate(rooms):
            r_name = str(rm.get("name") or f"Ambiente {idx + 1}").strip()
            r_floor = str(rm.get("floor") or (final_floors[0]["name"] if final_floors else "Piso 1")).strip()
            cam_match = cam_by_name.get(str(rm.get("camera_name") or r_name).strip().lower())
            pos_3d = rm.get("position_3d")
            if not pos_3d and rm.get("position_su_m") and len(rm["position_su_m"]) == 3:
                px, py, pz = rm["position_su_m"]
                pos_3d = [round(float(px) - cx_su, 3), round(float(pz) - min_z_su, 3), round(-(float(py) - cy_su), 3)]
            elif not pos_3d and cam_match:
                pos_3d = cam_match.get("target")
            entry_rm: dict[str, Any] = {
                "name": r_name,
                "floor": r_floor,
                "description": str(rm.get("description") or "").strip(),
                "render_scene": str(rm.get("render_scene") or r_name).strip(),
            }
            if pos_3d:
                entry_rm["position_3d"] = pos_3d
            if cam_match:
                entry_rm["eye"] = cam_match.get("eye")
                entry_rm["target"] = cam_match.get("target")
                entry_rm["fov"] = cam_match.get("fov", 54.0)
                if cam_match.get("section_plane"):
                    entry_rm["section_plane"] = cam_match["section_plane"]
            elif rm.get("eye") and rm.get("target"):
                entry_rm["eye"] = rm["eye"]
                entry_rm["target"] = rm["target"]
                entry_rm["fov"] = float(rm.get("fov", 54.0))
            final_rooms.append(entry_rm)
    elif len(extracted_cameras) >= 2:
        # Auto-synthesize clickable 3D room hotspots from SketchUp saved scenes
        for cam in extracted_cameras:
            final_rooms.append(
                {
                    "name": cam["name"],
                    "floor": cam.get("floor") or (final_floors[0]["name"] if final_floors else "Piso 1"),
                    "position_3d": cam["target"],
                    "eye": cam["eye"],
                    "target": cam["target"],
                    "fov": cam.get("fov", 54.0),
                    "section_plane": cam.get("section_plane"),
                    "render_scene": cam["name"],
                }
            )

    r_paths = [Path(p).expanduser().resolve() for p in (render_paths or []) if p]
    p_paths = [Path(p).expanduser().resolve() for p in (plan_pdf_paths or []) if p]
    mel_diag = Path(melamine_diagram_path).expanduser().resolve() if melamine_diagram_path else None

    manifest: dict[str, Any] = {
        "slug": slug,
        "title": title.strip() or slug,
        "client_name": client_name.strip(),
        "location": location.strip(),
        "description": description.strip(),
        "cameras": extracted_cameras,
        "section_planes": extracted_section_planes,
        "floors": final_floors,
        "rooms": final_rooms,
        "render_labels": render_labels or [],
        "render_scenes": render_scenes or [],
        "render_modes": render_modes or [],
        "render_floors": render_floors or [],
        "render_rooms": render_rooms or [],
        "plan_labels": plan_labels or [],
        "plan_floors": plan_floors or [],
        "boq_summary": boq_summary or {},
        "budget": budget_data,
        "melamine": melamine_data,
        "access_pin": access_pin,
        "show_budget": bool(show_budget),
        "show_melamine": bool(show_melamine),
    }

    target_url = (portal_url or settings.portal_url or "").strip()
    target_token = (publish_token or settings.portal_publish_token or "").strip()

    if dry_run_local or not target_url:
        saved = save_local_portal_bundle(
            output_dir=bundle_dir,
            manifest=manifest,
            model_glb_path=resolved_glb,
            render_paths=r_paths,
            plan_pdf_paths=p_paths,
            melamine_diagram_path=mel_diag,
        )
        return _as_json(
            {
                "mode": "dry_run_local" if dry_run_local else "local_only_no_portal_url",
                "slug": slug,
                "glb_stats": glb_stats,
                **saved,
            }
        )

    res = publish_project_to_portal(
        portal_url=target_url,
        publish_token=target_token,
        manifest=manifest,
        model_glb_path=resolved_glb,
        render_paths=r_paths,
        plan_pdf_paths=p_paths,
        melamine_diagram_path=mel_diag,
    )
    if glb_stats:
        res["glb_stats"] = {
            "glb_path": glb_stats.get("glb_path"),
            "size_kb": glb_stats.get("size_kb"),
            "triangles_count": glb_stats.get("triangles_count"),
            "meshes_count": glb_stats.get("meshes_count"),
            "materials_count": glb_stats.get("materials_count"),
            "cameras_count": len(extracted_cameras),
        }
    return _as_json(res)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
