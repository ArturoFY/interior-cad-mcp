# Librería Local de Bloques `.skp`

Guarda aquí tus modelos `.skp` de mobiliario, iluminación y carpintería (descargados de 3D Warehouse o propios) organizados por categoría. Los archivos `.skp` están en `.gitignore` para no subir binarios pesados a GitHub.

```text
assets/skp_library/
├── banos/             # Inodoros, lavatorios, duchas, griferías
├── camas/             # Camas 2 plazas, Queen, King, veladores
├── cocina/            # Alacenas, hornos, campanas, grifería, lavaderos
├── decoracion/        # Plantas, alfombras, cuadros, cortinas
├── iluminacion/       # Lámparas colgantes, spots, tiras LED, lámparas de pie
├── mesas/             # Mesas de comedor, centro, escritorios
├── puertas_ventanas/  # Puertas batientes/corredizas, mamparas, ventanas
├── sillas/            # Sillas de comedor, oficina, taburetes
└── sofas/             # Sofás 2/3 cuerpos, seccionales, poltronas
```

El agente descubre automáticamente todo lo que pongas aquí mediante la herramienta `su_list_skp_library` y lo inserta a escala con `su_place_skp_component`.

Si prefieres guardar tus `.skp` en otra ruta de tu laptop (por ejemplo `D:\Libreria_SKP`), solo actualiza `SKP_LIBRARY_DIR` en `%USERPROFILE%\.gemini\config\mcp_config.json`.
