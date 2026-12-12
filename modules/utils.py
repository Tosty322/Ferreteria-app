from datetime import datetime, timedelta
import difflib
import re
import unicodedata

import streamlit as st

CATEGORIAS_DISPONIBLES = [
    "Gasfitería",
    "Electricidad",
    "Construcción",
    "Herramientas",
    "Pinturas",
    "Plásticos",
    "Limpieza",
    "Iluminación",
    "Cerrajería",
    "Otros",
]

CATEGORIAS_GASTOS = [
    "Comida y bebida",
    "Compras para el local",
    "Luis",
    "Percy",
    "Nercy",
    "Jair",
    "Ray",
    "Benjamin",
]


def obtener_hora_peru():
    return datetime.utcnow() - timedelta(hours=5)


def fmt_soles(valor):
    try:
        return f"S/ {float(valor):,.2f}"
    except (TypeError, ValueError):
        return "S/ 0.00"


def fmt_cant(valor):
    try:
        v = float(valor)
        if v == int(v):
            return f"{int(v):,}"
        return f"{v:,.5f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return "0"


def mostrar_tabla(df, hide_index=True, use_container_width=True):
    if df is None or df.empty:
        return
    df_vista = df.reset_index(drop=True)
    try:
        from modules.estilos import obtener_tema_actual

        t = obtener_tema_actual()
        c_odd = t.get("table_odd", "#111A2E")
        c_even = t.get("table_even", "#1F304D")
        c_txt = t.get("table_text", "#F8FAFC")

        def _estilo_zebra(fila):
            if fila.name % 2 == 1:
                return [f"background-color: {c_even}; color: {c_txt};"] * len(fila)
            return [f"background-color: {c_odd}; color: {c_txt};"] * len(fila)

        styler = df_vista.style.apply(_estilo_zebra, axis=1)
        st.dataframe(styler, use_container_width=use_container_width, hide_index=hide_index)
    except Exception:
        st.dataframe(df_vista, use_container_width=use_container_width, hide_index=hide_index)


def conectar_db():
    return st.connection("postgresql", type="sql")


def es_modo_local(conn):
    try:
        return conn.engine.dialect.name == "sqlite"
    except Exception:
        return False


def rango_fechas_sql(fecha_ini, fecha_fin):
    """Retorna (inicio_inclusivo, fin_exclusivo) en formato ISO compatible con SQLite y PostgreSQL."""
    if hasattr(fecha_ini, "date"):
        fecha_ini = fecha_ini.date()
    if hasattr(fecha_fin, "date"):
        fecha_fin = fecha_fin.date()
    if fecha_fin < fecha_ini:
        fecha_ini, fecha_fin = fecha_fin, fecha_ini
    ini_str = fecha_ini.strftime("%Y-%m-%d 00:00:00")
    fin_sig_str = (fecha_fin + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
    return ini_str, fin_sig_str


def normalizar_texto(texto):
    if texto is None:
        return ""
    s = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def buscar_producto_similar(nombre_buscado, catalogo_norm):
    objetivo = normalizar_texto(nombre_buscado)
    if not objetivo or len(objetivo) < 3:
        return None
    mejor = None
    mejor_score = 0.0
    for item in catalogo_norm:
        cand = item["norm"]
        if not cand:
            continue
        if objetivo == cand:
            return item["row"]
        if len(objetivo) >= 5 and (objetivo in cand or cand in objetivo):
            score = 0.85
        else:
            score = difflib.SequenceMatcher(None, objetivo, cand).ratio()
        if score > mejor_score:
            mejor_score = score
            mejor = item["row"]
    return mejor if mejor_score >= 0.72 else None


def flash_success(mensaje: str):
    """Guarda un mensaje de éxito para mostrarlo después de st.rerun()."""
    st.session_state["global_flash_success"] = mensaje


def mostrar_flash():
    """Muestra y limpia el mensaje de éxito pendiente tras un rerun."""
    if "global_flash_success" in st.session_state:
        st.success(st.session_state.pop("global_flash_success"))
