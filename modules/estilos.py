import html as html_lib

import streamlit as st

from modules.utils import obtener_hora_peru

NOMBRE_FERRETERIA = "FERRETERÍA"
SUBTITULO_FERRETERIA = "Mostrador e Inventario"

ICONOS_MENU = {
    "Caja (POS)": "▸",
    "Asistente IA (Voz y Boletas)": "◈",
    "Gastos": "▪",
    "Reportes y Caja": "▤",
    "Ventas y Devoluciones": "≡",
    "Inventario": "▦",
    "Compras y Reposición": "▾",
    "Faltantes y Pedidos IA": "◉",
    "Proveedores": "◈",
    # Retrocompatibilidad
    "Registrar Venta (POS)": "▸",
    "Control de Gastos": "▪",
    "Modificar / Eliminar Gastos": "◇",
    "Resumen Diario": "▤",
    "Reporte por Fechas / Mes": "▥",
    "Productos Faltantes": "▣",
    "Consultas y Listas de Compra (IA)": "◉",
    "Devoluciones": "↺",
    "Historial de Ventas": "≡",
    "Inventario Actual": "▦",
    "Gestión de Proveedores": "◈",
    "Registrar Producto": "✚",
    "Modificar Datos del Producto": "◇",
    "Registrar Compra / Reposición": "▾",
    "Historial de Compras": "≡",
    "Actualizar Precios": "◆",
    "Historial de Precios": "▴",
    "Eliminar Producto": "×",
}

TEMA_POR_DEFECTO = "madera_artesanal"

TEMAS_VISUALES = {
    "taller_industrial": {
        "nombre": "1. Taller Industrial (Carbón & Amarillo)",
        "subtitulo": "Acero mate y lectura de mostrador",
        "es_oscuro": True,
        "google_fonts": "Barlow:wght@400;500;600;700;800&family=IBM+Plex+Mono:wght@500;600;700",
        "font_display": "'Barlow', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_sans": "'Barlow', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
        "bg": "#151513",
        "sidebar_bg": "#10100E",
        "surface": "#1D1D1A",
        "surface_alt": "#252520",
        "border": "#33332D",
        "border_width": "1px",
        "accent": "#EAB308",
        "accent_hover": "#FACC15",
        "accent_text": "#141412",
        "accent_soft": "rgba(234, 179, 8, 0.14)",
        "accent_selected_text": "#FDE047",
        "text": "#F4F3EE",
        "text_muted": "#A3A196",
        "input_bg": "#171714",
        "radius": "5px",
        "radius_sm": "4px",
        "shadow": "none",
        "table_odd": "#1B1B18",
        "table_even": "#242420",
        "table_text": "#F4F3EE",
        "status_prod_bg": "rgba(34, 197, 94, 0.14)",
        "status_prod_border": "#22C55E",
        "status_prod_text": "#86EFAC",
        "status_local_bg": "rgba(234, 179, 8, 0.14)",
        "status_local_border": "#EAB308",
        "status_local_text": "#FDE047",
    },
    "mostrador_clasico": {
        "nombre": "2. Mostrador Clásico (Papel & Terracota)",
        "subtitulo": "Claro cálido para luz de tienda",
        "es_oscuro": False,
        "google_fonts": "IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500;600;700",
        "font_display": "'IBM Plex Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_sans": "'IBM Plex Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
        "bg": "#F4F0E8",
        "sidebar_bg": "#EAE4D7",
        "surface": "#FFFDF9",
        "surface_alt": "#F7F3EA",
        "border": "#D4CCC0",
        "border_width": "1px",
        "accent": "#B8431B",
        "accent_hover": "#9A3412",
        "accent_text": "#FFFDF9",
        "accent_soft": "rgba(184, 67, 27, 0.10)",
        "accent_selected_text": "#9A3412",
        "text": "#1C1917",
        "text_muted": "#5C564E",
        "input_bg": "#FFFFFF",
        "radius": "7px",
        "radius_sm": "5px",
        "shadow": "0 1px 3px rgba(28, 25, 23, 0.06)",
        "table_odd": "#FFFDF9",
        "table_even": "#F2ECE1",
        "table_text": "#1C1917",
        "status_prod_bg": "rgba(21, 128, 61, 0.10)",
        "status_prod_border": "#15803D",
        "status_prod_text": "#166534",
        "status_local_bg": "rgba(180, 83, 9, 0.10)",
        "status_local_border": "#B45309",
        "status_local_text": "#92400E",
    },
    "neo_editorial": {
        "nombre": "3. Neo-Editorial Gráfico (Cemento & Tinta)",
        "subtitulo": "Alto contraste con trazos definidos",
        "es_oscuro": False,
        "google_fonts": "Space+Grotesk:wght@400;500;600;700&family=Space+Mono:wght@400;700",
        "font_display": "'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_sans": "'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
        "bg": "#ECE9E2",
        "sidebar_bg": "#E1DDD4",
        "surface": "#FFFFFF",
        "surface_alt": "#F6F4EE",
        "border": "#141414",
        "border_width": "2px",
        "accent": "#1D4ED8",
        "accent_hover": "#1E40AF",
        "accent_text": "#FFFFFF",
        "accent_soft": "#DBEAFE",
        "accent_selected_text": "#1E3A8A",
        "text": "#111111",
        "text_muted": "#444444",
        "input_bg": "#FFFFFF",
        "radius": "2px",
        "radius_sm": "2px",
        "shadow": "3px 3px 0px #141414",
        "table_odd": "#FFFFFF",
        "table_even": "#F2EFE8",
        "table_text": "#111111",
        "status_prod_bg": "#DCFCE7",
        "status_prod_border": "#141414",
        "status_prod_text": "#14532D",
        "status_local_bg": "#FEF3C7",
        "status_local_border": "#141414",
        "status_local_text": "#78350F",
    },
    "erp_minimalista": {
        "nombre": "4. ERP Ejecutivo (Blanco & Verde Bosque)",
        "subtitulo": "Sobrio, limpio y corporativo",
        "es_oscuro": False,
        "google_fonts": "DM+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600;700",
        "font_display": "'DM Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_sans": "'DM Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        "font_mono": "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace",
        "bg": "#F8F9FA",
        "sidebar_bg": "#FFFFFF",
        "surface": "#FFFFFF",
        "surface_alt": "#F3F4F6",
        "border": "#E5E7EB",
        "border_width": "1px",
        "accent": "#0F5132",
        "accent_hover": "#0B3D26",
        "accent_text": "#FFFFFF",
        "accent_soft": "rgba(15, 81, 50, 0.09)",
        "accent_selected_text": "#0F5132",
        "text": "#111827",
        "text_muted": "#6B7280",
        "input_bg": "#FFFFFF",
        "radius": "8px",
        "radius_sm": "6px",
        "shadow": "0 1px 2px rgba(17, 24, 39, 0.05)",
        "table_odd": "#FFFFFF",
        "table_even": "#F3F4F6",
        "table_text": "#111827",
        "status_prod_bg": "rgba(15, 81, 50, 0.10)",
        "status_prod_border": "#0F5132",
        "status_prod_text": "#0F5132",
        "status_local_bg": "rgba(217, 119, 6, 0.10)",
        "status_local_border": "#D97706",
        "status_local_text": "#92400E",
    },
    "taller_bronce": {
        "nombre": "5. Ferretería Clásica (Serif Fraunces & Bronce)",
        "subtitulo": "Elegancia tradicional de tienda histórica",
        "es_oscuro": False,
        "google_fonts": "Fraunces:opsz,wght@9..144,600;9..144,700;9..144,800&family=Source+Sans+3:wght@400;500;600;700&family=Fira+Code:wght@500;600;700",
        "font_display": "'Fraunces', Georgia, serif",
        "font_sans": "'Source Sans 3', -apple-system, BlinkMacSystemFont, sans-serif",
        "font_mono": "'Fira Code', ui-monospace, monospace",
        "bg": "#F7F3EB",
        "sidebar_bg": "#EFE8DA",
        "surface": "#FFFDF8",
        "surface_alt": "#F4EDE0",
        "border": "#D6CBB8",
        "border_width": "1px",
        "accent": "#9A5B13",
        "accent_hover": "#7C470D",
        "accent_text": "#FFFDF8",
        "accent_soft": "rgba(154, 91, 19, 0.11)",
        "accent_selected_text": "#7C470D",
        "text": "#1F1B16",
        "text_muted": "#635A4E",
        "input_bg": "#FFFFFF",
        "radius": "6px",
        "radius_sm": "4px",
        "shadow": "0 1px 3px rgba(31, 27, 22, 0.06)",
        "table_odd": "#FFFDF8",
        "table_even": "#F3ECE0",
        "table_text": "#1F1B16",
        "status_prod_bg": "rgba(21, 128, 61, 0.10)",
        "status_prod_border": "#15803D",
        "status_prod_text": "#166534",
        "status_local_bg": "rgba(154, 91, 19, 0.12)",
        "status_local_border": "#9A5B13",
        "status_local_text": "#7C470D",
    },
    "acero_tactico": {
        "nombre": "6. Acero Técnico (Oswald Condensada & Rojo)",
        "subtitulo": "Títulos de alto impacto tipo cartel técnico",
        "es_oscuro": True,
        "google_fonts": "Oswald:wght@500;600;700&family=Work+Sans:wght@400;500;600;700&family=Roboto+Mono:wght@500;600;700",
        "font_display": "'Oswald', 'Arial Narrow', sans-serif",
        "font_sans": "'Work Sans', -apple-system, BlinkMacSystemFont, sans-serif",
        "font_mono": "'Roboto Mono', ui-monospace, monospace",
        "bg": "#121316",
        "sidebar_bg": "#0C0D10",
        "surface": "#1B1D22",
        "surface_alt": "#23262D",
        "border": "#343944",
        "border_width": "1px",
        "accent": "#DC2626",
        "accent_hover": "#EF4444",
        "accent_text": "#FFFFFF",
        "accent_soft": "rgba(220, 38, 38, 0.16)",
        "accent_selected_text": "#FCA5A5",
        "text": "#F3F4F6",
        "text_muted": "#9CA3AF",
        "input_bg": "#15171C",
        "radius": "3px",
        "radius_sm": "3px",
        "shadow": "none",
        "table_odd": "#181A1F",
        "table_even": "#22252C",
        "table_text": "#F3F4F6",
        "status_prod_bg": "rgba(34, 197, 94, 0.14)",
        "status_prod_border": "#22C55E",
        "status_prod_text": "#86EFAC",
        "status_local_bg": "rgba(220, 38, 38, 0.16)",
        "status_local_border": "#DC2626",
        "status_local_text": "#FCA5A5",
    },
    "plano_arquitecto": {
        "nombre": "7. Plano Blueprint (Chakra Petch & Azul Técnico)",
        "subtitulo": "Estética de ingeniería y planos de obra",
        "es_oscuro": False,
        "google_fonts": "Chakra+Petch:wght@500;600;700&family=Exo+2:wght@400;500;600;700&family=Share+Tech+Mono",
        "font_display": "'Chakra Petch', sans-serif",
        "font_sans": "'Exo 2', -apple-system, BlinkMacSystemFont, sans-serif",
        "font_mono": "'Share Tech Mono', ui-monospace, monospace",
        "bg": "#EDF3F8",
        "sidebar_bg": "#E1ECF4",
        "surface": "#FFFFFF",
        "surface_alt": "#F2F7FB",
        "border": "#9FB3C8",
        "border_width": "1px",
        "accent": "#0B4F8A",
        "accent_hover": "#083C6B",
        "accent_text": "#FFFFFF",
        "accent_soft": "rgba(11, 79, 138, 0.11)",
        "accent_selected_text": "#083C6B",
        "text": "#102A43",
        "text_muted": "#486581",
        "input_bg": "#FFFFFF",
        "radius": "3px",
        "radius_sm": "2px",
        "shadow": "0 1px 2px rgba(16, 42, 67, 0.06)",
        "table_odd": "#FFFFFF",
        "table_even": "#EBF2F7",
        "table_text": "#102A43",
        "status_prod_bg": "rgba(11, 79, 138, 0.10)",
        "status_prod_border": "#0B4F8A",
        "status_prod_text": "#083C6B",
        "status_local_bg": "rgba(180, 83, 9, 0.10)",
        "status_local_border": "#B45309",
        "status_local_text": "#92400E",
    },
    "madera_artesanal": {
        "nombre": "8. Taller Nogal (Bricolage Grotesque & Cobre)",
        "subtitulo": "Carpintería y herrajes en tono cálido oscuro",
        "es_oscuro": True,
        "google_fonts": "Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700;12..96,800&family=Nunito+Sans:wght@400;500;600;700&family=Inconsolata:wght@600;700",
        "font_display": "'Bricolage Grotesque', sans-serif",
        "font_sans": "'Nunito Sans', -apple-system, BlinkMacSystemFont, sans-serif",
        "font_mono": "'Inconsolata', ui-monospace, monospace",
        "bg": "#1C1917",
        "sidebar_bg": "#151210",
        "surface": "#26211E",
        "surface_alt": "#302A26",
        "border": "#453D37",
        "border_width": "1px",
        "accent": "#D97742",
        "accent_hover": "#EA8A55",
        "accent_text": "#151210",
        "accent_soft": "rgba(217, 119, 66, 0.16)",
        "accent_selected_text": "#FDBA8C",
        "text": "#F5F0EB",
        "text_muted": "#B0A59B",
        "input_bg": "#1F1B18",
        "radius": "9px",
        "radius_sm": "6px",
        "shadow": "0 2px 6px rgba(0, 0, 0, 0.28)",
        "table_odd": "#231E1B",
        "table_even": "#2E2824",
        "table_text": "#F5F0EB",
        "status_prod_bg": "rgba(74, 222, 128, 0.12)",
        "status_prod_border": "#4ADE80",
        "status_prod_text": "#86EFAC",
        "status_local_bg": "rgba(217, 119, 66, 0.16)",
        "status_local_border": "#D97742",
        "status_local_text": "#FDBA8C",
    },
}


def obtener_tema_actual(tema_key: str | None = None) -> dict:
    """Retorna la configuración de estilo del tema elegido o el tema por defecto."""
    clave = tema_key
    if not clave:
        try:
            clave = st.session_state.get("tema_visual", TEMA_POR_DEFECTO)
        except Exception:
            clave = TEMA_POR_DEFECTO
    return TEMAS_VISUALES.get(clave, TEMAS_VISUALES[TEMA_POR_DEFECTO])


def _construir_css_tema(t: dict) -> str:
    """Genera CSS completo respetando tema oscuro o claro con contraste garantizado."""
    color_scheme = "dark" if t["es_oscuro"] else "light"
    alert_bg = t["surface_alt"]
    btn_sec_bg = t["surface"] if not t["es_oscuro"] else t["surface_alt"]
    btn_sec_hover = t["surface_alt"] if not t["es_oscuro"] else t["border"]
    header_icon_color = t["text"]

    textura_fondo = (
        "background-image: radial-gradient(rgba(245, 240, 235, 0.032) 1px, transparent 0);"
        "background-size: 22px 22px;"
        if t["es_oscuro"]
        else ""
    )

    return f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family={t["google_fonts"]}&display=swap');

        :root {{
            --ferre-bg: {t["bg"]};
            --ferre-surface: {t["surface"]};
            --ferre-accent: {t["accent"]};
            --ferre-mono: {t["font_mono"]};
        }}

        html, body, .stApp {{
            color-scheme: {color_scheme};
            font-family: {t["font_sans"]} !important;
        }}

        .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
            background-color: {t["bg"]} !important;
            {textura_fondo}
            color: {t["text"]} !important;
            font-family: {t["font_sans"]} !important;
        }}

        header[data-testid="stHeader"] {{
            background: transparent !important;
        }}
        header[data-testid="stHeader"] button,
        [data-testid="stSidebarCollapsedControl"] button,
        [data-testid="collapsedControl"] button {{
            color: {header_icon_color} !important;
        }}
        header[data-testid="stHeader"] svg,
        [data-testid="stSidebarCollapsedControl"] svg,
        [data-testid="collapsedControl"] svg {{
            fill: {header_icon_color} !important;
            color: {header_icon_color} !important;
        }}

        .block-container {{
            padding-top: 3.1rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1320px;
        }}

        /* Ocultar botón Deploy distractor */
        .stDeployButton, [data-testid="stAppDeployButton"] {{
            display: none !important;
        }}

        /* Tipografía base y contraste seguro sobre tema oscuro o claro */
        [data-testid="stAppViewContainer"] p,
        [data-testid="stAppViewContainer"] li,
        [data-testid="stAppViewContainer"] label,
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li,
        .stButton button,
        input,
        textarea {{
            color: {t["text"]};
            font-family: {t["font_sans"]} !important;
        }}
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p {{
            color: {t["text_muted"]} !important;
        }}
        h1, h2, h3, h4 {{
            color: {t["text"]} !important;
            font-family: {t["font_display"]} !important;
            letter-spacing: -0.015em;
        }}
        h2 {{
            font-size: 1.42rem !important;
            font-weight: 700 !important;
        }}
        h3 {{
            font-size: 1.08rem !important;
            font-weight: 700 !important;
        }}
        code, .ferre-mono {{
            font-family: {t["font_mono"]} !important;
        }}

        /* Encabezado arquitectónico de página */
        .ferre-topbar {{
            background-color: {t["surface"]};
            border: {t["border_width"]} solid {t["border"]};
            border-left: 5px solid {t["accent"]};
            border-radius: {t["radius"]};
            padding: 0.9rem 1.25rem;
            margin-bottom: 1.15rem;
            box-shadow: {t["shadow"]};
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem;
        }}
        .ferre-topbar-title {{
            font-family: {t["font_display"]} !important;
            font-size: 1.32rem;
            font-weight: 800;
            color: {t["text"]} !important;
            margin: 0 !important;
            letter-spacing: -0.015em;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }}
        .ferre-topbar-mark {{
            color: {t["accent"]};
            font-family: {t["font_mono"]};
            font-weight: 700;
        }}
        .ferre-topbar-sub {{
            font-size: 0.80rem;
            color: {t["text_muted"]} !important;
            margin: 0.15rem 0 0 0 !important;
        }}
        .ferre-badges {{
            display: flex;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }}
        .ferre-pill {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.28rem 0.7rem;
            border-radius: {t["radius_sm"]};
            font-family: {t["font_mono"]};
            font-size: 0.75rem;
            font-weight: 600;
            border: {t["border_width"]} solid {t["border"]};
            background: {t["surface_alt"]};
            color: {t["text"]};
        }}
        .ferre-pill-local {{
            background: {t["status_local_bg"]};
            border-color: {t["status_local_border"]};
            color: {t["status_local_text"]};
        }}
        .ferre-pill-prod {{
            background: {t["status_prod_bg"]};
            border-color: {t["status_prod_border"]};
            color: {t["status_prod_text"]};
        }}
        .ferre-dot {{
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: currentColor;
            display: inline-block;
        }}

        /* Barra lateral y tarjeta de marca propia */
        [data-testid="stSidebar"] {{
            background-color: {t["sidebar_bg"]} !important;
            border-right: {t["border_width"]} solid {t["border"]};
        }}
        [data-testid="stSidebar"] .block-container {{
            padding-top: 0.85rem !important;
        }}
        .sidebar-brand {{
            background-color: {t["surface"]};
            border: {t["border_width"]} solid {t["border"]};
            border-top: 4px solid {t["accent"]};
            border-radius: {t["radius"]};
            padding: 0.85rem 0.95rem;
            margin-bottom: 0.65rem;
            box-shadow: {t["shadow"]};
            display: flex;
            align-items: center;
            gap: 0.7rem;
        }}
        .sidebar-brand-title {{
            font-family: {t["font_display"]} !important;
            font-size: 1.02rem;
            font-weight: 800;
            letter-spacing: 0.01em;
            margin: 0 !important;
            color: {t["text"]} !important;
            line-height: 1.2;
        }}
        .sidebar-brand-sub {{
            font-size: 0.73rem;
            color: {t["text_muted"]} !important;
            margin: 0.18rem 0 0 0 !important;
            line-height: 1.2;
        }}
        .sidebar-section-label {{
            font-family: {t["font_mono"]};
            font-size: 0.68rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: {t["text_muted"]};
            margin: 0.8rem 0 0.3rem 0.2rem;
        }}

        /* Navegación del menú lateral */
        [data-testid="stSidebar"] [data-testid="stRadio"] > div[role="radiogroup"] {{
            gap: 0.2rem;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label {{
            width: 100%;
            padding: 0.46rem 0.68rem;
            border-radius: {t["radius_sm"]};
            border: 1px solid transparent;
            transition: background-color 0.12s ease, border-color 0.12s ease;
            cursor: pointer;
            margin-bottom: 0 !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label p {{
            font-size: 0.86rem !important;
            font-weight: 500 !important;
            color: {t["text_muted"]} !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {{
            background-color: {t["accent_soft"]};
            border-color: {t["border"]};
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:hover p {{
            color: {t["text"]} !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {{
            background-color: {t["accent_soft"]};
            border: {t["border_width"]} solid {t["accent"]};
            border-left: 4px solid {t["accent"]};
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) p {{
            color: {t["accent_selected_text"]} !important;
            font-weight: 700 !important;
        }}

        /* Tarjetas KPI con tipografía numérica de caja registradora */
        [data-testid="stMetric"] {{
            background-color: {t["surface"]};
            border: {t["border_width"]} solid {t["border"]};
            border-radius: {t["radius"]};
            padding: 0.8rem 0.92rem;
            box-shadow: {t["shadow"]};
        }}
        [data-testid="stMetricLabel"] p {{
            font-size: 0.74rem !important;
            font-weight: 700 !important;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: {t["text_muted"]} !important;
            white-space: normal !important;
            line-height: 1.25 !important;
        }}
        [data-testid="stMetricValue"],
        [data-testid="stMetricValue"] div {{
            font-family: {t["font_mono"]} !important;
            font-size: 1.28rem !important;
            line-height: 1.25 !important;
            font-variant-numeric: tabular-nums;
            font-weight: 700 !important;
            color: {t["text"]} !important;
            letter-spacing: -0.02em;
        }}
        [data-testid="stMetricValue"] > div,
        [data-testid="stMetricDelta"] > div {{
            overflow: visible !important;
            text-overflow: clip !important;
            white-space: normal !important;
        }}

        /* Formularios, expanders y contenedores */
        [data-testid="stForm"] {{
            background-color: {t["surface"]};
            border: {t["border_width"]} solid {t["border"]};
            border-radius: {t["radius"]};
            padding: 1.15rem;
            box-shadow: {t["shadow"]};
        }}
        [data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: {t["surface"]};
            border-radius: {t["radius"]} !important;
            border: {t["border_width"]} solid {t["border"]} !important;
            box-shadow: {t["shadow"]};
        }}
        [data-testid="stExpander"] {{
            background-color: {t["surface"]};
            border: {t["border_width"]} solid {t["border"]} !important;
            border-radius: {t["radius"]} !important;
            box-shadow: {t["shadow"]};
            overflow: hidden;
        }}
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary p {{
            color: {t["text"]} !important;
            font-weight: 600 !important;
        }}

        /* Pestañas limpias */
        .stTabs [data-baseweb="tab-list"] {{
            gap: 0.35rem;
            background-color: {t["surface_alt"]};
            padding: 0.3rem;
            border-radius: {t["radius"]};
            border: {t["border_width"]} solid {t["border"]};
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: {t["radius_sm"]} !important;
            padding: 0.45rem 0.95rem !important;
            font-weight: 600 !important;
            color: {t["text_muted"]} !important;
            border: none !important;
        }}
        .stTabs [data-baseweb="tab"] p {{
            color: inherit !important;
        }}
        .stTabs [aria-selected="true"] {{
            background-color: {t["surface"]} !important;
            color: {t["accent_selected_text"]} !important;
            border: 1px solid {t["border"]} !important;
            font-weight: 700 !important;
        }}
        .stTabs [data-baseweb="tab-highlight"] {{
            display: none !important;
        }}

        /* Botones primarios y secundarios (sin degradados de IA) */
        .stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {{
            border-radius: {t["radius_sm"]} !important;
            font-weight: 600 !important;
            padding: 0.46rem 0.95rem !important;
            transition: background-color 0.12s ease, transform 0.1s ease !important;
        }}
        .stButton > button[kind="secondary"],
        .stButton > button:not([kind="primary"]),
        .stDownloadButton > button,
        [data-testid="stFormSubmitButton"] > button:not([kind="primary"]) {{
            background-color: {btn_sec_bg} !important;
            color: {t["text"]} !important;
            border: {t["border_width"]} solid {t["border"]} !important;
            box-shadow: none !important;
        }}
        .stButton > button[kind="secondary"]:hover,
        .stButton > button:not([kind="primary"]):hover,
        .stDownloadButton > button:hover {{
            background-color: {btn_sec_hover} !important;
            border-color: {t["accent"]} !important;
        }}
        .stButton > button[kind="secondary"] p,
        .stButton > button:not([kind="primary"]) p,
        .stDownloadButton > button p {{
            color: {t["text"]} !important;
        }}
        .stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] > button[kind="primary"] {{
            background: {t["accent"]} !important;
            border: {t["border_width"]} solid {t["accent"]} !important;
            color: {t["accent_text"]} !important;
            box-shadow: {t["shadow"]} !important;
        }}
        .stButton > button[kind="primary"] p,
        [data-testid="stFormSubmitButton"] > button[kind="primary"] p {{
            color: {t["accent_text"]} !important;
            font-weight: 700 !important;
        }}
        .stButton > button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {{
            background: {t["accent_hover"]} !important;
            border-color: {t["accent_hover"]} !important;
        }}

        /* Inputs, números, fechas y selectboxes legibles en claro y oscuro */
        .stTextInput input,
        .stNumberInput input,
        .stTextArea textarea,
        .stDateInput input,
        [data-baseweb="input"],
        [data-baseweb="base-input"],
        [data-baseweb="select"] > div {{
            background-color: {t["input_bg"]} !important;
            color: {t["text"]} !important;
            border-color: {t["border"]} !important;
            border-radius: {t["radius_sm"]} !important;
        }}
        [data-baseweb="select"] span,
        [data-baseweb="select"] input,
        [data-baseweb="select"] div {{
            color: {t["text"]} !important;
        }}
        [data-baseweb="select"] svg {{
            fill: {t["text_muted"]} !important;
            color: {t["text_muted"]} !important;
        }}
        [data-testid="stNumberInputStepUp"],
        [data-testid="stNumberInputStepDown"] {{
            background-color: {t["surface_alt"]} !important;
            color: {t["text"]} !important;
            border-color: {t["border"]} !important;
        }}

        /* Desplegables abiertos */
        [data-baseweb="popover"],
        [role="listbox"] {{
            background-color: {t["surface"]} !important;
            border: {t["border_width"]} solid {t["border"]} !important;
            border-radius: {t["radius_sm"]} !important;
        }}
        [role="listbox"] [role="option"] {{
            border-bottom: 1px solid {t["border"]} !important;
            color: {t["table_text"]} !important;
            padding-top: 0.42rem !important;
            padding-bottom: 0.42rem !important;
        }}
        [role="listbox"] [role="option"]:nth-child(odd) {{
            background-color: {t["table_odd"]} !important;
        }}
        [role="listbox"] [role="option"]:nth-child(even) {{
            background-color: {t["table_even"]} !important;
        }}
        [role="listbox"] [role="option"]:hover,
        [role="listbox"] [role="option"][aria-selected="true"] {{
            background-color: {t["accent_soft"]} !important;
            color: {t["text"]} !important;
        }}

        /* Alertas y file uploader */
        [data-testid="stAlert"] {{
            background-color: {alert_bg} !important;
            border: {t["border_width"]} solid {t["border"]} !important;
            border-radius: {t["radius"]} !important;
            color: {t["text"]} !important;
        }}
        [data-testid="stFileUploaderDropzone"] {{
            background-color: {t["surface_alt"]} !important;
            border: 1px dashed {t["border"]} !important;
            border-radius: {t["radius"]} !important;
        }}

        /* Tablas de datos */
        [data-testid="stDataFrame"] {{
            border-radius: {t["radius"]};
            overflow: hidden;
            border: {t["border_width"]} solid {t["border"]};
            background-color: {t["surface"]};
        }}

        /* Tarjetas consecutivas con ligera diferenciación */
        [data-testid="stVerticalBlock"] > div:nth-child(odd) > [data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: {t["surface"]} !important;
            border-left: 3px solid {t["border"]} !important;
        }}
        [data-testid="stVerticalBlock"] > div:nth-child(even) > [data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: {t["surface_alt"]} !important;
            border-left: 3px solid {t["accent"]} !important;
        }}

        /* Tarjetas KPI a medida Taller Nogal */
        .nogal-kpi-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
            gap: 0.75rem;
            margin: 0.45rem 0 0.9rem 0;
        }}
        .nogal-kpi-card {{
            background-color: {t["surface"]};
            border: {t["border_width"]} solid {t["border"]};
            border-top: 3px solid var(--kpi-tone, {t["accent"]});
            border-radius: {t["radius"]};
            padding: 0.85rem 1rem;
            box-shadow: {t["shadow"]};
        }}
        .nogal-kpi-label {{
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: {t["text_muted"]};
            line-height: 1.25;
        }}
        .nogal-kpi-value {{
            font-family: {t["font_mono"]} !important;
            font-size: 1.36rem;
            font-weight: 700;
            font-variant-numeric: tabular-nums;
            color: {t["text"]};
            margin-top: 0.25rem;
            line-height: 1.2;
        }}
        .nogal-kpi-sub {{
            font-size: 0.78rem;
            color: {t["text_muted"]};
            margin-top: 0.3rem;
            line-height: 1.3;
        }}

        /* Píldoras horizontales en vista principal (sub-navegación, pagos, filtros) */
        [data-testid="stMain"] [data-testid="stRadio"] > div[role="radiogroup"] {{
            gap: 0.42rem !important;
        }}
        [data-testid="stMain"] [data-testid="stRadio"] label {{
            background-color: {t["surface_alt"]};
            border: 1px solid {t["border"]};
            border-radius: {t["radius_sm"]};
            padding: 0.36rem 0.78rem !important;
            cursor: pointer;
            transition: background-color 0.12s ease, border-color 0.12s ease;
        }}
        [data-testid="stMain"] [data-testid="stRadio"] label:hover {{
            border-color: {t["accent"]};
            background-color: {t["accent_soft"]};
        }}
        [data-testid="stMain"] [data-testid="stRadio"] label:has(input:checked) {{
            background-color: {t["accent_soft"]};
            border-color: {t["accent"]};
        }}
        [data-testid="stMain"] [data-testid="stRadio"] label:has(input:checked) p {{
            color: {t["accent_selected_text"]} !important;
            font-weight: 700 !important;
        }}

        /* Total de caja registradora POS */
        .nogal-ticket-box {{
            background-color: {t["sidebar_bg"]};
            border: 1px solid {t["accent"]};
            border-radius: {t["radius"]};
            padding: 0.7rem 1rem;
            margin: 0.55rem 0;
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: 0.5rem;
        }}
        .nogal-ticket-lbl {{
            font-size: 0.76rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: {t["text_muted"]};
        }}
        .nogal-ticket-total {{
            font-family: {t["font_mono"]} !important;
            font-size: 1.55rem;
            font-weight: 700;
            font-variant-numeric: tabular-nums;
            color: {t["accent_selected_text"]};
        }}
        </style>
        """


_TONOS_KPI = {
    "copper": "#D97742",
    "sage": "#4ADE80",
    "amber": "#F59E0B",
    "crimson": "#F87171",
    "neutral": "#78716C",
}


def renderizar_kpis_nogal(tarjetas: list[dict]):
    """Renderiza una grilla responsive de tarjetas KPI a medida Taller Nogal."""
    if not tarjetas:
        return
    bloques = []
    for t_card in tarjetas:
        lbl = html_lib.escape(str(t_card.get("label", "")))
        val = html_lib.escape(str(t_card.get("value", "")))
        sub = str(t_card.get("sub", "") or "").strip()
        tone_key = str(t_card.get("tone", "copper") or "copper")
        tone_color = _TONOS_KPI.get(tone_key, tone_key if tone_key.startswith("#") else "#D97742")
        sub_html = f'<div class="nogal-kpi-sub">{html_lib.escape(sub)}</div>' if sub else ""
        bloques.append(
            f'<div class="nogal-kpi-card" style="--kpi-tone:{tone_color};">'
            f'<div class="nogal-kpi-label">{lbl}</div>'
            f'<div class="nogal-kpi-value">{val}</div>'
            f'{sub_html}'
            f'</div>'
        )
    st.markdown(f'<div class="nogal-kpi-grid">{"".join(bloques)}</div>', unsafe_allow_html=True)


def aplicar_tema(tema_key: str | None = None):
    """Inyecta el CSS correspondiente al tema visual seleccionado."""
    t = obtener_tema_actual(tema_key)
    st.markdown(_construir_css_tema(t), unsafe_allow_html=True)


def aplicar_estilos_oscuros():
    """Alias retrocompatible que aplica el tema activo."""
    aplicar_tema()


def renderizar_marca_sidebar(tema_key: str | None = None):
    """Renderiza el emblema SVG geométrico y título de la tienda en la barra lateral."""
    t = obtener_tema_actual(tema_key)
    svg_logo = (
        f'<svg width="34" height="34" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<polygon points="18,2 32,10 32,26 18,34 4,26 4,10" fill="{t["accent"]}" />'
        f'<circle cx="18" cy="18" r="6" fill="{t["surface"]}" />'
        f'<rect x="16.2" y="8" width="3.6" height="5" fill="{t["surface"]}" rx="1"/>'
        f'</svg>'
    )
    st.sidebar.markdown(
        f"""
        <div class="sidebar-brand">
            <div>{svg_logo}</div>
            <div>
                <p class="sidebar-brand-title">{html_lib.escape(NOMBRE_FERRETERIA)}</p>
                <p class="sidebar-brand-sub">{html_lib.escape(SUBTITULO_FERRETERIA)}</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def renderizar_topbar(menu: str, es_local: bool, tema_key: str | None = None):
    ahora_pe = obtener_hora_peru()
    marca = ICONOS_MENU.get(menu, "▪")
    badge_entorno = (
        '<span class="ferre-pill ferre-pill-local"><span class="ferre-dot"></span> Modo Local</span>'
        if es_local
        else '<span class="ferre-pill ferre-pill-prod"><span class="ferre-dot"></span> Supabase en vivo</span>'
    )

    st.markdown(
        f"""
        <div class="ferre-topbar">
            <div>
                <p class="ferre-topbar-title"><span class="ferre-topbar-mark">{marca}</span> {menu}</p>
                <p class="ferre-topbar-sub">Control operativo de caja, stock y reposición</p>
            </div>
            <div class="ferre-badges">
                <span class="ferre-pill">{ahora_pe.strftime('%d/%m/%Y · %H:%M')}</span>
                {badge_entorno}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
