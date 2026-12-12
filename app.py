import streamlit as st

from modules.estilos import (
    ICONOS_MENU,
    TEMA_POR_DEFECTO,
    aplicar_tema,
    renderizar_marca_sidebar,
    renderizar_topbar,
)
from modules.utils import conectar_db, es_modo_local, mostrar_flash
from modules.vistas_ia import vista_asistente_ia, vista_consultas_y_listas
from modules.vistas_inventario import (
    vista_actualizar_precios,
    vista_eliminar_producto,
    vista_historial_compras,
    vista_historial_precios,
    vista_inventario,
    vista_modificar_producto,
    vista_proveedores,
    vista_registrar_compra,
    vista_registrar_producto,
)
from modules.vistas_operaciones import (
    vista_devoluciones,
    vista_faltantes,
    vista_gastos,
    vista_historial_ventas,
    vista_modificar_gastos,
    vista_pos,
    vista_reporte_fechas,
    vista_resumen_diario,
)

# --- CONFIGURACIÓN DE LA PÁGINA ---
st.set_page_config(
    page_title="Ferretería | Control y Ventas",
    page_icon="▪",
    layout="wide",
    initial_sidebar_state="expanded",
)

conn = conectar_db()
es_local = es_modo_local(conn)

# --- MENÚ LATERAL COMPACTO (9 SECCIONES) Y ACCESOS RÁPIDOS ---
OPCIONES_DIARIAS = [
    "Caja (POS)",
    "Asistente IA (Voz y Boletas)",
    "Gastos",
    "Reportes y Caja",
    "Ventas y Devoluciones",
]
OPCIONES_GESTION = [
    "Inventario",
    "Compras y Reposición",
    "Faltantes y Pedidos IA",
    "Proveedores",
]

_LEGACY_MENU_MAP = {
    "Registrar Venta (POS)": ("Caja (POS)", None),
    "Asistente por Voz (IA)": ("Asistente IA (Voz y Boletas)", None),
    "Control de Gastos": ("Gastos", "sub_gastos", "Registrar Gasto"),
    "Modificar / Eliminar Gastos": ("Gastos", "sub_gastos", "Modificar / Eliminar"),
    "Resumen Diario": ("Reportes y Caja", "sub_reportes", "Resumen Diario"),
    "Reporte por Fechas / Mes": ("Reportes y Caja", "sub_reportes", "Reporte por Fechas / Mes"),
    "Historial de Ventas": ("Ventas y Devoluciones", "sub_ventas", "Historial de Ventas"),
    "Devoluciones": ("Ventas y Devoluciones", "sub_ventas", "Devoluciones"),
    "Inventario Actual": ("Inventario", "sub_inv", "Stock Actual"),
    "Registrar Producto": ("Inventario", "sub_inv", "Registrar Producto"),
    "Modificar Datos del Producto": ("Inventario", "sub_inv", "Modificar Datos"),
    "Actualizar Precios": ("Inventario", "sub_inv", "Actualizar Precios"),
    "Historial de Precios": ("Inventario", "sub_inv", "Historial de Precios"),
    "Eliminar Producto": ("Inventario", "sub_inv", "Eliminar Producto"),
    "Registrar Compra / Reposición": ("Compras y Reposición", "sub_compras", "Registrar Compra"),
    "Historial de Compras": ("Compras y Reposición", "sub_compras", "Historial de Compras"),
    "Consultas y Listas de Compra (IA)": ("Faltantes y Pedidos IA", "sub_pedidos", "Consultas y Listas IA"),
    "Productos Faltantes": ("Faltantes y Pedidos IA", "sub_pedidos", "Productos Faltantes"),
    "Gestión de Proveedores": ("Proveedores", None),
}

if "menu_actual" not in st.session_state:
    st.session_state["menu_actual"] = "Caja (POS)"
elif st.session_state["menu_actual"] in _LEGACY_MENU_MAP:
    mapped = _LEGACY_MENU_MAP[st.session_state["menu_actual"]]
    st.session_state["menu_actual"] = mapped[0]
    if len(mapped) == 3:
        st.session_state[mapped[1]] = mapped[2]

_menu_ini = st.session_state["menu_actual"]
if _menu_ini not in OPCIONES_DIARIAS and _menu_ini not in OPCIONES_GESTION:
    _menu_ini = "Caja (POS)"
    st.session_state["menu_actual"] = _menu_ini

if "radio_diarias" not in st.session_state and "radio_gestion" not in st.session_state:
    st.session_state["radio_diarias"] = _menu_ini if _menu_ini in OPCIONES_DIARIAS else None
    st.session_state["radio_gestion"] = _menu_ini if _menu_ini in OPCIONES_GESTION else None


def _seleccionar_diarias():
    val = st.session_state.get("radio_diarias")
    if val is not None:
        st.session_state["menu_actual"] = val
        st.session_state["radio_gestion"] = None


def _seleccionar_gestion():
    val = st.session_state.get("radio_gestion")
    if val is not None:
        st.session_state["menu_actual"] = val
        st.session_state["radio_diarias"] = None


def _ir_a_seccion(nombre_seccion: str):
    st.session_state["menu_actual"] = nombre_seccion
    if nombre_seccion in OPCIONES_DIARIAS:
        st.session_state["radio_diarias"] = nombre_seccion
        st.session_state["radio_gestion"] = None
    elif nombre_seccion in OPCIONES_GESTION:
        st.session_state["radio_gestion"] = nombre_seccion
        st.session_state["radio_diarias"] = None


aplicar_tema(TEMA_POR_DEFECTO)
renderizar_marca_sidebar(TEMA_POR_DEFECTO)
if es_local:
    st.sidebar.warning("**MODO LOCAL (Pruebas)** — No afecta Supabase ni la web en vivo.")

st.sidebar.markdown('<div class="sidebar-section-label">Operación Diaria</div>', unsafe_allow_html=True)
st.sidebar.radio(
    "Seleccione operación diaria:",
    OPCIONES_DIARIAS,
    key="radio_diarias",
    on_change=_seleccionar_diarias,
    format_func=lambda x: f"{ICONOS_MENU.get(x, '▪')}  {x}",
    label_visibility="collapsed",
)

st.sidebar.markdown('<div class="sidebar-section-label">Gestión y Compras</div>', unsafe_allow_html=True)
st.sidebar.radio(
    "Seleccione gestión:",
    OPCIONES_GESTION,
    key="radio_gestion",
    on_change=_seleccionar_gestion,
    format_func=lambda x: f"{ICONOS_MENU.get(x, '▪')}  {x}",
    label_visibility="collapsed",
)

menu = st.session_state["menu_actual"]

renderizar_topbar(menu=menu, es_local=es_local, tema_key=TEMA_POR_DEFECTO)

ACCESOS_RAPIDOS = [
    ("Caja (POS)", "Caja POS"),
    ("Inventario", "Inventario"),
    ("Gastos", "Gastos"),
    ("Reportes y Caja", "Reportes"),
    ("Asistente IA (Voz y Boletas)", "Asistente IA"),
]
cols_nav = st.columns(len(ACCESOS_RAPIDOS))
for idx_nav, (sec_key, sec_lbl) in enumerate(ACCESOS_RAPIDOS):
    with cols_nav[idx_nav]:
        st.button(
            sec_lbl,
            key=f"quick_nav_{idx_nav}",
            type="primary" if menu == sec_key else "secondary",
            use_container_width=True,
            on_click=_ir_a_seccion,
            args=(sec_key,),
        )

mostrar_flash()

# --- ENRUTADOR DE VISTAS CON SUB-NAVEGACIÓN PEREZOSA ---
if menu == "Caja (POS)":
    vista_pos(conn)
elif menu == "Asistente IA (Voz y Boletas)":
    vista_asistente_ia(conn)
elif menu == "Gastos":
    sub_g = st.radio(
        "Sección Gastos",
        ["Registrar Gasto", "Modificar / Eliminar"],
        horizontal=True,
        label_visibility="collapsed",
        key="sub_gastos",
    )
    if sub_g == "Registrar Gasto":
        vista_gastos(conn)
    else:
        vista_modificar_gastos(conn)
elif menu == "Reportes y Caja":
    sub_r = st.radio(
        "Sección Reportes",
        ["Resumen Diario", "Reporte por Fechas / Mes"],
        horizontal=True,
        label_visibility="collapsed",
        key="sub_reportes",
    )
    if sub_r == "Resumen Diario":
        vista_resumen_diario(conn)
    else:
        vista_reporte_fechas(conn)
elif menu == "Ventas y Devoluciones":
    sub_v = st.radio(
        "Sección Ventas",
        ["Historial de Ventas", "Devoluciones"],
        horizontal=True,
        label_visibility="collapsed",
        key="sub_ventas",
    )
    if sub_v == "Historial de Ventas":
        vista_historial_ventas(conn)
    else:
        vista_devoluciones(conn)
elif menu == "Inventario":
    sub_i = st.radio(
        "Sección Inventario",
        ["Stock Actual", "Registrar Producto", "Modificar Datos", "Actualizar Precios", "Historial de Precios", "Eliminar Producto"],
        horizontal=True,
        label_visibility="collapsed",
        key="sub_inv",
    )
    if sub_i == "Stock Actual":
        vista_inventario(conn)
    elif sub_i == "Registrar Producto":
        vista_registrar_producto(conn)
    elif sub_i == "Modificar Datos":
        vista_modificar_producto(conn)
    elif sub_i == "Actualizar Precios":
        vista_actualizar_precios(conn)
    elif sub_i == "Historial de Precios":
        vista_historial_precios(conn)
    else:
        vista_eliminar_producto(conn)
elif menu == "Compras y Reposición":
    sub_c = st.radio(
        "Sección Compras",
        ["Registrar Compra", "Historial de Compras"],
        horizontal=True,
        label_visibility="collapsed",
        key="sub_compras",
    )
    if sub_c == "Registrar Compra":
        vista_registrar_compra(conn)
    else:
        vista_historial_compras(conn)
elif menu == "Faltantes y Pedidos IA":
    sub_p = st.radio(
        "Sección Pedidos",
        ["Consultas y Listas IA", "Productos Faltantes"],
        horizontal=True,
        label_visibility="collapsed",
        key="sub_pedidos",
    )
    if sub_p == "Consultas y Listas IA":
        vista_consultas_y_listas(conn)
    else:
        vista_faltantes(conn)
elif menu == "Proveedores":
    vista_proveedores(conn)
