import streamlit as st

from modules.estilos import (
    ICONOS_MENU,
    TEMAS_VISUALES,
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
    page_icon="🛠️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.session_state.setdefault("tema_visual", TEMA_POR_DEFECTO)

conn = conectar_db()
es_local = es_modo_local(conn)

# --- MENÚ LATERAL SINCRONIZADO EN 1 CLIC CON ICONOS ---
OPCIONES_DIARIAS = [
    "Registrar Venta (POS)",
    "Asistente IA (Voz y Boletas)",
    "Control de Gastos",
    "Modificar / Eliminar Gastos",
    "Resumen Diario",
    "Reporte por Fechas / Mes",
    "Productos Faltantes",
    "Consultas y Listas de Compra (IA)",
    "Devoluciones",
    "Historial de Ventas",
]
OPCIONES_GESTION = [
    "Inventario Actual",
    "Gestión de Proveedores",
    "Registrar Producto",
    "Modificar Datos del Producto",
    "Registrar Compra / Reposición",
    "Historial de Compras",
    "Actualizar Precios",
    "Historial de Precios",
    "Eliminar Producto",
]

if "menu_actual" not in st.session_state:
    st.session_state["menu_actual"] = "Inventario Actual"
if st.session_state.get("menu_actual") == "Asistente por Voz (IA)":
    st.session_state["menu_actual"] = "Asistente IA (Voz y Boletas)"
if st.session_state.get("radio_diarias") == "Asistente por Voz (IA)":
    st.session_state["radio_diarias"] = "Asistente IA (Voz y Boletas)"
if "radio_diarias" not in st.session_state and "radio_gestion" not in st.session_state:
    st.session_state["radio_diarias"] = None
    st.session_state["radio_gestion"] = st.session_state["menu_actual"]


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


renderizar_marca_sidebar(st.session_state.get("tema_visual", TEMA_POR_DEFECTO))
st.sidebar.markdown('<div class="sidebar-section-label">Estilo Visual (Prueba)</div>', unsafe_allow_html=True)
tema_sel = st.sidebar.selectbox(
    "Estilo visual:",
    list(TEMAS_VISUALES.keys()),
    format_func=lambda k: TEMAS_VISUALES[k]["nombre"],
    key="tema_visual",
    label_visibility="collapsed",
)
aplicar_tema(tema_sel)
if es_local:
    st.sidebar.warning("**MODO LOCAL (Pruebas)** — No afecta Supabase ni la web en vivo.")

st.sidebar.markdown('<div class="sidebar-section-label">Operaciones Diarias</div>', unsafe_allow_html=True)
st.sidebar.radio(
    "Seleccione operación diaria:",
    OPCIONES_DIARIAS,
    key="radio_diarias",
    on_change=_seleccionar_diarias,
    format_func=lambda x: f"{ICONOS_MENU.get(x, '▪')}  {x}",
    label_visibility="collapsed",
)

st.sidebar.markdown('<div class="sidebar-section-label">Inventario y Proveedores</div>', unsafe_allow_html=True)
st.sidebar.radio(
    "Seleccione gestión:",
    OPCIONES_GESTION,
    key="radio_gestion",
    on_change=_seleccionar_gestion,
    format_func=lambda x: f"{ICONOS_MENU.get(x, '▪')}  {x}",
    label_visibility="collapsed",
)

menu = st.session_state["menu_actual"]

renderizar_topbar(menu=menu, es_local=es_local, tema_key=tema_sel)
mostrar_flash()

# --- ENRUTADOR DE VISTAS ---
if menu == "Inventario Actual":
    vista_inventario(conn)
elif menu == "Gestión de Proveedores":
    vista_proveedores(conn)
elif menu == "Registrar Producto":
    vista_registrar_producto(conn)
elif menu == "Modificar Datos del Producto":
    vista_modificar_producto(conn)
elif menu == "Productos Faltantes":
    vista_faltantes(conn)
elif menu == "Devoluciones":
    vista_devoluciones(conn)
elif menu == "Control de Gastos":
    vista_gastos(conn)
elif menu == "Modificar / Eliminar Gastos":
    vista_modificar_gastos(conn)
elif menu == "Resumen Diario":
    vista_resumen_diario(conn)
elif menu == "Reporte por Fechas / Mes":
    vista_reporte_fechas(conn)
elif menu == "Registrar Compra / Reposición":
    vista_registrar_compra(conn)
elif menu == "Historial de Compras":
    vista_historial_compras(conn)
elif menu == "Actualizar Precios":
    vista_actualizar_precios(conn)
elif menu == "Historial de Precios":
    vista_historial_precios(conn)
elif menu == "Registrar Venta (POS)":
    vista_pos(conn)
elif menu == "Historial de Ventas":
    vista_historial_ventas(conn)
elif menu == "Eliminar Producto":
    vista_eliminar_producto(conn)
elif menu == "Consultas y Listas de Compra (IA)":
    vista_consultas_y_listas(conn)
elif menu == "Asistente IA (Voz y Boletas)":
    vista_asistente_ia(conn)
