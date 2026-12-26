"""Smoke test verifying MCP server v0.7.0 loads cleanly and exposes all 50 expected tools."""

from __future__ import annotations

import asyncio

from interior_cad_mcp.server import mcp


def test_mcp_server_registers_all_v07_tools():
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}

    expected = {
        # SketchUp 2025 (33 tools)
        "su_ping",
        "su_get_model_info",
        "su_list_entities",
        "su_get_selection",
        "su_inspect_model_deep",
        "su_create_tag",
        "su_set_tag_visibility",
        "su_save_model",
        "su_create_room_shell",
        "su_create_wall",
        "su_cut_opening",
        "su_create_box_furniture",
        "su_transform_entity",
        "su_clear_non_structural",
        "su_list_skp_library",
        "su_place_skp_component",
        "su_save_entity_to_library",
        "su_apply_material",
        "su_create_scene_camera",
        "su_capture_viewport",
        "su_extract_2d_plan",
        "su_extract_2d_elevation",
        "su_extract_2d_section",
        "su_compute_takeoff_boq",
        "su_add_dimension_3d",
        "su_toggle_dimensions",
        "su_export_2d_dxf",
        "su_export_dwg",
        "su_export_layout_vector",
        "su_delete_entity",
        "su_undo",
        "su_run_ruby",
        "su_build_3d_from_external_plan",
        # AutoCAD 2024 & External CAD / Visual QA (14 tools)
        "acad_status",
        "acad_setup_interior_layers",
        "acad_build_master_project_dwg",
        "acad_build_2d_plan_from_sketchup",
        "acad_build_2d_elevation_from_sketchup",
        "acad_add_title_block",
        "acad_add_plan_elements_dxf",
        "acad_insert_plan_into_active_dwg",
        "acad_save_active_as_dwg",
        "acad_export_active_to_pdf",
        "acad_open_dxf_live",
        "acad_send_command",
        "cad_parse_external_plan",
        "acad_visual_qa_sheet",
        # Google Gemini Image API (3 tools)
        "render_perspective_gemini",
        "render_relight_existing",
        "render_style_variations",
    }
    missing = expected - names
    extra = names - expected
    assert not missing, f"Missing MCP tools: {missing}"
    assert not extra, f"Unexpected MCP tools: {extra}"
    assert len(names) == 50
