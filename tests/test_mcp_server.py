"""Smoke test verifying MCP server loads cleanly and exposes all expected tools."""

from __future__ import annotations

import asyncio

from interior_cad_mcp.server import mcp


def test_mcp_server_registers_all_core_tools():
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}

    expected = {
        "su_ping",
        "su_get_model_info",
        "su_list_entities",
        "su_create_tag",
        "su_create_room_shell",
        "su_create_wall",
        "su_cut_opening",
        "su_create_box_furniture",
        "su_list_skp_library",
        "su_place_skp_component",
        "su_apply_material",
        "su_create_scene_camera",
        "su_capture_viewport",
        "su_export_2d_dxf",
        "su_delete_entity",
        "su_undo",
        "su_run_ruby",
        "acad_status",
        "acad_setup_interior_layers",
        "acad_add_plan_elements_dxf",
        "acad_open_dxf_live",
        "acad_send_command",
        "render_perspective_gemini",
        "render_style_variations",
    }
    missing = expected - names
    assert not missing, f"Missing MCP tools: {missing}"
    assert len(names) == len(expected)
