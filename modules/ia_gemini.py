from datetime import timedelta
import json
import math
import re
import time

import pandas as pd

from modules.db_helpers import _limpiar_proveedor_nombre, obtener_mapa_proveedores_producto
from modules.utils import (
    CATEGORIAS_DISPONIBLES,
    CATEGORIAS_GASTOS,
    buscar_producto_similar,
    fmt_cant,
    fmt_soles,
    normalizar_texto,
    obtener_hora_peru,
    rango_fechas_sql,
)


def obtener_gemini_api_key():
    import streamlit as st

    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"]:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
        if "gemini" in st.secrets and "api_key" in st.secrets["gemini"]:
            return str(st.secrets["gemini"]["api_key"]).strip()
    except Exception:
        pass
    return ""


MODELOS_GEMINI_FALLBACK = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash",
)


def _es_error_auth_gemini(exc: Exception) -> bool:
    msg = str(exc or "").upper()
    return any(
        tok in msg
        for tok in ("API_KEY_INVALID", "INVALID_ARGUMENT: API KEY", "PERMISSION_DENIED", "UNAUTHENTICATED", "401", "403")
    )


def _es_error_reintentable_gemini(exc: Exception) -> bool:
    msg = str(exc or "").upper()
    return any(
        tok in msg
        for tok in (
            "503",
            "429",
            "500",
            "504",
            "UNAVAILABLE",
            "RESOURCE_EXHAUSTED",
            "OVERLOADED",
            "HIGH DEMAND",
            "TEMPORARILY",
            "DEADLINE_EXCEEDED",
            "NOT_FOUND",
            "404",
        )
    )


def _generar_contenido_gemini(client, modelo, contents, config):
    """Llama a Gemini con reintento breve y fallback automático entre modelos ante 503/429."""
    modelos_intentar = []
    for m in (modelo, *MODELOS_GEMINI_FALLBACK):
        if m and m not in modelos_intentar:
            modelos_intentar.append(m)

    ultimo_err = None
    for idx, mod in enumerate(modelos_intentar):
        intentos_mod = 2 if idx == 0 else 1
        for intento in range(intentos_mod):
            try:
                return client.models.generate_content(
                    model=mod,
                    contents=contents,
                    config=config,
                )
            except Exception as exc:
                ultimo_err = exc
                if _es_error_auth_gemini(exc) or not _es_error_reintentable_gemini(exc):
                    raise
                if intento + 1 < intentos_mod:
                    time.sleep(0.8)
                else:
                    time.sleep(0.3)

    raise RuntimeError(
        f"Los servidores de Google Gemini están saturados temporalmente tras probar {', '.join(modelos_intentar)}. "
        f"Intenta nuevamente en unos segundos. (Detalle: {ultimo_err})"
    ) from ultimo_err


def _normalizar_unidad_boleta(valor: str) -> str:
    v = normalizar_texto(valor)
    if not v:
        return "Unidad"
    mapa = {
        "unidad": "Unidad",
        "und": "Unidad",
        "unid": "Unidad",
        "unidades": "Unidad",
        "pza": "Unidad",
        "pz": "Unidad",
        "pieza": "Unidad",
        "piezas": "Unidad",
        "u": "Unidad",
        "docena": "Docena",
        "docenas": "Docena",
        "doc": "Docena",
        "metro": "Metro",
        "metros": "Metro",
        "m": "Metro",
        "mt": "Metro",
        "mts": "Metro",
        "kilo": "Kilo",
        "kilos": "Kilo",
        "kg": "Kilo",
        "kilogramo": "Kilo",
        "kilogramos": "Kilo",
        "litro": "Litro",
        "litros": "Litro",
        "l": "Litro",
        "lt": "Litro",
        "lts": "Litro",
        "caja": "Caja",
        "cajas": "Caja",
        "cja": "Caja",
        "cj": "Caja",
    }
    if v in mapa:
        return mapa[v]
    for tok in v.split():
        if tok in mapa:
            return mapa[tok]
    return "Unidad"


def _normalizar_categoria_boleta(valor: str) -> str:
    v = normalizar_texto(valor)
    if not v:
        return "Otros"
    for cat in CATEGORIAS_DISPONIBLES:
        if normalizar_texto(cat) == v:
            return cat
    for cat in CATEGORIAS_DISPONIBLES:
        cat_n = normalizar_texto(cat)
        if cat_n and (cat_n in v or v in cat_n):
            return cat
    return "Otros"


def analizar_boleta_con_gemini(
    archivo_bytes,
    mime_type,
    df_catalogo,
    api_key,
    modelo="gemini-3.5-flash-lite",
    df_proveedores=None,
):
    from google import genai
    from google.genai import types

    lineas_catalogo = []
    if not df_catalogo.empty:
        for _, row in df_catalogo.iterrows():
            lineas_catalogo.append(
                f"ID:{int(row['id'])} | COD:{row['codigo_interno']} | {row['nombre']} | Unidad:{row['unidad_medida']} | Costo:{float(row['precio_compra']):.4f}"
            )
    catalogo_texto = "\n".join(lineas_catalogo) if lineas_catalogo else "(Catálogo vacío)"

    lineas_provs = []
    provs_validos = {}
    if df_proveedores is not None and not df_proveedores.empty:
        for _, pr in df_proveedores.iterrows():
            p_nom = str(pr["nombre"]).strip()
            if p_nom:
                p_id = int(pr["id"])
                provs_validos[p_id] = p_nom
                lineas_provs.append(f"ID:{p_id} | {p_nom}")
    proveedores_texto = "\n".join(lineas_provs) if lineas_provs else "(Sin proveedores registrados)"

    unidades_validas = ("Unidad", "Docena", "Metro", "Kilo", "Litro", "Caja")
    categorias_str = ", ".join(CATEGORIAS_DISPONIBLES)
    unidades_str = ", ".join(unidades_validas)

    prompt = f"""Eres un asistente experto en inventario de ferretería en Perú.
Analiza la imagen o PDF de esta boleta/factura de compra, detecta el proveedor del encabezado y extrae TODOS los productos comprados.

Proveedores registrados en la ferretería:
{proveedores_texto}

Catálogo actual de la ferretería (para empatar cada línea con su producto_id):
{catalogo_texto}

Categorías válidas de la tienda: {categorias_str}
Unidades válidas de la tienda: {unidades_str}

Reglas estrictas:
1. Devuelve SOLO un JSON válido con esta estructura exacta:
{{
  "proveedor_detectado": "Nombre o razón social visible en el encabezado de la boleta, o vacío",
  "proveedor_telefono": "Teléfono o celular visible en el encabezado de la boleta, o vacío",
  "proveedor_direccion": "Dirección visible en el encabezado de la boleta, o vacío",
  "proveedor_id": 12,
  "items": [
    {{
      "descripcion_boleta": "texto tal como figura en la boleta",
      "nombre_sugerido": "Nombre limpio y claro del producto para ferretería",
      "categoria_sugerida": "Electricidad",
      "unidad_sugerida": "Unidad",
      "producto_id": 123,
      "cantidad": 1.0,
      "precio_compra_unitario": 10.5,
      "confianza": "alta",
      "nota": ""
    }}
  ]
}}
2. Identifica el proveedor en el encabezado de la boleta en "proveedor_detectado" y pon su "proveedor_id" si coincide claramente con uno de la lista; si no coincide claramente, pon "proveedor_id": null.
3. Si la boleta muestra cantidad y monto total de la línea (importe/subtotal) pero NO muestra precio unitario claro, calcula precio_compra_unitario = importe / cantidad.
4. Relaciona cada ítem con el producto_id más exacto del catálogo SOLO si estás seguro. Si NO existe una coincidencia clara (producto nuevo o dudoso), pon "producto_id": null y "confianza": "baja". Si hay algo parecido pero no es seguro, usa "confianza": "media".
5. Usa confianza: "alta" (coincidencia clara), "media" (coincidencia probable, revisar), "baja" (dudoso o producto nuevo).
6. Completa SIEMPRE "nombre_sugerido" (nombre limpio en español, sin códigos internos raros ni todo en mayúsculas), "categoria_sugerida" (valor exacto de Categorías válidas) y "unidad_sugerida" (valor exacto de Unidades válidas).
7. Si la unidad en la boleta (ej. caja, docena, ciento, paquete) podría diferir de la unidad del catálogo (ej. Unidad), indícalo brevemente en "nota" para que el usuario ajuste la cantidad.
8. Ignora totales generales, subtotales finales, IGV, vuelto, RUC o fechas como si fueran ítems. Extrae únicamente líneas de productos.
"""

    client = genai.Client(api_key=api_key)
    response = _generar_contenido_gemini(
        client,
        modelo,
        [
            types.Part.from_bytes(data=archivo_bytes, mime_type=mime_type),
            prompt,
        ],
        types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )

    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)

    data = json.loads(raw_text)
    raw_items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])

    proveedor_detectado = str(data.get("proveedor_detectado", "") or "").strip() if isinstance(data, dict) else ""
    proveedor_telefono = str(data.get("proveedor_telefono", "") or "").strip() if isinstance(data, dict) else ""
    proveedor_direccion = str(data.get("proveedor_direccion", "") or "").strip() if isinstance(data, dict) else ""
    proveedor_id = data.get("proveedor_id") if isinstance(data, dict) else None
    try:
        proveedor_id = int(proveedor_id) if proveedor_id is not None else None
    except (ValueError, TypeError):
        proveedor_id = None
    if proveedor_id not in provs_validos:
        proveedor_id = None

    if proveedor_id is None and proveedor_detectado and provs_validos:
        det_norm = normalizar_texto(proveedor_detectado)
        if det_norm:
            for p_id_cand, p_nom_cand in provs_validos.items():
                nom_norm = normalizar_texto(p_nom_cand)
                if nom_norm and (nom_norm in det_norm or det_norm in nom_norm):
                    proveedor_id = p_id_cand
                    break

    ids_validos = set(int(x) for x in df_catalogo["id"].tolist()) if not df_catalogo.empty else set()
    items_limpios = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        pid = item.get("producto_id")
        try:
            pid = int(pid) if pid is not None else None
        except (ValueError, TypeError):
            pid = None
        if pid not in ids_validos:
            pid = None

        try:
            cant = float(item.get("cantidad", 1.0))
            if cant <= 0:
                cant = 1.0
        except (ValueError, TypeError):
            cant = 1.0

        try:
            precio_u = float(item.get("precio_compra_unitario", 0.0))
            if precio_u < 0:
                precio_u = 0.0
        except (ValueError, TypeError):
            precio_u = 0.0

        conf = str(item.get("confianza", "media")).lower().strip()
        if conf not in ("alta", "media", "baja"):
            conf = "media"
        if pid is None:
            conf = "baja"

        desc_boleta = str(item.get("descripcion_boleta", "")).strip() or "Ítem sin descripción"
        nombre_sugerido = str(item.get("nombre_sugerido", "") or "").strip() or desc_boleta

        items_limpios.append(
            {
                "descripcion_boleta": desc_boleta,
                "nombre_sugerido": nombre_sugerido,
                "categoria_sugerida": _normalizar_categoria_boleta(item.get("categoria_sugerida", "")),
                "unidad_sugerida": _normalizar_unidad_boleta(item.get("unidad_sugerida", "")),
                "producto_id": pid,
                "cantidad": cant,
                "precio_compra_unitario": precio_u,
                "confianza": conf,
                "nota": str(item.get("nota", "") or "").strip(),
            }
        )

    return {
        "proveedor_detectado": proveedor_detectado,
        "proveedor_telefono": proveedor_telefono,
        "proveedor_direccion": proveedor_direccion,
        "proveedor_id": proveedor_id,
        "items": items_limpios,
    }


def generar_informe_compras_ia(
    df_consultas, df_faltantes, df_top_ventas, df_cat_ventas, df_stock_bajo, nota_usuario, api_key, modelo="gemini-3.5-flash-lite"
):
    from google import genai
    from google.genai import types

    bloque_consultas = []
    if not df_consultas.empty:
        for _, r in df_consultas.head(50).iterrows():
            bloque_consultas.append(
                f"- {r['producto_consultado']} | Cat: {r['categoria'] or 'N/A'} | Preguntado: {int(r['veces_preguntado'])} vez(ces) | Cant: {r['cantidad_preguntada'] or '-'} | Obs: {r['observacion'] or '-'}"
            )

    bloque_faltantes = []
    if not df_faltantes.empty:
        for _, r in df_faltantes.head(50).iterrows():
            bloque_faltantes.append(
                f"- {r['nombre_producto']} | Prio: {r['prioridad']} | Cat: {r['categoria'] or 'N/A'} | Cant: {r['cantidad_sugerida'] or '-'} | Motivo: {r['motivo'] or '-'}"
            )

    bloque_top_ventas = []
    if not df_top_ventas.empty:
        for _, r in df_top_ventas.head(40).iterrows():
            bloque_top_ventas.append(
                f"- {r['nombre']} ({r['categoria']}) | Vendido: {fmt_cant(r['unidades_vendidas'])} {r['unidad_medida']} | Ingresos: {fmt_soles(r['ingresos'])} | Margen est.: {fmt_soles(r['ganancia_est'])} | Stock actual: {fmt_cant(r['stock'])}"
            )

    bloque_cats = []
    if not df_cat_ventas.empty:
        for _, r in df_cat_ventas.iterrows():
            bloque_cats.append(
                f"- {r['categoria']}: {int(r['num_ventas'])} líneas vendidas | Ingresos: {fmt_soles(r['ingresos'])} | Ganancia est.: {fmt_soles(r['ganancia_est'])}"
            )

    bloque_stock_bajo = []
    if not df_stock_bajo.empty:
        for _, r in df_stock_bajo.head(40).iterrows():
            bloque_stock_bajo.append(
                f"- {r['nombre']} ({r['categoria']}) | Stock: {fmt_cant(r['stock'])} / Ideal: {fmt_cant(r['stock_ideal'])} | Costo: {fmt_soles(r['precio_compra'])} | Proveedor: {r['proveedor'] or 'Sin proveedor'}"
            )

    prompt = f"""Eres un asesor comercial experto en ferreterías en Perú (moneda: Soles S/).
Analiza los datos reales de esta ferretería y genera un informe claro, práctico y accionable sobre **qué le conviene comprar ahora**.

1. LO QUE PREGUNTAN LOS CLIENTES Y NO HAY EN TIENDA:
{chr(10).join(bloque_consultas) if bloque_consultas else "(Sin consultas registradas todavía)"}

2. PRODUCTOS FALTANTES ANOTADOS POR EL EQUIPO:
{chr(10).join(bloque_faltantes) if bloque_faltantes else "(Sin faltantes anotados)"}

3. CATEGORÍAS QUE MÁS SE VENDEN EN ESTA FERRETERÍA:
{chr(10).join(bloque_cats) if bloque_cats else "(Sin historial de ventas)"}

4. PRODUCTOS MÁS VENDIDOS (ROTACIÓN Y MARGEN):
{chr(10).join(bloque_top_ventas) if bloque_top_ventas else "(Sin historial de ventas)"}

5. PRODUCTOS ACTUALES CON STOCK BAJO O EN CERO:
{chr(10).join(bloque_stock_bajo) if bloque_stock_bajo else "(Sin alertas de stock bajo)"}

INDICACIÓN / PRESUPUESTO ADICIONAL DEL DUEÑO:
{nota_usuario.strip() if nota_usuario and nota_usuario.strip() else "Ninguna indicación adicional."}

Estructura obligatoria del informe (en español, conciso, usando listas y tablas en Markdown):
### 1. 🏆 Nuevos productos que más te conviene incorporar (según lo que preguntan los clientes)
- Prioriza los productos más preguntados que encajan con las categorías fuertes que ya vendes. Explica brevemente por qué convienen.

### 2. 🔥 Reposición urgente (productos que ya vendes bien y están bajos o faltan)
- Cruza los más vendidos con el stock bajo y los faltantes anotados para evitar perder ventas seguras.

### 3. 💡 Productos complementarios recomendados
- Sugiere 5 a 8 productos de alta rotación en ferretería peruana que complementen exactamente lo que más vende esta tienda (por ejemplo, si vende mucho de gasfitería/electricidad/pinturas).

### 4. 📋 Plan de compra por prioridad (Alta / Media / Opcional)
- Resume una lista concreta de acción ordenada por prioridad para invertir mejor el capital.
"""

    client = genai.Client(api_key=api_key)
    response = _generar_contenido_gemini(
        client,
        modelo,
        prompt,
        types.GenerateContentConfig(temperature=0.3),
    )
    return (response.text or "").strip()


def generar_recomendaciones_coyuntura_ia(
    df_catalogo,
    df_cat_ventas,
    escenarios_elegidos,
    zona_o_detalle,
    usar_busqueda_web,
    api_key,
    modelo="gemini-3.5-flash-lite",
):
    from google import genai
    from google.genai import types

    ahora = obtener_hora_peru()
    meses_es = [
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    ]
    fecha_hoy = ahora.strftime("%Y-%m-%d")
    mes_nombre = meses_es[ahora.month - 1]

    bloque_cats_venta = []
    if not df_cat_ventas.empty:
        for _, r in df_cat_ventas.iterrows():
            bloque_cats_venta.append(
                f"- {r['categoria']}: {int(r['num_ventas'])} ventas | Ingresos: {fmt_soles(r['ingresos'])}"
            )

    bloque_catalogo = []
    if not df_catalogo.empty:
        for _, r in df_catalogo.iterrows():
            bloque_catalogo.append(
                f"- {r['nombre']} | Cat: {r['categoria'] or 'Otros'} | Stock: {fmt_cant(r['stock'])} {r['unidad_medida'] or 'Unid.'} | Venta: {fmt_soles(r['precio_venta'])}"
            )

    escenarios_txt = (
        "\n".join(f"- {e}" for e in escenarios_elegidos)
        if escenarios_elegidos
        else f"- Analiza la coyuntura climática, estacional y de consumo actual en Perú para {mes_nombre} ({fecha_hoy})."
    )

    prompt = f"""Eres un asesor comercial experto en ferreterías de Perú (moneda: Soles S/).
Fecha actual en Perú: {fecha_hoy} (mes de {mes_nombre}).

ESCENARIOS / COYUNTURA A ANALIZAR:
{escenarios_txt}

ZONA O DETALLE ADICIONAL DEL DUEÑO:
{zona_o_detalle.strip() if zona_o_detalle and zona_o_detalle.strip() else "Perú (coyuntura general y temporada actual)."}

CATEGORÍAS QUE TRABAJA LA FERRETERÍA:
{", ".join(CATEGORIAS_DISPONIBLES)}

VOLUMEN DE VENTAS POR CATEGORÍA EN ESTA TIENDA:
{chr(10).join(bloque_cats_venta) if bloque_cats_venta else "(Sin historial suficiente aún; guíate por el catálogo actual)"}

CATÁLOGO ACTUAL DE PRODUCTOS QUE VENDE ESTA FERRETERÍA:
{chr(10).join(bloque_catalogo) if bloque_catalogo else "(Catálogo vacío)"}

REGLAS ESTRICTAS:
1. PROHIBIDO recomendar productos ajenos al giro de esta ferretería (nada de alimentos, ropa, farmacia ni electrónica ajena).
2. TODA recomendación debe cumplir una de estas dos condiciones:
   (a) Ser un producto que YA existe en el catálogo actual mostrado arriba (para reforzar su stock o reponerlo porque subirá su demanda), o
   (b) Ser un producto nuevo directamente relacionado con las categorías y líneas que esta ferretería YA vende (por ejemplo: si vende insecticidas/raticidas en Limpieza, sugerir espirales, mallas mosquiteras, fumigadores manuales o trampas; si vende plásticos/construcción/pinturas/gasfitería/iluminación, sugerir plástico grueso para lluvia, cinta tapagoteras, impermeabilizantes, válvulas check, tanques/accesorios de agua, focos recargables de emergencia, etc.).
3. Menciona siempre los nombres exactos y el stock actual de los productos del catálogo cuando existan.
4. Responde en español, práctico, directo para un ferretero peruano, usando exactamente esta estructura Markdown:

### 🌎 1. Coyuntura Analizada y Efecto en la Demanda
- Explica brevemente qué demanda específica genera esta coyuntura en los rubros que trabaja esta ferretería.

### 📦 2. Productos que YA vendes y debes reforzar stock ahora
| Producto en tu catálogo | Categoría | Stock Actual | Por qué subirá la demanda |
|---|---|---|---|

### 🆕 3. Productos nuevos relacionados a tus rubros actuales que conviene incorporar
| Producto sugerido | Relacionado con tu rubro/productos | Por qué lo busca la gente en esta coyuntura |
|---|---|---|

### ⚡ 4. Plan de compra anticipada (Prioridad Alta / Media)
- Lista corta accionable con lo primero que conviene pedir a proveedores antes de que suba el precio o se agote.
"""

    client = genai.Client(api_key=api_key)
    if usar_busqueda_web:
        try:
            response = _generar_contenido_gemini(
                client,
                modelo,
                prompt,
                types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.3,
                ),
            )
            fuentes_web = []
            try:
                candidates = getattr(response, "candidates", None) or []
                if candidates:
                    gm = getattr(candidates[0], "grounding_metadata", None)
                    chunks = getattr(gm, "grounding_chunks", None) or []
                    vistos = set()
                    for ch in chunks:
                        web = getattr(ch, "web", None)
                        if web:
                            uri = getattr(web, "uri", None) or ""
                            titulo = getattr(web, "title", None) or uri
                            if uri and uri not in vistos:
                                vistos.add(uri)
                                fuentes_web.append({"titulo": titulo, "uri": uri})
            except Exception:
                fuentes_web = []
            texto_resp = (response.text or "").strip()
            if texto_resp:
                return texto_resp, fuentes_web, True
        except Exception:
            pass

    response = _generar_contenido_gemini(
        client,
        modelo,
        prompt,
        types.GenerateContentConfig(temperature=0.3),
    )
    return (response.text or "").strip(), [], False


def interpretar_dictado_lista_final(
    audio_bytes, mime_type, texto_dictado, df_prods_prov, api_key, modelo="gemini-3.5-flash-lite", mapa_provs=None, df_proveedores_todos=None
):
    from google import genai
    from google.genai import types

    mapa_provs = mapa_provs or {}
    cat_lineas = []
    prods_by_id = {}
    catalogo_norm = []
    if df_prods_prov is not None and not df_prods_prov.empty:
        for _, r in df_prods_prov.iterrows():
            pid = int(r["id"])
            prods_by_id[pid] = r
            catalogo_norm.append({"norm": normalizar_texto(r["nombre"]), "row": r})
            lista_pp = mapa_provs.get(pid, [])
            if lista_pp:
                prov_txt = ", ".join(f"{pp['proveedor_nombre']} ({fmt_soles(pp['precio_compra'])})" for pp in lista_pp)
            else:
                prov_txt = _limpiar_proveedor_nombre(r.get("proveedor_nombre")) or "Sin proveedor"
            cat_lineas.append(
                f"ID:{pid} | COD:{r['codigo_interno']} | {r['nombre']} | Unid:{r['unidad_medida']} | Prov:{prov_txt}"
            )
    catalogo_txt = "\n".join(cat_lineas) if cat_lineas else "(Catálogo vacío)"

    provs_norm = []
    lista_nom_provs = []
    if df_proveedores_todos is not None and not df_proveedores_todos.empty:
        for _, pr in df_proveedores_todos.iterrows():
            pnom = str(pr["nombre"]).strip()
            if pnom:
                provs_norm.append({"norm": normalizar_texto(pnom), "row": pr})
                lista_nom_provs.append(pnom)
    provs_txt = ", ".join(lista_nom_provs) if lista_nom_provs else "(Sin proveedores)"

    prompt = f"""Eres el asistente de compras de una ferretería en Perú.
El usuario quiere agregar uno o varios productos (por voz o texto) a su Lista de Compras Final.

PROVEEDORES REGISTRADOS:
{provs_txt}

CATÁLOGO ACTUAL DE PRODUCTOS REGISTRADOS EN LA FERRETERÍA:
{catalogo_txt}

Devuelve SOLO un JSON válido con esta estructura exacta:
{{
  "transcripcion": "texto exacto escuchado o escrito por el usuario",
  "items": [
    {{
      "producto_id": 6,
      "nombre_producto": "Klerat veneno para rata",
      "cantidad": 10.0,
      "unidad": "Unidad",
      "proveedor_dicho": ""
    }}
  ]
}}

REGLAS ESTRICTAS:
1. Extrae TODOS los productos que mencione el usuario (puede ser 1 o varios).
2. Si el producto mencionado coincide claramente con un producto del catálogo, pon su "producto_id" exacto.
3. Si el producto NO existe en el catálogo, pon "producto_id": null y coloca en "nombre_producto" el nombre limpio y claro del producto (ej. "Malla mosquitera" o "Cinta tapagoteras").
4. Si no dice cantidad, asume 1.0. Si menciona unidad (rollo, caja, metro, unidad, docena, kilo, litro), ponla en "unidad".
5. Si el usuario menciona explícitamente a qué proveedor comprarlo (ej. "5 Klerat con Florindez" o "2 mallas con A&A"), pon el nombre en "proveedor_dicho"; si no menciona proveedor, déjalo en "".
"""

    contents = []
    if audio_bytes:
        contents.append(types.Part.from_bytes(data=audio_bytes, mime_type=mime_type or "audio/wav"))
        contents.append(prompt + "\nEscucha el audio adjunto, transcríbelo y extrae los productos en JSON.")
    else:
        contents.append(prompt + f"\nTEXTO DEL USUARIO:\n{texto_dictado}")

    client = genai.Client(api_key=api_key)
    response = _generar_contenido_gemini(
        client,
        modelo,
        contents,
        types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)

    data = json.loads(raw_text)
    transcripcion = str(data.get("transcripcion", texto_dictado or "")).strip()
    raw_items = data.get("items") or []

    items_resueltos = []
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        nom_dicho = str(it.get("nombre_producto") or "").strip()
        if not nom_dicho:
            continue
        try:
            cant = float(it.get("cantidad") or 1.0)
            if cant <= 0:
                cant = 1.0
        except (TypeError, ValueError):
            cant = 1.0
        uni_dicha = str(it.get("unidad") or "Unidad").strip() or "Unidad"
        prov_dicho = str(it.get("proveedor_dicho") or "").strip()

        pid_raw = it.get("producto_id")
        try:
            pid_raw = int(pid_raw) if pid_raw is not None else None
        except (TypeError, ValueError):
            pid_raw = None

        row_match = prods_by_id.get(pid_raw) if pid_raw in prods_by_id else None
        if row_match is None:
            row_match = buscar_producto_similar(nom_dicho, catalogo_norm)

        prov_dicho_match = None
        if prov_dicho and provs_norm:
            prov_dicho_match = buscar_producto_similar(prov_dicho, provs_norm)

        if row_match is not None:
            pid_m = int(row_match["id"])
            uni_final = str(row_match["unidad_medida"] or uni_dicha).strip() or "Unidad"
            lista_pp = mapa_provs.get(pid_m, [])
            costo_final = float(row_match["precio_compra"] or 0.0)

            if prov_dicho_match is not None:
                prov_id_m = int(prov_dicho_match["id"])
                prov_nom_m = str(prov_dicho_match["nombre"]).strip()
                prov_tel_m = str(prov_dicho_match["telefono"]).strip() if pd.notna(prov_dicho_match.get("telefono")) else ""
                prov_cont_m = str(prov_dicho_match["contacto"]).strip() if pd.notna(prov_dicho_match.get("contacto")) else ""
                pp_match = next((pp for pp in lista_pp if pp["proveedor_id"] == prov_id_m), None)
                if pp_match and pp_match["precio_compra"] > 0:
                    costo_final = pp_match["precio_compra"]
            elif lista_pp:
                mejor_pp = lista_pp[0]
                prov_id_m = mejor_pp["proveedor_id"]
                prov_nom_m = mejor_pp["proveedor_nombre"]
                prov_tel_m = mejor_pp["proveedor_telefono"]
                prov_cont_m = mejor_pp["proveedor_contacto"]
                if mejor_pp["precio_compra"] > 0:
                    costo_final = mejor_pp["precio_compra"]
            else:
                prov_nom_m = _limpiar_proveedor_nombre(row_match.get("proveedor_nombre"))
                prov_id_m = int(row_match["proveedor_id"]) if prov_nom_m and pd.notna(row_match.get("proveedor_id")) else None
                prov_tel_m = str(row_match["proveedor_telefono"]).strip() if prov_nom_m and pd.notna(row_match.get("proveedor_telefono")) else ""
                prov_cont_m = str(row_match["proveedor_contacto"]).strip() if prov_nom_m and pd.notna(row_match.get("proveedor_contacto")) else ""

            items_resueltos.append(
                {
                    "producto_id": pid_m,
                    "nombre_producto": str(row_match["nombre"]).strip(),
                    "codigo_interno": str(row_match["codigo_interno"] or "-").strip() or "-",
                    "unidad_medida": uni_final,
                    "cantidad": cant,
                    "cantidad_texto": f"{fmt_cant(cant)} {uni_final}",
                    "costo_unitario": costo_final,
                    "proveedor_id": prov_id_m,
                    "proveedor_nombre": prov_nom_m,
                    "proveedor_telefono": prov_tel_m,
                    "proveedor_contacto": prov_cont_m,
                    "es_registrado": 1,
                }
            )
        else:
            if prov_dicho_match is not None:
                prov_id_n = int(prov_dicho_match["id"])
                prov_nom_n = str(prov_dicho_match["nombre"]).strip()
                prov_tel_n = str(prov_dicho_match["telefono"]).strip() if pd.notna(prov_dicho_match.get("telefono")) else ""
                prov_cont_n = str(prov_dicho_match["contacto"]).strip() if pd.notna(prov_dicho_match.get("contacto")) else ""
            else:
                prov_id_n = None
                prov_nom_n = None
                prov_tel_n = ""
                prov_cont_n = ""
            items_resueltos.append(
                {
                    "producto_id": None,
                    "nombre_producto": nom_dicho,
                    "codigo_interno": "-",
                    "unidad_medida": uni_dicha,
                    "cantidad": cant,
                    "cantidad_texto": f"{fmt_cant(cant)} {uni_dicha}",
                    "costo_unitario": 0.0,
                    "proveedor_id": prov_id_n,
                    "proveedor_nombre": prov_nom_n,
                    "proveedor_telefono": prov_tel_n,
                    "proveedor_contacto": prov_cont_n,
                    "es_registrado": 0,
                }
            )

    return transcripcion, items_resueltos


def construir_contexto_asistente(conn):
    ahora = obtener_hora_peru()
    hoy_str = ahora.strftime("%Y-%m-%d")
    mes_actual = ahora.strftime("%Y-%m")
    hace_7_str = (ahora - timedelta(days=6)).strftime("%Y-%m-%d")

    df_prods = conn.query(
        """
        SELECT id, codigo_interno, nombre, categoria, unidad_medida,
               COALESCE(stock, 0) AS stock, COALESCE(precio_venta, 0) AS precio_venta,
               COALESCE(precio_compra, 0) AS precio_compra
        FROM productos
        WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%'
        ORDER BY nombre
        """,
        ttl=0,
    )

    df_ventas = conn.query(
        "SELECT id, fecha_hora, total, metodo_pago, COALESCE(monto_yape, 0) AS monto_yape, COALESCE(monto_efectivo, 0) AS monto_efectivo FROM ventas WHERE (anulada IS NULL OR anulada = FALSE)",
        ttl=0,
    )
    df_det = conn.query(
        """
        SELECT v.fecha_hora, dv.producto_id, p.nombre AS producto, COALESCE(p.categoria, 'Otros') AS categoria,
               p.unidad_medida, dv.cantidad, dv.subtotal,
               COALESCE(dv.precio_compra, p.precio_compra, 0) AS costo_unitario
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        LEFT JOIN productos p ON dv.producto_id = p.id
        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
        """,
        ttl=0,
    )
    df_gastos = conn.query("SELECT fecha_hora, categoria, monto, metodo_pago, registrado_por FROM gastos", ttl=0)
    try:
        df_dev = conn.query(
            """
            SELECT d.fecha_hora, d.cantidad, d.monto_reembolso, COALESCE(p.precio_compra, 0) AS costo_prod
            FROM devoluciones d
            LEFT JOIN ventas v ON d.venta_id = v.id
            LEFT JOIN productos p ON d.producto_id = p.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
            """,
            ttl=0,
        )
    except Exception:
        df_dev = pd.DataFrame()
    df_compras = conn.query("SELECT fecha_hora, costo_total FROM compras", ttl=0)

    def _preparar_fechas(df):
        if df.empty or "fecha_hora" not in df.columns:
            return df
        df = df.copy()
        dt = pd.to_datetime(df["fecha_hora"], errors="coerce")
        df["_dia"] = dt.dt.strftime("%Y-%m-%d")
        df["_mes"] = dt.dt.strftime("%Y-%m")
        return df

    df_ventas = _preparar_fechas(df_ventas)
    df_det = _preparar_fechas(df_det)
    df_gastos = _preparar_fechas(df_gastos)
    df_dev = _preparar_fechas(df_dev)
    df_compras = _preparar_fechas(df_compras)

    def _resumen_periodo(nombre_p, mask_v, mask_d, mask_g, mask_dev, mask_c):
        v_sub = df_ventas[mask_v] if not df_ventas.empty else df_ventas
        d_sub = df_det[mask_d] if not df_det.empty else df_det
        g_sub = df_gastos[mask_g] if not df_gastos.empty else df_gastos
        dev_sub = df_dev[mask_dev] if not df_dev.empty else df_dev
        c_sub = df_compras[mask_c] if not df_compras.empty else df_compras

        v_brutas = float(v_sub["total"].fillna(0).sum()) if not v_sub.empty else 0.0
        n_bol = int(len(v_sub))
        v_efec = float(v_sub["monto_efectivo"].fillna(0).sum()) if not v_sub.empty else 0.0
        v_yape = float(v_sub["monto_yape"].fillna(0).sum()) if not v_sub.empty else 0.0

        dev_tot = float(dev_sub["monto_reembolso"].fillna(0).sum()) if not dev_sub.empty else 0.0
        costo_dev = float((dev_sub["cantidad"].fillna(0) * dev_sub["costo_prod"].fillna(0)).sum()) if not dev_sub.empty else 0.0

        costo_bruto = float((d_sub["cantidad"].fillna(0) * d_sub["costo_unitario"].fillna(0)).sum()) if not d_sub.empty else 0.0
        costo_neto = max(costo_bruto - costo_dev, 0.0)

        v_netas = v_brutas - dev_tot
        gan_bruta = v_netas - costo_neto
        gastos_tot = float(g_sub["monto"].fillna(0).sum()) if not g_sub.empty else 0.0
        compras_tot = float(c_sub["costo_total"].fillna(0).sum()) if not c_sub.empty else 0.0
        util_operativa = gan_bruta - gastos_tot
        flujo_operativo = v_netas - gastos_tot

        gastos_por_cat = ""
        if not g_sub.empty:
            grp = g_sub.groupby("categoria")["monto"].sum().sort_values(ascending=False)
            gastos_por_cat = ", ".join(f"{k}: S/ {float(v):.2f}" for k, v in grp.items())

        linea = (
            f"[{nombre_p}] Boletas: {n_bol} | Ventas Brutas: S/ {v_brutas:.2f} | Devoluciones: S/ {dev_tot:.2f} | "
            f"Ventas Netas: S/ {v_netas:.2f} (Efectivo: S/ {v_efec:.2f}, Yape/Plin: S/ {v_yape:.2f}) | "
            f"Costo Mercadería Vendida: S/ {costo_neto:.2f} | Ganancia Bruta (Margen): S/ {gan_bruta:.2f} | "
            f"Gastos Registrados: S/ {gastos_tot:.2f}"
        )
        if gastos_por_cat:
            linea += f" ({gastos_por_cat})"
        linea += (
            f" | Utilidad Operativa (Ganancia Bruta - Gastos Registrados): S/ {util_operativa:.2f}"
            f" | Flujo Operativo (Ventas Netas - Gastos Registrados): S/ {flujo_operativo:.2f}"
            f" | Compras Reposición: S/ {compras_tot:.2f}"
        )
        return linea

    resumenes = []
    resumenes.append(
        _resumen_periodo(
            f"HOY {hoy_str}",
            df_ventas["_dia"] == hoy_str if not df_ventas.empty else pd.Series(dtype=bool),
            df_det["_dia"] == hoy_str if not df_det.empty else pd.Series(dtype=bool),
            df_gastos["_dia"] == hoy_str if not df_gastos.empty else pd.Series(dtype=bool),
            df_dev["_dia"] == hoy_str if not df_dev.empty else pd.Series(dtype=bool),
            df_compras["_dia"] == hoy_str if not df_compras.empty else pd.Series(dtype=bool),
        )
    )
    resumenes.append(
        _resumen_periodo(
            f"ÚLTIMOS 7 DÍAS ({hace_7_str} a {hoy_str})",
            df_ventas["_dia"] >= hace_7_str if not df_ventas.empty else pd.Series(dtype=bool),
            df_det["_dia"] >= hace_7_str if not df_det.empty else pd.Series(dtype=bool),
            df_gastos["_dia"] >= hace_7_str if not df_gastos.empty else pd.Series(dtype=bool),
            df_dev["_dia"] >= hace_7_str if not df_dev.empty else pd.Series(dtype=bool),
            df_compras["_dia"] >= hace_7_str if not df_compras.empty else pd.Series(dtype=bool),
        )
    )

    meses = set([mes_actual])
    for dtmp in (df_ventas, df_gastos, df_dev, df_compras):
        if not dtmp.empty and "_mes" in dtmp.columns:
            meses.update(m for m in dtmp["_mes"].dropna().unique().tolist() if m)
    for m in sorted(meses, reverse=True)[:12]:
        etiqueta_m = f"MES {m}" + (" (MES ACTUAL)" if m == mes_actual else "")
        resumenes.append(
            _resumen_periodo(
                etiqueta_m,
                df_ventas["_mes"] == m if not df_ventas.empty else pd.Series(dtype=bool),
                df_det["_mes"] == m if not df_det.empty else pd.Series(dtype=bool),
                df_gastos["_mes"] == m if not df_gastos.empty else pd.Series(dtype=bool),
                df_dev["_mes"] == m if not df_dev.empty else pd.Series(dtype=bool),
                df_compras["_mes"] == m if not df_compras.empty else pd.Series(dtype=bool),
            )
        )

    top_lineas = []
    if not df_det.empty:
        df_top = (
            df_det.groupby(["producto", "unidad_medida"], dropna=False)
            .agg(unidades=("cantidad", "sum"), ingresos=("subtotal", "sum"))
            .reset_index()
            .sort_values(by="ingresos", ascending=False)
            .head(25)
        )
        for _, r in df_top.iterrows():
            top_lineas.append(f"- {r['producto']}: {fmt_cant(r['unidades'])} {r['unidad_medida'] or 'Unid.'} | Ingresos: S/ {float(r['ingresos']):.2f}")

    val_costo_inv = float((df_prods["stock"] * df_prods["precio_compra"]).sum()) if not df_prods.empty else 0.0
    val_venta_inv = float((df_prods["stock"] * df_prods["precio_venta"]).sum()) if not df_prods.empty else 0.0

    cat_lineas = []
    if not df_prods.empty:
        for _, r in df_prods.iterrows():
            cat_lineas.append(
                f"ID:{int(r['id'])} | COD:{r['codigo_interno']} | {r['nombre']} | Unid:{r['unidad_medida']} | Stock:{fmt_cant(r['stock'])} | Venta:S/{float(r['precio_venta']):.2f} | Costo:S/{float(r['precio_compra']):.2f}"
            )

    contexto = f"""FECHA ACTUAL (PERÚ): {hoy_str} | MES ACTUAL: {mes_actual}
INVENTARIO ACTUAL: {len(df_prods)} productos activos | Valor al costo: S/ {val_costo_inv:.2f} | Valor a precio venta: S/ {val_venta_inv:.2f}
CATEGORÍAS DE PRODUCTOS: {", ".join(CATEGORIAS_DISPONIBLES)}
CATEGORÍAS DE GASTOS: {", ".join(CATEGORIAS_GASTOS)}

RESÚMENES FINANCIEROS EXACTOS (CALCULADOS DIRECTO DE LA BASE DE DATOS):
{chr(10).join(resumenes)}

TOP PRODUCTOS MÁS VENDIDOS (HISTÓRICO):
{chr(10).join(top_lineas) if top_lineas else "(Sin ventas registradas)"}

CATÁLOGO DE PRODUCTOS ACTIVOS:
{chr(10).join(cat_lineas) if cat_lineas else "(Catálogo vacío)"}
"""
    return contexto, df_prods


def procesar_instruccion_asistente(
    audio_bytes, mime_type, texto_usuario, contexto_texto, api_key, modelo="gemini-3.5-flash-lite"
):
    from google import genai
    from google.genai import types

    prompt = f"""Eres el asistente inteligente por voz y texto de una ferretería en Perú (moneda: Soles S/).
Tu tarea es escuchar el audio (o leer la instrucción de texto) del dueño/vendedor, transcribirla fielmente y devolver UNA acción estructurada en JSON válido.

CONTEXTO REAL DE LA FERRETERÍA:
{contexto_texto}

Devuelve SOLO un JSON válido con esta estructura exacta:
{{
  "transcripcion": "transcripción exacta de lo que dijo o escribió el usuario",
  "tipo_accion": "calculo_o_consulta" | "venta" | "consulta_no_hay" | "faltante" | "gasto" | "compra" | "no_entendido",
  "resumen_corto": "resumen breve de 1 línea de la acción o respuesta",
  "respuesta_markdown": "explicación clara en español con Markdown (OBLIGATORIA para calculo_o_consulta; breve para acciones)",
  "metricas_clave": [
    {{"label": "Etiqueta corta", "valor": "S/ 0.00"}}
  ],
  "datos": {{}}
}}

REGLAS SEGÚN tipo_accion:
1. "calculo_o_consulta": Para preguntas de ganancias, ventas, gastos, alquiler, stock, precios, productos más vendidos o proyecciones.
   - Usa EXCLUSIVAMENTE los números exactos del contexto financiero (NO inventes cifras).
   - NO asumas ni restes ningún alquiler ni costo fijo por defecto. Solo resta alquiler u otros gastos fijos cuando el usuario los mencione explícitamente en su instrucción (ej. "sabiendo que el alquiler es 1150 soles", "luz 150").
   - Si el usuario SÍ menciona costos fijos explícitos, haz el cálculo exacto mostrando claramente:
     * **Utilidad Económica Neta** = Ganancia Bruta (Ventas Netas - Costo de mercadería vendida) - Gastos registrados - Costos fijos mencionados.
     * **Flujo de Caja Neto** = Ventas Netas - Gastos registrados - Costos fijos mencionados.
   - Si el usuario NO menciona costos fijos, calcula únicamente con las ventas, costos de mercadería vendida y gastos registrados en la base de datos.
   - Si el usuario pregunta "este mes" y el MES ACTUAL tiene S/ 0.00 en ventas, indícalo con honestidad y ADEMÁS muestra brevemente el cálculo del último mes con ventas registradas como referencia útil.
   - Llena "metricas_clave" con 3 o 4 métricas principales (ej. Ventas Netas, Ganancia Bruta, Gastos Registrados / Totales, Ganancia Neta Final).

2. "venta": Cuando dice que vendió productos (ej. "vendí 2 Klerat y 1 Vistony en 20 soles por Yape").
   - "datos": {{
       "items": [{{"producto_id": 6, "nombre_dicho": "Klerat", "cantidad": 2.0}}],
       "total_final": 20.0,
       "metodo_pago": "Efectivo" | "Yape / Plin" | "Mixto (Yape/Plin + Efectivo)",
       "monto_yape": 20.0,
       "monto_efectivo": 0.0
     }}
   - Si no menciona un total especial, deja total_final en null (se calculará con los precios del catálogo). Si un producto no coincide claramente, pon producto_id en null.

3. "consulta_no_hay": Cuando un cliente preguntó por algo que NO hay en tienda (ej. "preguntaron por broca concreto 3/8 y no había").
   - "datos": {{
       "producto_consultado": "Broca concreto 3/8",
       "categoria": "Herramientas",
       "cantidad_preguntada": "",
       "precio_referencia": "",
       "observacion": "",
       "registrado_por": ""
     }}

4. "faltante": Cuando pide anotar en Productos Faltantes (ej. "anota faltante de cinta aislante prioridad 5, soy Luis").
   - "datos": {{
       "nombre_producto": "Cinta aislante",
       "cantidad_sugerida": "",
       "categoria": "Electricidad",
       "motivo": "",
       "prioridad": 3,
       "apuntado_por": ""
     }}

5. "gasto": Cuando registra un gasto (ej. "gasté 15 soles en comida en efectivo, soy Luis").
   - "datos": {{
       "categoria": "Comida y bebida",
       "monto": 15.0,
       "metodo_pago": "Efectivo" | "Yape / Plin",
       "anotacion": "",
       "registrado_por": ""
     }}
   - Usa una categoría exacta de CATEGORÍAS DE GASTOS.

6. "compra": Cuando registra compra/reposición de stock (ej. "compré 10 Klerat a 2.50 cada uno").
   - "datos": {{
       "producto_id": 6,
       "nombre_dicho": "Klerat",
       "cantidad": 10.0,
       "precio_compra_nuevo": 2.5,
       "precio_venta_nuevo": null
     }}
"""

    contents = []
    if audio_bytes:
        contents.append(types.Part.from_bytes(data=audio_bytes, mime_type=mime_type or "audio/wav"))
        contents.append(prompt + "\nEscucha el audio adjunto, transcríbelo y responde en JSON.")
    else:
        contents.append(prompt + f"\nINSTRUCCIÓN ESCRITA POR EL USUARIO:\n{texto_usuario}")

    client = genai.Client(api_key=api_key)
    response = _generar_contenido_gemini(
        client,
        modelo,
        contents,
        types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)
    return json.loads(raw_text)


def _redondear_cantidad_pedido(cant_raw: float, unidad: str) -> float:
    if cant_raw <= 0:
        return 0.0
    uni_l = str(unidad or "").strip().lower()
    if uni_l in ("metro", "kilo", "litro"):
        return max(math.ceil(cant_raw * 2.0) / 2.0, 0.5)
    return float(max(math.ceil(cant_raw), 1))


def calcular_metricas_rotacion_productos(conn, ventana_dias: int = 60, dias_cobertura_obj: int = 15) -> dict:
    """Calcula velocidad de rotación, cobertura restante en días, margen y mejor proveedor por producto."""
    hoy_pe = obtener_hora_peru().date()

    df_prods = conn.query(
        """
        SELECT p.id, p.codigo_interno, p.nombre, COALESCE(p.categoria, 'Otros') AS categoria,
               COALESCE(p.unidad_medida, 'Unidad') AS unidad_medida,
               COALESCE(p.stock, 0) AS stock,
               COALESCE(p.stock_ideal, 0) AS stock_ideal,
               COALESCE(p.precio_compra, 0) AS precio_compra,
               COALESCE(p.precio_venta, 0) AS precio_venta,
               p.proveedor_id,
               pr.nombre AS proveedor_nombre,
               pr.telefono AS proveedor_telefono,
               pr.contacto AS proveedor_contacto
        FROM productos p
        LEFT JOIN proveedores pr ON p.proveedor_id = pr.id
        WHERE UPPER(p.nombre) NOT LIKE '%[INACTIVO]%'
          AND LOWER(TRIM(p.nombre)) <> 'varios'
        ORDER BY p.nombre ASC
        """,
        ttl=0,
    )
    mapa_provs = obtener_mapa_proveedores_producto(conn)

    df_ult = conn.query(
        """
        SELECT MIN(fecha_hora) AS min_f, MAX(fecha_hora) AS max_f
        FROM ventas
        WHERE (anulada IS NULL OR anulada = FALSE)
        """,
        ttl=0,
    )
    fecha_ref = hoy_pe
    fecha_min_hist = hoy_pe
    es_ref_historica = False
    if not df_ult.empty and pd.notna(df_ult.iloc[0]["max_f"]):
        dt_max = pd.to_datetime(df_ult.iloc[0]["max_f"], errors="coerce")
        dt_min = pd.to_datetime(df_ult.iloc[0]["min_f"], errors="coerce")
        if pd.notna(dt_max):
            ult_venta_d = dt_max.date()
            if (hoy_pe - ult_venta_d).days > 7:
                fecha_ref = ult_venta_d
                es_ref_historica = True
        if pd.notna(dt_min):
            fecha_min_hist = dt_min.date()

    if ventana_dias > 0:
        fecha_ini = fecha_ref - timedelta(days=ventana_dias - 1)
        ini_str, fin_sig_str = rango_fechas_sql(fecha_ini, fecha_ref)
        params_v = dict(ini=ini_str, fin_sig=fin_sig_str)
        filtro_v_sql = " AND CAST(v.fecha_hora AS TEXT) >= :ini AND CAST(v.fecha_hora AS TEXT) < :fin_sig"
        filtro_d_sql = " AND CAST(d.fecha_hora AS TEXT) >= :ini AND CAST(d.fecha_hora AS TEXT) < :fin_sig"
    else:
        fecha_ini = fecha_min_hist
        params_v = {}
        filtro_v_sql = ""
        filtro_d_sql = ""

    df_ventas_agg = conn.query(
        f"""
        SELECT dv.producto_id,
               SUM(dv.cantidad) AS vendido,
               SUM(dv.subtotal) AS ingresos,
               COUNT(DISTINCT SUBSTR(CAST(v.fecha_hora AS TEXT), 1, 10)) AS dias_con_venta,
               MIN(SUBSTR(CAST(v.fecha_hora AS TEXT), 1, 10)) AS primera_v,
               MAX(SUBSTR(CAST(v.fecha_hora AS TEXT), 1, 10)) AS ultima_v
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
          {filtro_v_sql}
        GROUP BY dv.producto_id
        """,
        params=params_v,
        ttl=0,
    )

    try:
        df_dev_agg = conn.query(
            f"""
            SELECT d.producto_id, COALESCE(SUM(d.cantidad), 0) AS devuelto
            FROM devoluciones d
            LEFT JOIN ventas v ON d.venta_id = v.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
              {filtro_d_sql}
            GROUP BY d.producto_id
            """,
            params=params_v,
            ttl=0,
        )
    except Exception:
        df_dev_agg = pd.DataFrame()

    # Días base efectivos dentro de la ventana donde hubo ventas registradas
    dias_base = max(ventana_dias if ventana_dias > 0 else (fecha_ref - fecha_ini).days + 1, 7)
    if not df_ventas_agg.empty:
        p_dates = pd.to_datetime(df_ventas_agg["primera_v"], errors="coerce").dropna()
        if not p_dates.empty:
            primera_d = p_dates.min().date()
            span = (fecha_ref - primera_d).days + 1
            if span >= 7:
                dias_base = min(span, ventana_dias) if ventana_dias > 0 else span

    mapa_ventas = {}
    if not df_ventas_agg.empty:
        for _, rv in df_ventas_agg.iterrows():
            mapa_ventas[int(rv["producto_id"])] = {
                "vendido": float(rv["vendido"] or 0.0),
                "ingresos": float(rv["ingresos"] or 0.0),
                "dias_con_venta": int(rv["dias_con_venta"] or 0),
                "ultima_v": str(rv["ultima_v"] or "")[:10],
            }

    mapa_dev = {}
    if not df_dev_agg.empty:
        for _, rd in df_dev_agg.iterrows():
            mapa_dev[int(rd["producto_id"])] = float(rd["devuelto"] or 0.0)

    filas = []
    for _, row in df_prods.iterrows():
        pid = int(row["id"])
        stock_val = float(row["stock"] or 0.0)
        ideal_val = float(row["stock_ideal"] or 0.0)
        p_venta = float(row["precio_venta"] or 0.0)
        costo_u = float(row["precio_compra"] or 0.0)

        lista_pp = mapa_provs.get(pid, [])
        alt_txt = ""
        if lista_pp:
            mejor = lista_pp[0]
            prov_id_val = mejor["proveedor_id"]
            prov_nom = mejor["proveedor_nombre"]
            tel_val = mejor["proveedor_telefono"]
            cont_val = mejor["proveedor_contacto"]
            if mejor["precio_compra"] > 0:
                costo_u = mejor["precio_compra"]
            if len(lista_pp) > 1:
                alt_txt = ", ".join(f"{pp['proveedor_nombre']} ({fmt_soles(pp['precio_compra'])})" for pp in lista_pp[1:])
        else:
            prov_limpio = _limpiar_proveedor_nombre(row["proveedor_nombre"])
            prov_nom = prov_limpio if prov_limpio else "⚠️ Sin proveedor asignado"
            prov_id_val = int(row["proveedor_id"]) if prov_limpio and pd.notna(row["proveedor_id"]) else None
            tel_val = str(row["proveedor_telefono"]).strip() if prov_limpio and pd.notna(row["proveedor_telefono"]) else ""
            cont_val = str(row["proveedor_contacto"]).strip() if prov_limpio and pd.notna(row["proveedor_contacto"]) else ""

        v_info = mapa_ventas.get(pid, {})
        vend_bruto = float(v_info.get("vendido", 0.0))
        dev_cant = float(mapa_dev.get(pid, 0.0))
        u_vendidas = max(vend_bruto - dev_cant, 0.0)
        dias_cv = int(v_info.get("dias_con_venta", 0))
        ult_v_str = str(v_info.get("ultima_v", "") or "")
        dias_sin_vender = None
        if ult_v_str:
            dt_u = pd.to_datetime(ult_v_str, errors="coerce")
            if pd.notna(dt_u):
                dias_sin_vender = max((fecha_ref - dt_u.date()).days, 0)

        venta_diaria = u_vendidas / float(dias_base) if u_vendidas > 0 else 0.0
        venta_semanal = venta_diaria * 7.0
        if venta_diaria > 0:
            dias_cobertura = 0.0 if stock_val <= 0 else round(stock_val / venta_diaria, 1)
        else:
            dias_cobertura = None

        margen_u = max(p_venta - costo_u, 0.0) if p_venta > 0 else 0.0
        margen_pct = round((margen_u / p_venta) * 100.0, 1) if p_venta > 0 else 0.0

        cant_necesaria_rot = max((venta_diaria * float(dias_cobertura_obj)) - stock_val, 0.0) if venta_diaria > 0 else 0.0
        cant_rot_red = _redondear_cantidad_pedido(cant_necesaria_rot, row["unidad_medida"])

        filas.append(
            {
                "producto_id": pid,
                "codigo": str(row["codigo_interno"] or "-").strip() or "-",
                "producto": str(row["nombre"]).strip(),
                "categoria": str(row["categoria"] or "Otros").strip(),
                "unidad": str(row["unidad_medida"] or "Unidad").strip(),
                "stock_actual": stock_val,
                "stock_ideal": ideal_val,
                "precio_venta": p_venta,
                "costo_unitario": costo_u,
                "margen_unitario": margen_u,
                "margen_pct": margen_pct,
                "proveedor_id": prov_id_val,
                "proveedor": prov_nom,
                "telefono": tel_val,
                "contacto": cont_val,
                "alternativas_txt": alt_txt,
                "unidades_vendidas": u_vendidas,
                "dias_con_venta": dias_cv,
                "ultima_venta": ult_v_str,
                "dias_sin_vender": dias_sin_vender,
                "venta_diaria": venta_diaria,
                "venta_semanal": venta_semanal,
                "dias_cobertura": dias_cobertura,
                "cant_rotacion": cant_rot_red,
            }
        )

    return {
        "df_metricas": pd.DataFrame(filas),
        "fecha_ini": fecha_ini,
        "fecha_ref": fecha_ref,
        "dias_base": dias_base,
        "es_ref_historica": es_ref_historica,
        "mapa_provs": mapa_provs,
    }


def optimizar_sugerencias_proveedor_ia(
    df_metricas: pd.DataFrame,
    df_faltantes: pd.DataFrame,
    df_consultas: pd.DataFrame,
    df_proveedores: pd.DataFrame,
    dias_cobertura_obj: int,
    presupuesto_max: float,
    criterio: str,
    prov_filtro: str,
    api_key: str,
    modelo: str = "gemini-3.5-flash-lite",
) -> dict:
    """Usa Gemini con métricas reales de rotación/cobertura para optimizar compras por proveedor."""
    from google import genai
    from google.genai import types

    df_base = df_metricas.copy()
    if prov_filtro and prov_filtro != "Todos los Proveedores":
        df_base = df_base[df_base["proveedor"] == prov_filtro].copy()

    catalogo_norm = (
        [{"norm": normalizar_texto(r["producto"]), "row": r} for _, r in df_metricas.iterrows()]
        if not df_metricas.empty
        else []
    )
    falt_por_pid = {}
    faltantes_sin_match = []
    if df_faltantes is not None and not df_faltantes.empty:
        for _, frow in df_faltantes.iterrows():
            match = buscar_producto_similar(frow["nombre_producto"], catalogo_norm)
            prio = int(frow["prioridad"]) if pd.notna(frow["prioridad"]) else 3
            cant_s = str(frow["cantidad_sugerida"] or "").strip()
            if match is not None:
                pid_m = int(match["producto_id"])
                if pid_m not in falt_por_pid:
                    falt_por_pid[pid_m] = {"prio": prio, "cant": cant_s, "motivo": str(frow["motivo"] or "").strip()}
                else:
                    falt_por_pid[pid_m]["prio"] = max(falt_por_pid[pid_m]["prio"], prio)
            else:
                if not prov_filtro or prov_filtro == "Todos los Proveedores":
                    faltantes_sin_match.append(
                        {
                            "nombre": str(frow["nombre_producto"]).strip(),
                            "categoria": str(frow["categoria"] or "Otros").strip(),
                            "cantidad_sugerida": cant_s or "1",
                            "prioridad": prio,
                            "motivo": str(frow["motivo"] or "").strip(),
                        }
                    )

    # Seleccionar candidatos relevantes (rotación activa, alertas de stock ideal, o faltantes)
    if not df_base.empty:
        en_faltantes = df_base["producto_id"].isin(list(falt_por_pid.keys()))
        rotacion_activa = (df_base["unidades_vendidas"] > 0) & (
            (df_base["stock_actual"] <= 0)
            | (df_base["dias_cobertura"].fillna(9999) <= float(dias_cobertura_obj) * 2.5)
            | ((df_base["stock_ideal"] > 0) & (df_base["stock_actual"] <= df_base["stock_ideal"]))
        )
        bajo_ideal = (df_base["stock_ideal"] > 0) & (df_base["stock_actual"] <= df_base["stock_ideal"])
        cero_con_filtro = (df_base["stock_actual"] <= 0) if (prov_filtro and prov_filtro != "Todos los Proveedores") else pd.Series(False, index=df_base.index)

        df_cand = df_base[en_faltantes | rotacion_activa | bajo_ideal | cero_con_filtro].copy()
        df_cand["_orden_urg"] = df_cand.apply(
            lambda r: (
                1 if r["producto_id"] in falt_por_pid else 0,
                1 if (r["unidades_vendidas"] > 0 and r["stock_actual"] <= 0) else 0,
                round(float(r["unidades_vendidas"]), 2),
                round(float(r["margen_pct"]), 1),
            ),
            axis=1,
        )
        df_cand = df_cand.sort_values(by="_orden_urg", ascending=False).head(85).reset_index(drop=True)
    else:
        df_cand = pd.DataFrame()

    # Mapa de proveedores y categorías que atiende cada uno
    cats_por_prov = {}
    if not df_metricas.empty:
        for prov_n, grp in df_metricas[df_metricas["proveedor"] != "⚠️ Sin proveedor asignado"].groupby("proveedor"):
            top_cats = grp["categoria"].value_counts().head(4).index.tolist()
            cats_por_prov[prov_n] = ", ".join(top_cats)

    provs_resumen = []
    if df_proveedores is not None and not df_proveedores.empty:
        for _, pr in df_proveedores.iterrows():
            pnom = str(pr["nombre"]).strip()
            if not pnom:
                continue
            cats_p = cats_por_prov.get(pnom, "General")
            provs_resumen.append(f"- {pnom} (Rubros habituales: {cats_p})")

    lineas_cand = []
    cand_by_pid = {}
    for _, r in df_cand.iterrows():
        pid = int(r["producto_id"])
        cand_by_pid[pid] = r
        cob_txt = f"{r['dias_cobertura']:.1f} días" if pd.notna(r["dias_cobertura"]) else "Sin ventas recientes"
        falt_txt = ""
        if pid in falt_por_pid:
            fi = falt_por_pid[pid]
            falt_txt = f" | EN_FALTANTES(Prio:{fi['prio']}, Cant:'{fi['cant']}')"
        lineas_cand.append(
            f"ID:{pid} | {r['producto']} | Cat:{r['categoria']} | Unid:{r['unidad']} | Prov:{r['proveedor']} | "
            f"Stock:{fmt_cant(r['stock_actual'])} | Ideal:{fmt_cant(r['stock_ideal'])} | "
            f"Vendidas:{fmt_cant(r['unidades_vendidas'])} ({r['venta_semanal']:.1f}/sem) | Cobertura:{cob_txt} | "
            f"CantSugRotacion({dias_cobertura_obj}d):{fmt_cant(r['cant_rotacion'])} | "
            f"Costo:{fmt_soles(r['costo_unitario'])} | Margen:{r['margen_pct']:.1f}%{falt_txt}"
        )

    lineas_falt_nuevos = []
    for fn in faltantes_sin_match[:25]:
        lineas_falt_nuevos.append(
            f"- {fn['nombre']} | Cat:{fn['categoria']} | Prio:{fn['prioridad']} | CantSug:'{fn['cantidad_sugerida']}' | Motivo:{fn['motivo'] or '-'}"
        )

    lineas_consultas = []
    if (not prov_filtro or prov_filtro == "Todos los Proveedores") and df_consultas is not None and not df_consultas.empty:
        for _, qc in df_consultas.head(20).iterrows():
            lineas_consultas.append(
                f"- {qc['producto_consultado']} | Cat:{qc['categoria'] or 'Otros'} | Preguntado:{int(qc['veces_preguntado'] or 1)}x | Cant:'{qc['cantidad_preguntada'] or '-'}'"
            )

    presup_txt = f"S/ {presupuesto_max:,.2f} (ESTRICTA: la suma de compra no debe superar este monto)" if presupuesto_max > 0 else "Sin límite fijo (optimiza según rotación real y cobertura)"

    prompt = f"""Eres el asesor experto de compras de una ferretería en Perú (moneda: Soles S/).
Analiza los productos candidatos con sus métricas REALES de rotación, días de cobertura, stock, margen y demanda de clientes, y arma el plan de compra óptimo agrupado por proveedor.

PARÁMETROS DE ESTA COMPRA:
- Días de stock a cubrir: {dias_cobertura_obj} días
- Presupuesto disponible: {presup_txt}
- Criterio elegido por el dueño: {criterio}
- Filtro de proveedor: {prov_filtro or "Todos los Proveedores"}

PROVEEDORES REGISTRADOS:
{chr(10).join(provs_resumen) if provs_resumen else "(Sin proveedores registrados)"}

CANDIDATOS DEL CATÁLOGO CON MÉTRICAS REALES:
{chr(10).join(lineas_cand) if lineas_cand else "(Sin candidatos de catálogo)"}

FALTANTES ANOTADOS POR EL EQUIPO (AÚN NO EN CATÁLOGO):
{chr(10).join(lineas_falt_nuevos) if lineas_falt_nuevos else "(Ninguno)"}

LO QUE PREGUNTAN LOS CLIENTES Y NO HAY EN TIENDA:
{chr(10).join(lineas_consultas) if lineas_consultas else "(Ninguno)"}

Devuelve SOLO un JSON válido con esta estructura exacta:
{{
  "resumen_ejecutivo": "Resumen directo en 2-3 oraciones: qué urgen reponer por rotación, inversión estimada y qué compras lentas conviene pausar para cuidar el capital.",
  "items": [
    {{
      "tipo": "catalogo",
      "producto_id": 63,
      "nombre_producto": "Pintura spray aerosol negro mate",
      "proveedor_sugerido": "Nombre exacto o Sin proveedor",
      "accion": "comprar",
      "urgencia": "critica",
      "cantidad_recomendada": 6.0,
      "motivo": "Stock 0; vendió 6 unid. y tiene margen 50%."
    }}
  ]
}}

REGLAS ESTRICTAS:
1. Para productos del catálogo usa SIEMPRE su "producto_id" exacto y su "Prov" ya asignado.
2. Valores permitidos para "accion": "comprar" o "pausar".
   Valores permitidos para "urgencia": "critica" (stock 0 o cobertura <= 4 días con rotación), "alta" (cobertura <= {dias_cobertura_obj} días o en faltantes urgentes), "media" (reposición preventiva o demanda nueva), "baja_rotacion" (para items pausados).
3. DETECCIÓN DE BAJA ROTACIÓN / SOBRESTOCK: Si un producto está debajo de su "Ideal" pero tiene 0 ventas recientes y stock > 0, o si su cobertura actual ya supera {dias_cobertura_obj * 2} días, márcalo como "accion": "pausar", "urgencia": "baja_rotacion", "cantidad_recomendada": 0, explicando por qué no conviene inmovilizar capital ahora.
4. CANTIDAD INTELIGENTE: No repitas a ciegas "Ideal - Stock" si el Ideal es exagerado frente a las ventas (ej. Ideal 500 cuando vendió 12): ajusta "cantidad_recomendada" con base en "CantSugRotacion({dias_cobertura_obj}d)" y las ventas reales.
5. PRESUPUESTO: Si el presupuesto es > 0, prioriza con "accion": "comprar" los de mayor urgencia, rotación y margen hasta no exceder {presupuesto_max:.2f} Soles; el resto márcalo como "pausar" indicando que quedó fuera de presupuesto por prioridad.
6. DEMANDA NUEVA: Puedes incluir hasta 8 productos clave de FALTANTES sin catálogo o PREGUNTAN Y NO HAY como "tipo": "demanda_nueva", "producto_id": null, sugiriendo el proveedor registrado cuyos rubros coincidan mejor (o "Sin proveedor" si ninguno aplica).
7. Cada "motivo" debe ser conciso (máximo 140 caracteres) citando datos reales (ventas, días cobertura, margen).
"""

    client = genai.Client(api_key=api_key)
    response = _generar_contenido_gemini(
        client,
        modelo,
        prompt,
        types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.15,
            max_output_tokens=8192,
        ),
    )

    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)
    data = json.loads(raw_text)

    resumen_ej = str(data.get("resumen_ejecutivo", "") or "").strip()
    raw_items = data.get("items") or []

    provs_map_norm = {}
    if df_proveedores is not None and not df_proveedores.empty:
        for _, pr in df_proveedores.iterrows():
            pnom = str(pr["nombre"]).strip()
            if pnom:
                provs_map_norm[normalizar_texto(pnom)] = {
                    "id": int(pr["id"]),
                    "nombre": pnom,
                    "telefono": str(pr["telefono"]).strip() if pd.notna(pr.get("telefono")) else "",
                    "contacto": str(pr["contacto"]).strip() if pd.notna(pr.get("contacto")) else "",
                }

    mapa_urg_peso = {"critica": 4, "alta": 3, "media": 2, "baja_rotacion": 1}
    mapa_urg_etq = {
        "critica": "🔴 Crítica",
        "alta": "🟠 Alta",
        "media": "🟡 Media",
        "baja_rotacion": "⚪ Baja rotación",
    }

    filas_comprar = []
    filas_pausar = []
    ahorro_estimado = 0.0
    vistos_pid = set()

    for it in raw_items:
        if not isinstance(it, dict):
            continue
        accion = str(it.get("accion", "comprar")).lower().strip()
        urg_raw = str(it.get("urgencia", "media")).lower().strip()
        if urg_raw not in mapa_urg_etq:
            urg_raw = "baja_rotacion" if accion == "pausar" else "media"
        motivo = str(it.get("motivo", "") or "").strip()

        pid_raw = it.get("producto_id")
        try:
            pid_raw = int(pid_raw) if pid_raw is not None else None
        except (TypeError, ValueError):
            pid_raw = None

        row_cat = cand_by_pid.get(pid_raw) if pid_raw in cand_by_pid else None
        if row_cat is None and pid_raw is not None and not df_metricas.empty:
            sub_m = df_metricas[df_metricas["producto_id"] == pid_raw]
            if not sub_m.empty:
                row_cat = sub_m.iloc[0]

        if row_cat is not None:
            pid_real = int(row_cat["producto_id"])
            if pid_real in vistos_pid:
                continue
            vistos_pid.add(pid_real)

            cant_ia = float(it.get("cantidad_recomendada") or 0.0)
            stock_act = float(row_cat["stock_actual"])
            ideal_val = float(row_cat["stock_ideal"])
            costo_u = float(row_cat["costo_unitario"])
            cant_fija = max(ideal_val - stock_act, 0.0) if ideal_val > stock_act else 0.0

            if accion == "pausar" or cant_ia <= 0:
                if cant_fija > 0 and costo_u > 0:
                    ahorro_estimado += cant_fija * costo_u
                cob_txt = f"{row_cat['dias_cobertura']:.1f} d" if pd.notna(row_cat["dias_cobertura"]) else "Sin ventas"
                filas_pausar.append(
                    {
                        "producto_id": pid_real,
                        "producto": row_cat["producto"],
                        "proveedor": row_cat["proveedor"],
                        "stock_actual": stock_act,
                        "stock_ideal": ideal_val,
                        "unidades_vendidas": float(row_cat["unidades_vendidas"]),
                        "cobertura_txt": cob_txt,
                        "motivo": motivo or "Baja rotación o cobertura suficiente.",
                    }
                )
            else:
                cant_limpia = _redondear_cantidad_pedido(cant_ia, row_cat["unidad"])
                if cant_fija > cant_limpia and costo_u > 0:
                    ahorro_estimado += (cant_fija - cant_limpia) * costo_u
                cob_txt = f"{row_cat['dias_cobertura']:.1f} d" if pd.notna(row_cat["dias_cobertura"]) else "Sin ventas"
                filas_comprar.append(
                    {
                        "producto_id": pid_real,
                        "es_registrado": 1,
                        "proveedor_id": row_cat["proveedor_id"],
                        "proveedor": row_cat["proveedor"],
                        "telefono": row_cat["telefono"],
                        "contacto": row_cat["contacto"],
                        "producto": row_cat["producto"],
                        "codigo": row_cat["codigo"],
                        "categoria": row_cat["categoria"],
                        "unidad": row_cat["unidad"],
                        "stock_actual": stock_act,
                        "stock_ideal": ideal_val,
                        "unidades_vendidas": float(row_cat["unidades_vendidas"]),
                        "cobertura_txt": cob_txt,
                        "cantidad_sugerida": cant_limpia,
                        "cantidad_texto": f"{fmt_cant(cant_limpia)} {row_cat['unidad']}",
                        "costo_unitario": costo_u,
                        "costo_estimado": cant_limpia * costo_u,
                        "margen_pct": float(row_cat["margen_pct"]),
                        "urgencia_peso": mapa_urg_peso[urg_raw],
                        "urgencia": mapa_urg_etq[urg_raw],
                        "motivo": motivo,
                    }
                )
        else:
            if accion == "pausar":
                continue
            nom_n = str(it.get("nombre_producto", "") or "").strip()
            if not nom_n:
                continue
            try:
                cant_n = max(float(it.get("cantidad_recomendada") or 1.0), 1.0)
            except (TypeError, ValueError):
                cant_n = 1.0

            prov_sug_raw = _limpiar_proveedor_nombre(it.get("proveedor_sugerido"))
            prov_info = provs_map_norm.get(normalizar_texto(prov_sug_raw)) if prov_sug_raw else None
            if prov_info:
                p_id_n, p_nom_n, p_tel_n, p_cont_n = prov_info["id"], prov_info["nombre"], prov_info["telefono"], prov_info["contacto"]
            else:
                p_id_n, p_nom_n, p_tel_n, p_cont_n = None, "⚠️ Sin proveedor asignado", "", ""

            filas_comprar.append(
                {
                    "producto_id": None,
                    "es_registrado": 0,
                    "proveedor_id": p_id_n,
                    "proveedor": p_nom_n,
                    "telefono": p_tel_n,
                    "contacto": p_cont_n,
                    "producto": nom_n,
                    "codigo": "-",
                    "categoria": "Demanda nueva",
                    "unidad": "Unidad",
                    "stock_actual": 0.0,
                    "stock_ideal": 0.0,
                    "unidades_vendidas": 0.0,
                    "cobertura_txt": "Nuevo",
                    "cantidad_sugerida": cant_n,
                    "cantidad_texto": f"{fmt_cant(cant_n)} Unid.",
                    "costo_unitario": 0.0,
                    "costo_estimado": 0.0,
                    "margen_pct": 0.0,
                    "urgencia_peso": mapa_urg_peso[urg_raw],
                    "urgencia": mapa_urg_etq[urg_raw],
                    "motivo": motivo or "Solicitado por clientes / faltante.",
                }
            )

    return {
        "resumen_ejecutivo": resumen_ej,
        "df_comprar": pd.DataFrame(filas_comprar),
        "df_pausar": pd.DataFrame(filas_pausar),
        "ahorro_estimado": ahorro_estimado,
    }
