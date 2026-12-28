"""Pure-Python glTF 2.0 Binary (`.glb`) Compiler from SketchUp Triangulated Mesh Data (v1.1.0).

Converts triangulated face meshes exported by SketchUp 2025 (`extract_web_mesh`) into a
compact, standard glTF 2.0 `.glb` file ready for instant Three.js WebGL loading on mobile
and desktop browsers — with zero C++ or heavy 3D library dependencies (stdlib + numpy only).

Coordinate conversion:
  - SketchUp is Z-up right-handed (X right, Y depth/north, Z up).
  - glTF 2.0 / Three.js is Y-up right-handed (X right, Y up, Z toward viewer).
  - Transform: (x_su, y_su, z_su) -> (x_su, z_su, -y_su), recentered horizontally at X=0, Z=0
    with floor at Y=0 for effortless OrbitControls framing.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import numpy as np


def _pad4(data: bytes, pad_byte: bytes = b"\x00") -> bytes:
    rem = len(data) % 4
    return data if rem == 0 else data + pad_byte * (4 - rem)


def _hex_to_linear_rgba(color_hex: str, alpha: float = 1.0) -> list[float]:
    clean = (color_hex or "#CCCCCC").strip().lstrip("#")
    if len(clean) != 6:
        clean = "CCCCCC"
    try:
        r = int(clean[0:2], 16) / 255.0
        g = int(clean[2:4], 16) / 255.0
        b = int(clean[4:6], 16) / 255.0
    except ValueError:
        r, g, b = 0.8, 0.8, 0.8
    # sRGB -> linear approximation for accurate PBR shading in Three.js
    return [round(r ** 2.2, 4), round(g ** 2.2, 4), round(b ** 2.2, 4), round(max(0.05, min(1.0, alpha)), 3)]


def build_glb_from_sketchup_mesh(
    mesh_data: dict[str, Any],
    output_glb_path: Path,
) -> dict[str, Any]:
    """Compile SketchUp `extract_web_mesh` JSON into a valid glTF 2.0 binary `.glb` file."""
    meshes_in = mesh_data.get("meshes") or []
    if not meshes_in:
        raise ValueError("No mesh geometry provided to build .glb.")

    # Compute overall SketchUp center to normalize model at origin (floor Y=0 in glTF)
    all_pts: list[list[float]] = []
    for m in meshes_in:
        pts = m.get("vertices") or []
        if pts:
            all_pts.extend(pts)
    if not all_pts:
        raise ValueError("Meshes contain zero vertices.")

    arr_all = np.asarray(all_pts, dtype=np.float32)
    cx_su = float((arr_all[:, 0].min() + arr_all[:, 0].max()) / 2.0)
    cy_su = float((arr_all[:, 1].min() + arr_all[:, 1].max()) / 2.0)
    min_z_su = float(arr_all[:, 2].min())

    bin_chunks: list[bytes] = []
    byte_offset = 0
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    gltf_meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []

    mat_index_map: dict[tuple[str, float, float], int] = {}
    total_triangles = 0

    def _get_or_create_material(color_hex: str, alpha: float, roughness: float) -> int:
        key = (color_hex.upper(), round(alpha, 2), round(roughness, 2))
        if key in mat_index_map:
            return mat_index_map[key]
        idx = len(materials)
        mat_def: dict[str, Any] = {
            "name": f"Mat_{idx}_{key[0].lstrip('#')}",
            "pbrMetallicRoughness": {
                "baseColorFactor": _hex_to_linear_rgba(color_hex, alpha),
                "metallicFactor": 0.05,
                "roughnessFactor": key[2],
            },
            "doubleSided": True,
        }
        if alpha < 0.98:
            mat_def["alphaMode"] = "BLEND"
        materials.append(mat_def)
        mat_index_map[key] = idx
        return idx

    def _append_buffer(raw: bytes, target: int) -> int:
        nonlocal byte_offset
        padded = _pad4(raw, b"\x00")
        bv_idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": byte_offset,
                "byteLength": len(raw),
                "target": target,
            }
        )
        bin_chunks.append(padded)
        byte_offset += len(padded)
        return bv_idx

    for m_idx, item in enumerate(meshes_in):
        verts_raw = item.get("vertices") or []
        tris_raw = item.get("indices") or []
        if not verts_raw or not tris_raw:
            continue

        v_su = np.asarray(verts_raw, dtype=np.float32)
        # Convert SketchUp (X, Y, Z) -> glTF Y-up (X - cx, Z - min_z, -(Y - cy))
        v_gltf = np.empty_like(v_su)
        v_gltf[:, 0] = v_su[:, 0] - cx_su
        v_gltf[:, 1] = v_su[:, 2] - min_z_su
        v_gltf[:, 2] = -(v_su[:, 1] - cy_su)

        idx_arr = np.asarray(tris_raw, dtype=np.uint32).reshape(-1)
        if len(idx_arr) < 3:
            continue
        # Ensure valid indices
        max_v = len(v_gltf) - 1
        if int(idx_arr.max()) > max_v:
            continue

        # Compute flat/smooth vertex normals per mesh
        norms = np.zeros_like(v_gltf)
        tri_idx = idx_arr.reshape(-1, 3)
        v0 = v_gltf[tri_idx[:, 0]]
        v1 = v_gltf[tri_idx[:, 1]]
        v2 = v_gltf[tri_idx[:, 2]]
        face_n = np.cross(v1 - v0, v2 - v0)
        for col in range(3):
            np.add.at(norms, tri_idx[:, col], face_n)
        lengths = np.linalg.norm(norms, axis=1, keepdims=True)
        norms = np.where(lengths > 1e-7, norms / np.maximum(lengths, 1e-7), np.array([0.0, 1.0, 0.0], dtype=np.float32))

        pos_bv = _append_buffer(v_gltf.astype("<f4").tobytes(), target=34962)  # ARRAY_BUFFER
        pos_acc = len(accessors)
        accessors.append(
            {
                "bufferView": pos_bv,
                "componentType": 5126,  # FLOAT
                "count": len(v_gltf),
                "type": "VEC3",
                "min": [round(float(x), 5) for x in v_gltf.min(axis=0)],
                "max": [round(float(x), 5) for x in v_gltf.max(axis=0)],
            }
        )

        norm_bv = _append_buffer(norms.astype("<f4").tobytes(), target=34962)
        norm_acc = len(accessors)
        accessors.append(
            {
                "bufferView": norm_bv,
                "componentType": 5126,
                "count": len(norms),
                "type": "VEC3",
            }
        )

        idx_bv = _append_buffer(idx_arr.astype("<u4").tobytes(), target=34963)  # ELEMENT_ARRAY_BUFFER
        idx_acc = len(accessors)
        accessors.append(
            {
                "bufferView": idx_bv,
                "componentType": 5125,  # UNSIGNED_INT
                "count": len(idx_arr),
                "type": "SCALAR",
            }
        )

        color_hex = str(item.get("color_hex") or "#CFCBC4")
        alpha = float(item.get("alpha", 1.0))
        roughness = float(item.get("roughness", 0.72 if alpha >= 0.98 else 0.15))
        mat_idx = _get_or_create_material(color_hex, alpha, roughness)

        mesh_idx = len(gltf_meshes)
        mesh_name = str(item.get("name") or f"Mesh_{m_idx}")
        floor_label = str(item.get("floor") or "").strip()
        if not floor_label:
            if "|" in mesh_name:
                floor_label = mesh_name.split("|", 1)[0].strip()
            else:
                floor_label = "Piso 1"
        tag_label = str(item.get("tag") or mesh_name)

        gltf_meshes.append(
            {
                "name": mesh_name,
                "primitives": [
                    {
                        "attributes": {"POSITION": pos_acc, "NORMAL": norm_acc},
                        "indices": idx_acc,
                        "material": mat_idx,
                    }
                ],
            }
        )
        nodes.append(
            {
                "name": mesh_name,
                "mesh": mesh_idx,
                "extras": {
                    "floor": floor_label,
                    "tag": tag_label,
                    "min_y": round(float(v_gltf[:, 1].min()), 3),
                    "max_y": round(float(v_gltf[:, 1].max()), 3),
                },
            }
        )
        total_triangles += len(tri_idx)

    if not gltf_meshes:
        raise ValueError("No valid triangulated primitives remained after filtering.")

    # Aggregate floor bounds in glTF Y-up space for instant multi-floor filtering in Three.js
    floor_bounds: dict[str, dict[str, float]] = {}
    for nd in nodes:
        ex = nd.get("extras") or {}
        fl = str(ex.get("floor") or "Piso 1")
        mn_y = float(ex.get("min_y", 0.0))
        mx_y = float(ex.get("max_y", 2.8))
        if fl not in floor_bounds:
            floor_bounds[fl] = {"min_y": mn_y, "max_y": mx_y, "meshes": 1}
        else:
            floor_bounds[fl]["min_y"] = min(floor_bounds[fl]["min_y"], mn_y)
            floor_bounds[fl]["max_y"] = max(floor_bounds[fl]["max_y"], mx_y)
            floor_bounds[fl]["meshes"] += 1

    floors_list = [
        {
            "name": fl_name,
            "min_y": round(info["min_y"], 3),
            "max_y": round(info["max_y"], 3),
            "meshes_count": int(info["meshes"]),
        }
        for fl_name, info in sorted(floor_bounds.items(), key=lambda kv: (kv[1]["min_y"], kv[0]))
    ]

    bin_blob = b"".join(bin_chunks)
    gltf_doc = {
        "asset": {"version": "2.0", "generator": "interior-cad-mcp v1.4.0"},
        "scene": 0,
        "scenes": [{"name": "InteriorScene", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": gltf_meshes,
        "materials": materials,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": len(bin_blob)}],
    }

    json_bytes = _pad4(json.dumps(gltf_doc, separators=(",", ":")).encode("utf-8"), b" ")
    bin_bytes = _pad4(bin_blob, b"\x00")

    # GLB v2 binary header (12 bytes) + JSON chunk + BIN chunk
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    header = struct.pack("<III", 0x46546C67, 2, total_len)  # 'glTF', version 2
    json_chunk = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes  # 'JSON'
    bin_chunk = struct.pack("<II", len(bin_bytes), 0x004E4942) + bin_bytes     # 'BIN\0'

    out = Path(output_glb_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(header + json_chunk + bin_chunk)

    def _plane_su_to_gltf(sp_obj: dict[str, Any] | None) -> dict[str, Any] | None:
        if not sp_obj:
            return None
        pl = sp_obj.get("plane_m") or sp_obj.get("plane")
        if not pl or len(pl) != 4:
            return None
        a, b, c, d_m = float(pl[0]), float(pl[1]), float(pl[2]), float(pl[3])
        const_g = a * cx_su + b * cy_su + c * min_z_su + d_m
        return {
            "name": str(sp_obj.get("name") or "Corte"),
            "symbol": str(sp_obj.get("symbol") or ""),
            "normal": [round(a, 5), round(c, 5), round(-b, 5)],
            "constant": round(const_g, 4),
            "active": bool(sp_obj.get("active", False)),
        }

    # Transform SketchUp saved cameras & their active section planes into the exact normalized glTF frame!
    cameras_gltf: list[dict[str, Any]] = []
    for cam in mesh_data.get("cameras") or []:
        eye = cam.get("eye_m") or cam.get("eye")
        tgt = cam.get("target_m") or cam.get("target")
        if eye and tgt and len(eye) == 3 and len(tgt) == 3:
            cam_out: dict[str, Any] = {
                "name": str(cam.get("name") or "Vista"),
                "floor": str(cam.get("floor") or (floors_list[0]["name"] if floors_list else "Piso 1")),
                "fov": float(cam.get("fov_deg") or cam.get("fov") or 55.0),
                "eye": [round(float(eye[0]) - cx_su, 3), round(float(eye[2]) - min_z_su, 3), round(-(float(eye[1]) - cy_su), 3)],
                "target": [round(float(tgt[0]) - cx_su, 3), round(float(tgt[2]) - min_z_su, 3), round(-(float(tgt[1]) - cy_su), 3)],
            }
            sp_g = _plane_su_to_gltf(cam.get("section_plane"))
            if sp_g:
                cam_out["section_plane"] = sp_g
            cameras_gltf.append(cam_out)

    section_planes_gltf = [
        sp_g for sp_g in (_plane_su_to_gltf(sp) for sp in (mesh_data.get("section_planes") or [])) if sp_g is not None
    ]

    size_kb = round(out.stat().st_size / 1024.0, 1)
    return {
        "glb_path": str(out),
        "size_kb": size_kb,
        "meshes_count": len(gltf_meshes),
        "materials_count": len(materials),
        "triangles_count": total_triangles,
        "cameras": cameras_gltf,
        "section_planes": section_planes_gltf,
        "floors": floors_list,
        "origin_offset_su": [round(cx_su, 4), round(cy_su, 4), round(min_z_su, 4)],
    }
