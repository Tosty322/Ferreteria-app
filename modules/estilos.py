import streamlit as st

from modules.utils import obtener_hora_peru

ICONOS_MENU = {
    "Registrar Venta (POS)": "🛒",
    "Asistente IA (Voz y Boletas)": "🎙️",
    "Control de Gastos": "💸",
    "Modificar / Eliminar Gastos": "✏️",
    "Resumen Diario": "📊",
    "Reporte por Fechas / Mes": "📅",
    "Productos Faltantes": "📝",
    "Consultas y Listas de Compra (IA)": "🧠",
    "Devoluciones": "🔄",
    "Historial de Ventas": "🧾",
    "Inventario Actual": "📦",
    "Gestión de Proveedores": "🤝",
    "Registrar Producto": "➕",
    "Modificar Datos del Producto": "🛠️",
    "Registrar Compra / Reposición": "📥",
    "Historial de Compras": "📋",
    "Actualizar Precios": "🏷️",
    "Historial de Precios": "📈",
    "Eliminar Producto": "🗑️",
}


def aplicar_estilos_oscuros():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        }

        /* Fondo principal oscuro y espaciado superior limpio */
        .stApp {
            background-color: #0B1120;
            color: #F1F5F9;
        }
        header[data-testid="stHeader"] {
            background: transparent !important;
        }
        .block-container {
            padding-top: 3.4rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1320px;
        }

        /* Ocultar botón Deploy distractor */
        .stDeployButton, [data-testid="stAppDeployButton"] {
            display: none !important;
        }

        /* Banner superior oscuro con acento naranja */
        .ferre-topbar {
            background: linear-gradient(135deg, #131C31 0%, #19243D 100%);
            border: 1px solid #24324B;
            border-left: 5px solid #F97316;
            border-radius: 14px;
            padding: 1rem 1.35rem;
            margin-bottom: 1.25rem;
            box-shadow: 0 4px 14px rgba(0, 0, 0, 0.28);
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem;
        }
        .ferre-topbar-title {
            font-size: 1.35rem;
            font-weight: 800;
            color: #F8FAFC;
            margin: 0;
            letter-spacing: -0.02em;
        }
        .ferre-topbar-sub {
            font-size: 0.84rem;
            color: #94A3B8;
            margin: 0.15rem 0 0 0;
        }
        .ferre-badges {
            display: flex;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }
        .ferre-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.32rem 0.75rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
            border: 1px solid #334155;
            background: #1E293B;
            color: #E2E8F0;
        }
        .ferre-pill-local {
            background: rgba(245, 158, 11, 0.15);
            border-color: #F59E0B;
            color: #FCD34D;
        }
        .ferre-pill-prod {
            background: rgba(34, 197, 94, 0.15);
            border-color: #22C55E;
            color: #86EFAC;
        }

        /* Sidebar oscura con marca y navegación */
        [data-testid="stSidebar"] {
            background-color: #0F172A !important;
            border-right: 1px solid #1E293B;
        }
        [data-testid="stSidebar"] .block-container {
            padding-top: 1rem !important;
        }
        .sidebar-brand {
            background: linear-gradient(135deg, #1E293B 0%, #172554 100%);
            color: #FFFFFF;
            border: 1px solid #334155;
            border-top: 3px solid #F97316;
            border-radius: 14px;
            padding: 0.95rem 1rem;
            margin-bottom: 0.75rem;
            box-shadow: 0 4px 14px rgba(0, 0, 0, 0.3);
        }
        .sidebar-brand-title {
            font-size: 1.05rem;
            font-weight: 800;
            letter-spacing: -0.01em;
            margin: 0;
            color: #F8FAFC;
        }
        .sidebar-brand-sub {
            font-size: 0.75rem;
            color: #94A3B8;
            margin: 0.2rem 0 0 0;
        }
        .sidebar-section-label {
            font-size: 0.7rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: #94A3B8;
            margin: 0.85rem 0 0.35rem 0.25rem;
        }

        /* Radios de navegación en modo oscuro */
        [data-testid="stSidebar"] [data-testid="stRadio"] > div[role="radiogroup"] {
            gap: 0.22rem;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label {
            width: 100%;
            padding: 0.5rem 0.72rem;
            border-radius: 10px;
            border: 1px solid transparent;
            transition: all 0.15s ease;
            cursor: pointer;
            margin-bottom: 0 !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label p {
            font-size: 0.88rem !important;
            font-weight: 500 !important;
            color: #CBD5E1 !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {
            background-color: rgba(249, 115, 22, 0.10);
            border-color: rgba(249, 115, 22, 0.35);
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
            background-color: rgba(249, 115, 22, 0.16);
            border-color: rgba(249, 115, 22, 0.55);
            border-left: 4px solid #F97316;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) p {
            color: #FDBA74 !important;
            font-weight: 700 !important;
        }

        /* Tarjetas de métricas KPI oscuras */
        [data-testid="stMetric"] {
            background-color: #131C31;
            border: 1px solid #24324B;
            border-radius: 14px;
            padding: 0.85rem 0.95rem;
            box-shadow: 0 3px 10px rgba(0, 0, 0, 0.22);
            transition: transform 0.15s ease, border-color 0.15s ease;
        }
        [data-testid="stMetric"]:hover {
            transform: translateY(-1px);
            border-color: #3B4F73;
        }
        [data-testid="stMetricLabel"] p {
            font-size: 0.76rem !important;
            font-weight: 600 !important;
            color: #94A3B8 !important;
            white-space: normal !important;
            line-height: 1.25 !important;
        }
        [data-testid="stMetricValue"] {
            font-size: 1.32rem !important;
            line-height: 1.25 !important;
            font-variant-numeric: tabular-nums;
            font-weight: 800 !important;
            color: #F8FAFC !important;
            letter-spacing: -0.02em;
        }
        [data-testid="stMetricValue"] > div,
        [data-testid="stMetricDelta"] > div {
            overflow: visible !important;
            text-overflow: clip !important;
            white-space: normal !important;
        }

        /* Formularios, expanders y contenedores con borde oscuros */
        [data-testid="stForm"] {
            background-color: #131C31;
            border: 1px solid #24324B;
            border-radius: 14px;
            padding: 1.25rem;
            box-shadow: 0 3px 10px rgba(0, 0, 0, 0.22);
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #131C31;
            border-radius: 14px !important;
            border-color: #24324B !important;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
        }
        [data-testid="stExpander"] {
            background-color: #131C31;
            border: 1px solid #24324B !important;
            border-radius: 14px !important;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
            overflow: hidden;
        }

        /* Pestañas modernas en oscuro */
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.4rem;
            background-color: #0F172A;
            padding: 0.35rem;
            border-radius: 12px;
            border: 1px solid #1E293B;
        }
        .stTabs [data-baseweb="tab"] {
            border-radius: 9px !important;
            padding: 0.5rem 1rem !important;
            font-weight: 600 !important;
            color: #94A3B8 !important;
            border: none !important;
        }
        .stTabs [aria-selected="true"] {
            background-color: #1E293B !important;
            color: #FB923C !important;
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
        }
        .stTabs [data-baseweb="tab-highlight"] {
            display: none !important;
        }

        /* Botones amigables y visibles */
        .stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {
            border-radius: 10px !important;
            font-weight: 600 !important;
            padding: 0.48rem 1rem !important;
            transition: all 0.15s ease !important;
        }
        .stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] > button[kind="primary"] {
            background: linear-gradient(135deg, #F97316 0%, #EA580C 100%) !important;
            border: none !important;
            color: #FFFFFF !important;
            box-shadow: 0 2px 8px rgba(249, 115, 22, 0.35);
        }
        .stButton > button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {
            filter: brightness(1.08);
            transform: translateY(-1px);
        }

        /* Inputs, desplegables y tablas con bandas horizontales alternas */
        .stTextInput input, .stNumberInput input, .stTextArea textarea, [data-baseweb="select"] > div {
            border-radius: 10px !important;
        }
        [data-testid="stDataFrame"] {
            border-radius: 12px;
            overflow: hidden;
            border: 1px solid #2A3C5C;
            background-color: #111A2E;
        }

        /* Desplegables (selectbox): bandas alternas y línea divisoria entre cada producto */
        [role="listbox"] [role="option"] {
            border-bottom: 1px solid #263654 !important;
            padding-top: 0.45rem !important;
            padding-bottom: 0.45rem !important;
        }
        [role="listbox"] [role="option"]:nth-child(odd) {
            background-color: #111A2E !important;
        }
        [role="listbox"] [role="option"]:nth-child(even) {
            background-color: #1D2D49 !important;
        }
        [role="listbox"] [role="option"]:hover,
        [role="listbox"] [role="option"][aria-selected="true"] {
            background-color: rgba(249, 115, 22, 0.24) !important;
        }

        /* Listas de tarjetas y desplegables consecutivos con tonos alternos */
        [data-testid="stVerticalBlock"] > div:nth-child(odd) > [data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #111A2E !important;
            border-left: 3px solid #334155 !important;
        }
        [data-testid="stVerticalBlock"] > div:nth-child(even) > [data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #1B2942 !important;
            border-left: 3px solid #F97316 !important;
        }
        [data-testid="stVerticalBlock"] > div:nth-child(odd) [data-testid="stExpander"] {
            background-color: #111A2E !important;
            border-left: 3px solid #334155 !important;
        }
        [data-testid="stVerticalBlock"] > div:nth-child(even) [data-testid="stExpander"] {
            background-color: #1B2942 !important;
            border-left: 3px solid #F97316 !important;
        }

        /* Títulos de sección nítidos */
        h1, h2, h3 {
            color: #F8FAFC !important;
            letter-spacing: -0.015em;
        }
        h2 {
            font-size: 1.35rem !important;
            font-weight: 700 !important;
        }
        h3 {
            font-size: 1.05rem !important;
            font-weight: 700 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def renderizar_topbar(menu: str, es_local: bool):
    ahora_pe = obtener_hora_peru()
    badge_entorno = (
        '<span class="ferre-pill ferre-pill-local">🧪 Modo Local (Pruebas)</span>'
        if es_local
        else '<span class="ferre-pill ferre-pill-prod">☁️ Supabase en vivo</span>'
    )

    st.markdown(
        f"""
        <div class="ferre-topbar">
            <div>
                <p class="ferre-topbar-title">{ICONOS_MENU.get(menu, '🛠️')} {menu}</p>
                <p class="ferre-topbar-sub">Sistema de Control y Ventas — Ferretería</p>
            </div>
            <div class="ferre-badges">
                <span class="ferre-pill">📅 {ahora_pe.strftime('%d/%m/%Y • %H:%M')}</span>
                {badge_entorno}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
