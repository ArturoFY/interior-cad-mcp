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

## Herramientas MCP expuestas (v0.7.0 — 50 tools)

| Módulo | Herramientas |
| :--- | :--- |
| **SketchUp 2025 + LayOut HLR (`su_*`)** | `su_ping`, `su_get_model_info`, `su_list_entities`, `su_get_selection`, `su_inspect_model_deep`, `su_create_tag`, `su_set_tag_visibility`, `su_save_model`, `su_create_room_shell`, `su_create_wall`, `su_cut_opening`, `su_create_box_furniture`, `su_transform_entity`, `su_clear_non_structural`, `su_list_skp_library`, `su_place_skp_component`, `su_save_entity_to_library`, `su_apply_material`, `su_create_scene_camera`, `su_capture_viewport`, `su_extract_2d_plan`, `su_extract_2d_elevation`, `su_extract_2d_section`, `su_compute_takeoff_boq`, `su_add_dimension_3d`, `su_toggle_dimensions`, `su_export_2d_dxf`, `su_export_dwg`, `su_export_layout_vector`, `su_delete_entity`, `su_undo`, `su_run_ruby`, `su_build_3d_from_external_plan` |
| **AutoCAD 2024 Multi-Lámina, Planos Externos & Visual QA (`acad_*` / `cad_*`)** | `acad_status`, `acad_setup_interior_layers`, `acad_build_master_project_dwg`, `acad_build_2d_plan_from_sketchup`, `acad_build_2d_elevation_from_sketchup`, `acad_add_title_block`, `acad_add_plan_elements_dxf`, `acad_insert_plan_into_active_dwg`, `acad_save_active_as_dwg`, `acad_export_active_to_pdf`, `acad_open_dxf_live`, `acad_send_command`, `cad_parse_external_plan`, `acad_visual_qa_sheet` |
| **Google Gemini Render (`render_*`)** | `render_perspective_gemini`, `render_relight_existing`, `render_style_variations` |

## Tests locales

```bash
pip install -e ".[dev]"
pytest -v
```
