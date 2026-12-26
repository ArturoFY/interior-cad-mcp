# Interior CAD MCP (`ArturoFY/interior-cad-mcp`)

Servidor **MCP (Model Context Protocol)** para conectar **Antigravity** en **Windows 11** con un flujo completo de diseño de interiores:

1. **SketchUp 2025 Desktop** (puente Ruby en `127.0.0.1:9876`): modelado 3D en metros, muros, corte de puertas/ventanas, mobiliario paramétrico o bloques `.skp` locales, materiales, cámaras de perspectiva (2 puntos) y exportación de capturas PNG / planos DXF.
2. **AutoCAD 2024 Desktop** (`pywin32` COM en vivo + `ezdxf` multiplataforma): creación de capas estándar de arquitectura interior, importación/apertura de planos `.dxf`, acotado, textos y envío de comandos nativos.
3. **Google Gemini Image API (Nano Banana)**: post-renderizado fotorrealista automatizado tomando directamente las perspectivas PNG de SketchUp + moodboards/referencias de materiales + tus instrucciones de iluminación y estilo.

---

## Instalación rápida en Windows 11 (1 comando)

Requisitos previos en tu PC:
- **Windows 11** con **SketchUp 2025** y **AutoCAD 2024** instalados
- **Python 3.11+** (`python --version`)
- API Key de **Google AI Studio** (`GEMINI_API_KEY`) para los renders fotorrealistas

En PowerShell:

```powershell
git clone https://github.com/ArturoFY/interior-cad-mcp.git
cd interior-cad-mcp
.\scripts\install-windows.ps1 -GeminiApiKey "TU_GEMINI_API_KEY"
```

El instalador hace automáticamente:
1. Crea `.venv` e instala `mcp`, `google-genai`, `pillow`, `ezdxf` y `pywin32`.
2. Copia `sketchup_plugin/su_mcp_bridge.rb` y `su_mcp_bridge/` a `%APPDATA%\SketchUp\SketchUp 2025\SketchUp\Plugins\`.
3. Registra `interior-cad-mcp` en `%USERPROFILE%\.gemini\config\mcp_config.json` sin borrar tus otros servidores MCP.

### Verificación en 30 segundos
1. Abre **SketchUp 2025** → verifica `Extensions > Interior CAD MCP Bridge > Status` (debe decir `RUNNING on 127.0.0.1:9876`).
2. Reinicia **Antigravity** en tu PC.
3. Escribe en Antigravity: *"Haz `su_ping` y `acad_status` para verificar la conexión"*.

---

## Flujo completo: de un PDF de plano a proyecto terminado

1. **Entrega el PDF del plano** a Antigravity junto con el ambiente a diseñar y el estilo deseado.
2. **Lectura y validación**: el agente extrae medidas, muros, puertas y ventanas del PDF y confirma contigo cualquier cota dudosa.
3. **Modelado 3D en SketchUp 2025**:
   - `su_create_room_shell` / `su_create_wall` / `su_cut_opening`
   - `su_list_skp_library` → `su_place_skp_component` (o `su_create_box_furniture` para carpintería a medida)
   - `su_apply_material` + `su_create_scene_camera` (perspectivas a `z=1.55m`, FOV `58°` + planta ortogonal)
   - `su_capture_viewport` (el agente **ve** la imagen y corrige proporciones/choques)
4. **Renders fotorrealistas consistentes con Google Gemini**:
   - `render_perspective_gemini`, `render_relight_existing` o `render_style_variations` (con `lock_to_first_render=True` por defecto para que Día/Noche mantengan el 100% de los muebles, plantas y decoración idénticos).
5. **Un solo archivo `.dwg` maestro (`Model` + `Layout` A3/A2 con Viewports) + PDF en AutoCAD 2024**:
   - `acad_build_master_project_dwg` genera en **un único `.dwg`**:
     * **`Model` (1:1 metros, `Z=0`)**: Planta Amoblada con líneas de corte `A-A'` (horizontal) y `B-B'` (vertical) + Cortes arquitectónicos con hatch en muros/losas cortados + Elevación interior, todo acotado con `ARCH_METROS` (2 decimales).
     * **`Layout` (`A-01_LAMINA`, ISO A3/A2 en mm)**: Marco doble, cajetín arquitectónico y **Viewports reales bloqueados** a escala exacta (`1:50` / `1:75` / `1:25`) encajando Planta, Cortes y Elevación en una sola lámina lista para plotear directo a PDF.
6. **Metrado automático (`BOQ`), cotas 3D ocultables y edición de proyectos existentes**:
   - `su_compute_takeoff_boq` calcula m² de piso/techo/pintura neta, ml de zócalo e inventario de mobiliario y exporta un `.csv` listo para Excel.
   - `su_add_dimension_3d` + `su_toggle_dimensions` crean cotas 3D en un tag dedicado `05_ARQ_COTAS` que se oculta/muestra con un clic.
   - `su_save_model`, `su_inspect_model_deep`, `su_get_selection`, `su_transform_entity`, `su_clear_non_structural` y `su_save_entity_to_library`.

---

## Herramientas MCP expuestas (v1.1.0 — 43 tools consolidadas)

| Módulo | Herramientas |
| :--- | :--- |
| **SketchUp 2025 + Modeling Pro + LayOut HLR (`su_*`)** | `su_ping` (multi-instancia), `su_get_model_info`, `su_list_entities`, `su_get_selection`, `su_inspect_model_deep`, `su_manage_tag`, `su_save_model`, `su_create_room_shell`, `su_create_wall`, `su_cut_opening`, `su_create_box_furniture`, `su_create_profile_extrusion` (Follow-Me), `su_solid_boolean_or_niche`, `su_edit_group_interior`, `su_transform_entity`, `su_clear_non_structural`, `su_list_skp_library`, `su_place_skp_component`, `su_save_entity_to_library`, `su_apply_material`, `su_create_scene_camera`, `su_capture_viewport`, `su_extract_2d_view`, `su_manage_section_plane`, `su_audit_ergonomics_collisions`, `su_compute_takeoff_boq` (+ presupuesto), `su_dimensions_3d`, `su_export_cad` (`dxf`/`dwg`/`layout_vector`/`layout_hybrid`), `su_build_3d_from_external_plan`, `su_delete_entity`, `su_undo`, `su_run_ruby` |
| **AutoCAD 2024, Visual QA, Melamina & Portal Web 3D (`acad_*` / `cad_*`)** | `acad_status`, `acad_dxf_utility`, `acad_build_master_project_dwg` (`A-01`, `A-02` Cielo Raso, `A-03` Carpintería, `S-01` Seguridad INDECI), `acad_build_2d_plan_from_sketchup`, `acad_build_2d_elevation_from_sketchup`, `acad_live_action`, `cad_parse_external_plan`, `acad_visual_qa_sheet`, `cad_melamine_cutlist_and_budget`, `cad_publish_client_portal` |
| **Google Gemini Render (`render_*`)** | `render_interior_gemini` (`perspective` / `relight` / `variations`) |

## Portal Web 3D para Clientes en VPS (`portal/`)

Incluye un servidor Docker listo para VPS (FastAPI + SQLite + Three.js en estética oscura de estudio 3D) con visor 3D interactivo `.glb`, comparador Día/Noche, visor de planos PDF, acceso por PIN, comentarios/aprobación del cliente y panel `/admin` para gestionar proyectos, visibilidad de presupuestos y marca del estudio.

## Empaquetar extensión `.rbz` oficial para SketchUp

```bash
python scripts/build_rbz.py
# Genera dist/interior_cad_mcp_bridge_v1.1.0.rbz
```

## Tests locales

```bash
pip install -e ".[dev]"
pytest -v
```
