import base64
import calendar
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import make_msgid
import html as html_lib
import io
import json
import re
import smtplib
import time
import urllib.error
import urllib.request

import pandas as pd
from sqlalchemy import text

MODELOS_GEMINI_FALLBACK = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash",
)


def fmt_soles(valor) -> str:
    try:
        return f"S/ {float(valor):,.2f}"
    except (TypeError, ValueError):
        return "S/ 0.00"


def fmt_cant(valor) -> str:
    try:
        v = float(valor)
        if v == int(v):
            return f"{int(v):,}"
        return f"{v:,.5f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return "0"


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


def _llamar_gemini_con_fallback(client, modelo, contents, config):
    """Llama a Gemini con reintento breve y fallback entre modelos sin depender de streamlit."""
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
                msg = str(exc or "").upper()
                es_auth = any(
                    tok in msg
                    for tok in ("API_KEY_INVALID", "INVALID_ARGUMENT: API KEY", "PERMISSION_DENIED", "UNAUTHENTICATED", "401", "403")
                )
                es_reintentable = any(
                    tok in msg
                    for tok in (
                        "503", "429", "500", "504", "UNAVAILABLE", "RESOURCE_EXHAUSTED",
                        "OVERLOADED", "HIGH DEMAND", "TEMPORARILY", "DEADLINE_EXCEEDED", "NOT_FOUND", "404",
                    )
                )
                if es_auth or not es_reintentable:
                    raise
                time.sleep(0.8 if intento + 1 < intentos_mod else 0.3)

    raise RuntimeError(
        f"Gemini temporalmente saturado tras probar {', '.join(modelos_intentar)}: {ultimo_err}"
    ) from ultimo_err

MESES_ES = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}

DIAS_ES = {
    0: "Lunes",
    1: "Martes",
    2: "Miércoles",
    3: "Jueves",
    4: "Viernes",
    5: "Sábado",
    6: "Domingo",
}


def obtener_ahora_peru() -> datetime:
    """Retorna la fecha y hora actual en zona horaria Perú (UTC-5)."""
    return datetime.now(timezone.utc) - timedelta(hours=5)


def obtener_fecha_peru() -> date:
    """Retorna la fecha calendario actual en Perú (UTC-5)."""
    return obtener_ahora_peru().date()


def calcular_rango_periodo(
    tipo: str,
    fecha_ref: date | None = None,
    fecha_explicita: bool = False,
) -> dict:
    """Calcula el rango actual y el período anterior equivalente para diario/semanal/mensual."""
    tipo_norm = str(tipo or "diario").strip().lower()
    if tipo_norm not in ("diario", "semanal", "mensual"):
        raise ValueError(f"Tipo de informe inválido: {tipo}")

    d = fecha_ref or obtener_fecha_peru()

    if tipo_norm == "diario":
        ini = d
        fin = d
        prev_ini = d - timedelta(days=1)
        prev_fin = prev_ini
        dia_nombre = DIAS_ES.get(d.weekday(), "")
        etiqueta = f"{dia_nombre} {d.strftime('%d/%m/%Y')}".strip()
        etiqueta_prev = prev_ini.strftime("%d/%m/%Y")
    elif tipo_norm == "semanal":
        ini = d - timedelta(days=d.weekday())
        fin = ini + timedelta(days=6)
        prev_ini = ini - timedelta(days=7)
        prev_fin = fin - timedelta(days=7)
        etiqueta = f"Semana del {ini.strftime('%d/%m/%Y')} al {fin.strftime('%d/%m/%Y')}"
        etiqueta_prev = f"{prev_ini.strftime('%d/%m')} - {prev_fin.strftime('%d/%m')}"
    else:
        if not fecha_explicita and d.day <= 3:
            fin = d.replace(day=1) - timedelta(days=1)
            ini = fin.replace(day=1)
        else:
            ini = d.replace(day=1)
            ultimo_dia = calendar.monthrange(d.year, d.month)[1]
            fin = d.replace(day=ultimo_dia)

        prev_fin = ini - timedelta(days=1)
        prev_ini = prev_fin.replace(day=1)
        etiqueta = f"{MESES_ES.get(ini.month, '')} {ini.year}".strip()
        etiqueta_prev = f"{MESES_ES.get(prev_ini.month, '')} {prev_ini.year}".strip()

    return {
        "tipo": tipo_norm,
        "fecha_ini": ini,
        "fecha_fin": fin,
        "prev_ini": prev_ini,
        "prev_fin": prev_fin,
        "etiqueta_periodo": etiqueta,
        "etiqueta_prev": etiqueta_prev,
    }


def _query_df(conn_or_engine, sql_str: str, params: dict | None = None) -> pd.DataFrame:
    """Ejecuta un SELECT seguro y devuelve DataFrame usando Engine/Connection de SQLAlchemy."""
    with conn_or_engine.connect() as c:
        res = c.execute(text(sql_str), params or {})
        cols = list(res.keys())
        rows = res.fetchall()
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows, columns=cols)


def _cargar_metricas_basicas(engine, fecha_ini: date, fecha_fin: date) -> dict:
    """Calcula ventas, costos, devoluciones, gastos, compras y detalle completo en un rango."""
    ini_str, fin_sig_str = rango_fechas_sql(fecha_ini, fecha_fin)
    params_rango = {"ini": ini_str, "fin_sig": fin_sig_str}

    df_ventas = _query_df(
        engine,
        """
        SELECT id, fecha_hora, total, metodo_pago, monto_yape, monto_efectivo
        FROM ventas
        WHERE (anulada IS NULL OR anulada = FALSE)
          AND CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora DESC
        """,
        params_rango,
    )
    df_anuladas = _query_df(
        engine,
        """
        SELECT id, fecha_hora, total
        FROM ventas
        WHERE anulada = TRUE
          AND CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        """,
        params_rango,
    )
    df_det = _query_df(
        engine,
        """
        SELECT v.fecha_hora, dv.producto_id,
               COALESCE(p.nombre, 'Producto eliminado') AS producto,
               COALESCE(p.categoria, 'Otros') AS categoria,
               COALESCE(p.unidad_medida, 'Unid.') AS unidad_medida,
               COALESCE(p.stock, 0) AS stock_actual,
               dv.cantidad, dv.subtotal,
               COALESCE(dv.precio_compra, p.precio_compra, 0) AS costo_unitario
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        LEFT JOIN productos p ON dv.producto_id = p.id
        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
          AND CAST(v.fecha_hora AS TEXT) >= :ini AND CAST(v.fecha_hora AS TEXT) < :fin_sig
        """,
        params_rango,
    )
    df_gastos = _query_df(
        engine,
        """
        SELECT id, fecha_hora, categoria, monto, metodo_pago, anotacion, registrado_por
        FROM gastos
        WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora DESC
        """,
        params_rango,
    )
    try:
        df_dev = _query_df(
            engine,
            """
            SELECT d.fecha_hora, d.cantidad, d.monto_reembolso, d.motivo, d.registrado_por,
                   COALESCE(p.nombre, 'Producto') AS producto,
                   COALESCE(p.precio_compra, 0) AS costo_prod
            FROM devoluciones d
            LEFT JOIN ventas v ON d.venta_id = v.id
            LEFT JOIN productos p ON d.producto_id = p.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
              AND CAST(d.fecha_hora AS TEXT) >= :ini AND CAST(d.fecha_hora AS TEXT) < :fin_sig
            ORDER BY d.fecha_hora DESC
            """,
            params_rango,
        )
    except Exception:
        df_dev = pd.DataFrame()

    df_compras = _query_df(
        engine,
        """
        SELECT c.id, c.producto_id, c.cantidad, c.precio_compra_anterior, c.precio_compra_nuevo,
               c.precio_venta_anterior, c.precio_venta_nuevo, c.costo_total, c.fecha_hora,
               COALESCE(p.nombre, 'Producto') AS producto,
               COALESCE(p.unidad_medida, 'Unid.') AS unidad_medida
        FROM compras c
        LEFT JOIN productos p ON c.producto_id = p.id
        WHERE CAST(c.fecha_hora AS TEXT) >= :ini AND CAST(c.fecha_hora AS TEXT) < :fin_sig
        ORDER BY c.fecha_hora DESC
        """,
        params_rango,
    )

    n_boletas = int(len(df_ventas))
    n_anuladas = int(len(df_anuladas))
    ventas_brutas = float(df_ventas["total"].fillna(0).sum()) if not df_ventas.empty else 0.0
    v_efectivo = float(df_ventas["monto_efectivo"].fillna(0).sum()) if not df_ventas.empty else 0.0
    v_yape = float(df_ventas["monto_yape"].fillna(0).sum()) if not df_ventas.empty else 0.0

    devoluciones_tot = float(df_dev["monto_reembolso"].fillna(0).sum()) if not df_dev.empty else 0.0
    costo_dev = (
        float((df_dev["cantidad"].fillna(0) * df_dev["costo_prod"].fillna(0)).sum())
        if not df_dev.empty
        else 0.0
    )

    costo_bruto = (
        float((df_det["cantidad"].fillna(0) * df_det["costo_unitario"].fillna(0)).sum())
        if not df_det.empty
        else 0.0
    )
    costo_mercaderia = max(costo_bruto - costo_dev, 0.0)

    ventas_netas = ventas_brutas - devoluciones_tot
    ganancia_bruta = ventas_netas - costo_mercaderia
    margen_pct = (ganancia_bruta / ventas_netas * 100.0) if ventas_netas > 0 else 0.0

    gastos_totales = float(df_gastos["monto"].fillna(0).sum()) if not df_gastos.empty else 0.0
    g_efectivo = (
        float(df_gastos[df_gastos["metodo_pago"] == "Efectivo"]["monto"].fillna(0).sum())
        if not df_gastos.empty
        else 0.0
    )
    g_yape = (
        float(df_gastos[df_gastos["metodo_pago"] == "Yape / Plin"]["monto"].fillna(0).sum())
        if not df_gastos.empty
        else 0.0
    )
    compras_totales = float(df_compras["costo_total"].fillna(0).sum()) if not df_compras.empty else 0.0

    utilidad_neta = ganancia_bruta - gastos_totales
    flujo_caja = ventas_netas - gastos_totales

    return {
        "df_ventas": df_ventas,
        "df_det": df_det,
        "df_gastos": df_gastos,
        "df_dev": df_dev,
        "df_compras": df_compras,
        "n_boletas": n_boletas,
        "n_anuladas": n_anuladas,
        "ventas_brutas": ventas_brutas,
        "v_efectivo": v_efectivo,
        "v_yape": v_yape,
        "devoluciones_tot": devoluciones_tot,
        "costo_mercaderia": costo_mercaderia,
        "ventas_netas": ventas_netas,
        "ganancia_bruta": ganancia_bruta,
        "margen_pct": margen_pct,
        "gastos_totales": gastos_totales,
        "g_efectivo": g_efectivo,
        "g_yape": g_yape,
        "compras_totales": compras_totales,
        "utilidad_neta": utilidad_neta,
        "flujo_caja": flujo_caja,
        "balance_efectivo": v_efectivo - g_efectivo,
        "balance_yape": v_yape - g_yape,
    }


def _delta_pct(actual: float, anterior: float) -> float | None:
    if anterior is None or abs(anterior) < 1e-9:
        return None
    return ((actual - anterior) / abs(anterior)) * 100.0


def _bucket_serie_periodo(df_in: pd.DataFrame, tipo: str) -> pd.Series:
    if df_in is None or df_in.empty:
        return pd.Series(dtype=object)
    dt = pd.to_datetime(df_in["fecha_hora"], errors="coerce")
    out = pd.Series([None] * len(df_in), index=df_in.index, dtype=object)
    mask = dt.notna()
    if not mask.any():
        return out
    dt_ok = dt[mask]
    if tipo == "diario":
        out.loc[mask] = dt_ok.dt.strftime("%Y-%m-%d")
    elif tipo == "semanal":
        iso = dt_ok.dt.isocalendar()
        out.loc[mask] = iso.year.astype(int).astype(str) + "-W" + iso.week.astype(int).astype(str).str.zfill(2)
    else:
        out.loc[mask] = dt_ok.dt.strftime("%Y-%m")
    return out


def _calcular_comparativa_historica(engine, tipo: str, fecha_ini: date) -> dict:
    """Calcula promedios históricos por período activo (día/semana/mes) previos a fecha_ini."""
    ini_act = fecha_ini.strftime("%Y-%m-%d 00:00:00")
    params_h = {"ini_act": ini_act}

    df_v = _query_df(
        engine,
        """
        SELECT id, fecha_hora, total
        FROM ventas
        WHERE (anulada IS NULL OR anulada = FALSE)
          AND CAST(fecha_hora AS TEXT) < :ini_act
        """,
        params_h,
    )
    df_d = _query_df(
        engine,
        """
        SELECT v.fecha_hora, dv.cantidad,
               COALESCE(dv.precio_compra, p.precio_compra, 0) AS costo_unitario
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        LEFT JOIN productos p ON dv.producto_id = p.id
        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
          AND CAST(v.fecha_hora AS TEXT) < :ini_act
        """,
        params_h,
    )
    try:
        df_dev = _query_df(
            engine,
            """
            SELECT d.fecha_hora, d.cantidad, d.monto_reembolso,
                   COALESCE(p.precio_compra, 0) AS costo_prod
            FROM devoluciones d
            LEFT JOIN ventas v ON d.venta_id = v.id
            LEFT JOIN productos p ON d.producto_id = p.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
              AND CAST(d.fecha_hora AS TEXT) < :ini_act
            """,
            params_h,
        )
    except Exception:
        df_dev = pd.DataFrame()
    df_g = _query_df(
        engine,
        """
        SELECT fecha_hora, monto
        FROM gastos
        WHERE CAST(fecha_hora AS TEXT) < :ini_act
        """,
        params_h,
    )

    def _agg(df_in: pd.DataFrame, col: str, agg_fn: str = "sum") -> dict:
        if df_in is None or df_in.empty:
            return {}
        tmp = df_in.copy()
        tmp["_b"] = _bucket_serie_periodo(tmp, tipo)
        tmp = tmp[tmp["_b"].notna()]
        if tmp.empty:
            return {}
        s = tmp.groupby("_b")[col].count() if agg_fn == "count" else tmp.groupby("_b")[col].sum()
        return {str(k): float(v or 0.0) for k, v in s.items()}

    m_bol = _agg(df_v, "id", "count")
    m_vb = _agg(df_v, "total", "sum")

    if not df_d.empty:
        tmp_d = df_d.copy()
        tmp_d["_cst"] = tmp_d["cantidad"].fillna(0) * tmp_d["costo_unitario"].fillna(0)
        m_cst = _agg(tmp_d, "_cst", "sum")
    else:
        m_cst = {}

    m_dev = _agg(df_dev, "monto_reembolso", "sum")
    if not df_dev.empty:
        tmp_dc = df_dev.copy()
        tmp_dc["_cd"] = tmp_dc["cantidad"].fillna(0) * tmp_dc["costo_prod"].fillna(0)
        m_cdev = _agg(tmp_dc, "_cd", "sum")
    else:
        m_cdev = {}

    m_gas = _agg(df_g, "monto", "sum")

    buckets_todos = set(m_bol) | set(m_vb) | set(m_gas) | set(m_dev)
    res_buckets = []
    for b in sorted(buckets_todos):
        n_b = m_bol.get(b, 0.0)
        vn_b = m_vb.get(b, 0.0) - m_dev.get(b, 0.0)
        cst_b = max(m_cst.get(b, 0.0) - m_cdev.get(b, 0.0), 0.0)
        gas_b = m_gas.get(b, 0.0)
        if n_b > 0 or gas_b > 0 or m_dev.get(b, 0.0) > 0:
            res_buckets.append(
                {
                    "boletas": n_b,
                    "ventas_netas": vn_b,
                    "gastos": gas_b,
                    "utilidad_neta": (vn_b - cst_b) - gas_b,
                }
            )

    n_per = len(res_buckets)
    unidad_map = {
        "diario": "días activos",
        "semanal": "semanas activas",
        "mensual": "meses activos",
    }
    if n_per == 0:
        return {
            "n_periodos": 0,
            "unidad_etiqueta": unidad_map.get(tipo, "períodos"),
            "ventas_netas_prom": 0.0,
            "gastos_totales_prom": 0.0,
            "utilidad_neta_prom": 0.0,
            "boletas_prom": 0.0,
        }

    return {
        "n_periodos": n_per,
        "unidad_etiqueta": unidad_map.get(tipo, "períodos"),
        "ventas_netas_prom": sum(r["ventas_netas"] for r in res_buckets) / n_per,
        "gastos_totales_prom": sum(r["gastos"] for r in res_buckets) / n_per,
        "utilidad_neta_prom": sum(r["utilidad_neta"] for r in res_buckets) / n_per,
        "boletas_prom": sum(r["boletas"] for r in res_buckets) / n_per,
    }


def _calcular_comparativa_mes_anterior(engine, tipo: str, fecha_ini: date) -> dict:
    """Calcula el desempeño del mes calendario anterior y su equivalente comparable."""
    mes_ant_fin = fecha_ini.replace(day=1) - timedelta(days=1)
    mes_ant_ini = mes_ant_fin.replace(day=1)
    etiqueta_mes = f"{MESES_ES.get(mes_ant_ini.month, '')} {mes_ant_ini.year}".strip()

    m_prev = _cargar_metricas_basicas(engine, mes_ant_ini, mes_ant_fin)
    fechas_act = set()
    for df_ref in (m_prev["df_ventas"], m_prev["df_gastos"], m_prev["df_dev"]):
        if df_ref is not None and not df_ref.empty:
            s_dt = pd.to_datetime(df_ref["fecha_hora"], errors="coerce").dropna()
            fechas_act.update(s_dt.dt.date.tolist())

    dias_activos = len(fechas_act)
    semanas_activas = len({(d.isocalendar().year, d.isocalendar().week) for d in fechas_act})
    tiene_datos = dias_activos > 0

    if tipo == "diario":
        divisor = float(dias_activos) if dias_activos > 0 else 0.0
        etiqueta_base = f"Prom. diario {etiqueta_mes}"
    elif tipo == "semanal":
        divisor = float(semanas_activas) if semanas_activas > 0 else 0.0
        etiqueta_base = f"Prom. semanal {etiqueta_mes}"
    else:
        divisor = 1.0 if tiene_datos else 0.0
        etiqueta_base = f"Total {etiqueta_mes}"

    if divisor > 0:
        vn_comp = m_prev["ventas_netas"] / divisor
        gas_comp = m_prev["gastos_totales"] / divisor
        util_comp = m_prev["utilidad_neta"] / divisor
        bol_comp = m_prev["n_boletas"] / divisor
    else:
        vn_comp = gas_comp = util_comp = bol_comp = 0.0

    return {
        "etiqueta_mes": etiqueta_mes,
        "etiqueta_base": etiqueta_base,
        "tiene_datos": tiene_datos,
        "dias_activos": dias_activos,
        "semanas_activas": semanas_activas,
        "ventas_netas_tot": m_prev["ventas_netas"],
        "gastos_tot": m_prev["gastos_totales"],
        "utilidad_neta_tot": m_prev["utilidad_neta"],
        "n_boletas_tot": m_prev["n_boletas"],
        "ventas_netas_comp": vn_comp,
        "gastos_comp": gas_comp,
        "utilidad_neta_comp": util_comp,
        "boletas_comp": bol_comp,
    }


def recopilar_datos_informe(
    engine,
    tipo: str,
    fecha_ini: date,
    fecha_fin: date,
    prev_ini: date,
    prev_fin: date,
    etiqueta_periodo: str = "",
    etiqueta_prev: str = "",
) -> dict:
    """Recopila y estructura toda la información del período actual, comparativa y alertas."""
    act = _cargar_metricas_basicas(engine, fecha_ini, fecha_fin)
    prev = _cargar_metricas_basicas(engine, prev_ini, prev_fin)

    ini_str, fin_sig_str = rango_fechas_sql(fecha_ini, fecha_fin)
    params_rango = {"ini": ini_str, "fin_sig": fin_sig_str}

    # Gastos agrupados por tipo/categoría y detalle
    gastos_por_tipo = []
    gastos_detalle = []
    df_gastos = act["df_gastos"]
    if not df_gastos.empty:
        grp_g = (
            df_gastos.assign(categoria=df_gastos["categoria"].fillna("Sin categoría"))
            .groupby("categoria", as_index=False)
            .agg(n=("id", "count"), monto=("monto", "sum"))
            .sort_values("monto", ascending=False)
        )
        tot_g = max(act["gastos_totales"], 1e-9)
        for _, rg in grp_g.iterrows():
            m_cat = float(rg["monto"])
            gastos_por_tipo.append(
                {
                    "categoria": str(rg["categoria"]),
                    "n": int(rg["n"]),
                    "monto": m_cat,
                    "pct": (m_cat / tot_g * 100.0) if act["gastos_totales"] > 0 else 0.0,
                }
            )
        for _, rg in df_gastos.iterrows():
            gastos_detalle.append(
                {
                    "fecha_hora": str(rg["fecha_hora"]),
                    "categoria": str(rg["categoria"] or "Otros"),
                    "monto": float(rg["monto"] or 0.0),
                    "metodo_pago": str(rg["metodo_pago"] or "Efectivo"),
                    "registrado_por": str(rg["registrado_por"] or "").strip(),
                    "anotacion": str(rg["anotacion"] or "").strip(),
                }
            )

    # Compras registradas en el período
    compras_detalle = []
    costos_subidos = []
    df_compras = act["df_compras"]
    if not df_compras.empty:
        for _, rc in df_compras.iterrows():
            c_ant = float(rc["precio_compra_anterior"] or 0.0)
            c_nue = float(rc["precio_compra_nuevo"] or 0.0)
            es_nuevo = c_ant <= 0.0
            subio_costo = (not es_nuevo) and (c_nue > c_ant + 1e-6)
            item_c = {
                "fecha_hora": str(rc["fecha_hora"]),
                "producto": str(rc["producto"] or "Producto"),
                "unidad": str(rc["unidad_medida"] or "Unid."),
                "cantidad": float(rc["cantidad"] or 0.0),
                "precio_compra_anterior": c_ant,
                "precio_compra_nuevo": c_nue,
                "costo_total": float(rc["costo_total"] or 0.0),
                "subio_costo": subio_costo,
                "es_nuevo": es_nuevo,
            }
            compras_detalle.append(item_c)
            if subio_costo:
                costos_subidos.append(item_c)

    # Top productos y ventas por categoría
    top_productos = []
    ventas_por_categoria = []
    agotados_vendidos_periodo = []
    df_det = act["df_det"]
    if not df_det.empty:
        tmp_det = df_det.copy()
        tmp_det["costo_linea"] = tmp_det["cantidad"].fillna(0) * tmp_det["costo_unitario"].fillna(0)
        grp_p = (
            tmp_det.groupby(["producto_id", "producto", "categoria", "unidad_medida"], as_index=False)
            .agg(
                cantidad=("cantidad", "sum"),
                ingresos=("subtotal", "sum"),
                costo=("costo_linea", "sum"),
                stock_actual=("stock_actual", "min"),
            )
            .sort_values(["ingresos", "cantidad"], ascending=[False, False])
        )
        for _, rp in grp_p.head(10).iterrows():
            ing = float(rp["ingresos"] or 0.0)
            cst = float(rp["costo"] or 0.0)
            gan = ing - cst
            mrg = (gan / ing * 100.0) if ing > 0 else 0.0
            top_productos.append(
                {
                    "producto": str(rp["producto"]),
                    "categoria": str(rp["categoria"] or "Otros"),
                    "unidad": str(rp["unidad_medida"] or "Unid."),
                    "cantidad": float(rp["cantidad"] or 0.0),
                    "ingresos": ing,
                    "costo": cst,
                    "ganancia": gan,
                    "margen_pct": mrg,
                }
            )
        for _, rp in grp_p[grp_p["stock_actual"] <= 0].iterrows():
            agotados_vendidos_periodo.append(
                {
                    "producto": str(rp["producto"]),
                    "unidad": str(rp["unidad_medida"] or "Unid."),
                    "vendido": float(rp["cantidad"] or 0.0),
                }
            )

        grp_c = (
            tmp_det.groupby("categoria", as_index=False)
            .agg(ingresos=("subtotal", "sum"), costo=("costo_linea", "sum"))
            .sort_values("ingresos", ascending=False)
        )
        for _, rc in grp_c.iterrows():
            ing = float(rc["ingresos"] or 0.0)
            cst = float(rc["costo"] or 0.0)
            gan = ing - cst
            mrg = (gan / ing * 100.0) if ing > 0 else 0.0
            ventas_por_categoria.append(
                {
                    "categoria": str(rc["categoria"] or "Otros"),
                    "ingresos": ing,
                    "ganancia": gan,
                    "margen_pct": mrg,
                }
            )

    # Evolución diaria
    def _serie_dia(df_in: pd.DataFrame, col_val: str) -> pd.Series:
        if df_in is None or df_in.empty:
            return pd.Series(dtype=float)
        tmp = df_in.copy()
        tmp["_d"] = pd.to_datetime(tmp["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
        return tmp.groupby("_d")[col_val].sum()

    s_bol = pd.Series(dtype=int)
    if not act["df_ventas"].empty:
        tmp_v = act["df_ventas"].copy()
        tmp_v["_d"] = pd.to_datetime(tmp_v["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
        s_bol = tmp_v.groupby("_d")["id"].count()

    s_vb = _serie_dia(act["df_ventas"], "total")
    s_dev = _serie_dia(act["df_dev"], "monto_reembolso")
    s_gas = _serie_dia(act["df_gastos"], "monto")
    s_comp = _serie_dia(act["df_compras"], "costo_total")

    if not df_det.empty:
        tmp_d_c = df_det.copy()
        tmp_d_c["_d"] = pd.to_datetime(tmp_d_c["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
        tmp_d_c["_c"] = tmp_d_c["cantidad"].fillna(0) * tmp_d_c["costo_unitario"].fillna(0)
        s_costo = tmp_d_c.groupby("_d")["_c"].sum()
    else:
        s_costo = pd.Series(dtype=float)

    if not act["df_dev"].empty:
        tmp_dc = act["df_dev"].copy()
        tmp_dc["_d"] = pd.to_datetime(tmp_dc["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
        tmp_dc["_cd"] = tmp_dc["cantidad"].fillna(0) * tmp_dc["costo_prod"].fillna(0)
        s_cdev = tmp_dc.groupby("_d")["_cd"].sum()
    else:
        s_cdev = pd.Series(dtype=float)

    evolucion_diaria = []
    if tipo != "diario":
        cursor = fecha_ini
        while cursor <= fecha_fin:
            d_str = cursor.strftime("%Y-%m-%d")
            vb_d = float(s_vb.get(d_str, 0.0))
            dev_d = float(s_dev.get(d_str, 0.0))
            vn_d = vb_d - dev_d
            cst_d = max(float(s_costo.get(d_str, 0.0)) - float(s_cdev.get(d_str, 0.0)), 0.0)
            gas_d = float(s_gas.get(d_str, 0.0))
            util_d = (vn_d - cst_d) - gas_d
            evolucion_diaria.append(
                {
                    "fecha": d_str,
                    "fecha_corta": cursor.strftime("%d/%m"),
                    "boletas": int(s_bol.get(d_str, 0)),
                    "ventas_netas": vn_d,
                    "gastos": gas_d,
                    "utilidad_neta": util_d,
                    "compras": float(s_comp.get(d_str, 0.0)),
                }
            )
            cursor += timedelta(days=1)

    # Alertas adicionales: stock 0 total, faltantes, consultas de clientes, devoluciones
    df_agotados_tot = _query_df(
        engine,
        "SELECT COUNT(*) AS total FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' AND stock <= 0",
    )
    total_agotados_tienda = int(df_agotados_tot["total"].iloc[0]) if not df_agotados_tot.empty else 0

    df_faltantes = _query_df(
        engine,
        """
        SELECT nombre_producto, cantidad_sugerida, motivo, apuntado_por, prioridad
        FROM productos_faltantes
        WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY prioridad DESC, id DESC
        """,
        params_rango,
    )
    faltantes_periodo = [
        {
            "nombre": str(rf["nombre_producto"]),
            "cantidad_sugerida": str(rf["cantidad_sugerida"] or "").strip(),
            "motivo": str(rf["motivo"] or "").strip(),
            "apuntado_por": str(rf["apuntado_por"] or "").strip(),
            "prioridad": int(rf["prioridad"] or 3),
        }
        for _, rf in df_faltantes.iterrows()
    ]

    try:
        df_consultas = _query_df(
            engine,
            """
            SELECT producto_consultado, categoria, cantidad_preguntada, veces_preguntado
            FROM consultas_clientes
            WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
            ORDER BY veces_preguntado DESC, id DESC
            """,
            params_rango,
        )
        consultas_periodo = [
            {
                "producto": str(rq["producto_consultado"]),
                "categoria": str(rq["categoria"] or "Otros"),
                "cantidad_preguntada": str(rq["cantidad_preguntada"] or "").strip(),
                "veces": int(rq["veces_preguntado"] or 1),
            }
            for _, rq in df_consultas.iterrows()
        ]
    except Exception:
        consultas_periodo = []

    devoluciones_detalle = []
    if not act["df_dev"].empty:
        for _, rd in act["df_dev"].iterrows():
            devoluciones_detalle.append(
                {
                    "producto": str(rd["producto"] or "Producto"),
                    "cantidad": float(rd["cantidad"] or 0.0),
                    "monto_reembolso": float(rd["monto_reembolso"] or 0.0),
                    "motivo": str(rd["motivo"] or "").strip(),
                    "registrado_por": str(rd["registrado_por"] or "").strip(),
                }
            )

    ticket_promedio = (act["ventas_netas"] / act["n_boletas"]) if act["n_boletas"] > 0 else 0.0

    tiene_movimiento = bool(
        act["n_boletas"] > 0
        or act["gastos_totales"] > 0
        or act["compras_totales"] > 0
        or act["devoluciones_tot"] > 0
        or act["n_anuladas"] > 0
        or len(faltantes_periodo) > 0
        or len(consultas_periodo) > 0
    )

    kpis = {
        "n_boletas": act["n_boletas"],
        "n_anuladas": act["n_anuladas"],
        "ventas_brutas": act["ventas_brutas"],
        "devoluciones_tot": act["devoluciones_tot"],
        "ventas_netas": act["ventas_netas"],
        "costo_mercaderia": act["costo_mercaderia"],
        "ganancia_bruta": act["ganancia_bruta"],
        "margen_pct": act["margen_pct"],
        "gastos_totales": act["gastos_totales"],
        "utilidad_neta": act["utilidad_neta"],
        "flujo_caja": act["flujo_caja"],
        "compras_totales": act["compras_totales"],
        "v_efectivo": act["v_efectivo"],
        "v_yape": act["v_yape"],
        "g_efectivo": act["g_efectivo"],
        "g_yape": act["g_yape"],
        "balance_efectivo": act["balance_efectivo"],
        "balance_yape": act["balance_yape"],
        "ticket_promedio": ticket_promedio,
    }
    hist = _calcular_comparativa_historica(engine, tipo, fecha_ini)
    hist["delta_ventas_pct"] = _delta_pct(act["ventas_netas"], hist["ventas_netas_prom"]) if hist["n_periodos"] > 0 else None
    hist["delta_gastos_pct"] = _delta_pct(act["gastos_totales"], hist["gastos_totales_prom"]) if hist["n_periodos"] > 0 else None
    hist["delta_utilidad_pct"] = _delta_pct(act["utilidad_neta"], hist["utilidad_neta_prom"]) if hist["n_periodos"] > 0 else None

    mes_ant = _calcular_comparativa_mes_anterior(engine, tipo, fecha_ini)
    mes_ant["delta_ventas_pct"] = _delta_pct(act["ventas_netas"], mes_ant["ventas_netas_comp"]) if mes_ant["tiene_datos"] else None
    mes_ant["delta_gastos_pct"] = _delta_pct(act["gastos_totales"], mes_ant["gastos_comp"]) if mes_ant["tiene_datos"] else None
    mes_ant["delta_utilidad_pct"] = _delta_pct(act["utilidad_neta"], mes_ant["utilidad_neta_comp"]) if mes_ant["tiene_datos"] else None

    comparativa = {
        "ventas_netas_prev": prev["ventas_netas"],
        "gastos_totales_prev": prev["gastos_totales"],
        "utilidad_neta_prev": prev["utilidad_neta"],
        "n_boletas_prev": prev["n_boletas"],
        "delta_ventas_pct": _delta_pct(act["ventas_netas"], prev["ventas_netas"]),
        "delta_gastos_pct": _delta_pct(act["gastos_totales"], prev["gastos_totales"]),
        "delta_utilidad_pct": _delta_pct(act["utilidad_neta"], prev["utilidad_neta"]),
        "historico": hist,
        "mes_anterior": mes_ant,
    }

    return {
        "tipo": tipo,
        "fecha_ini": fecha_ini.strftime("%Y-%m-%d"),
        "fecha_fin": fecha_fin.strftime("%Y-%m-%d"),
        "etiqueta_periodo": etiqueta_periodo,
        "etiqueta_prev": etiqueta_prev,
        "generado_en": obtener_ahora_peru().strftime("%d/%m/%Y %H:%M"),
        "tiene_movimiento": tiene_movimiento,
        "kpis": kpis,
        "comparativa": comparativa,
        "gastos_por_tipo": gastos_por_tipo,
        "gastos_detalle": gastos_detalle,
        "compras_detalle": compras_detalle,
        "top_productos": top_productos,
        "ventas_por_categoria": ventas_por_categoria,
        "evolucion_diaria": evolucion_diaria,
        "alertas": {
            "agotados_vendidos_periodo": agotados_vendidos_periodo,
            "total_agotados_tienda": total_agotados_tienda,
            "faltantes_periodo": faltantes_periodo,
            "consultas_periodo": consultas_periodo,
            "devoluciones_detalle": devoluciones_detalle,
            "n_anuladas": act["n_anuladas"],
            "costos_subidos": costos_subidos,
        },
    }


def _fig_to_png_bytes(fig, plt_mod) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="#FFFFFF")
    plt_mod.close(fig)
    buf.seek(0)
    return buf.getvalue()


def generar_graficos_informe(datos: dict) -> dict:
    """Genera gráficos PNG nítidos únicamente cuando aportan visibilidad real."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return {}

    tipo = datos["tipo"]
    k = datos["kpis"]
    graficos = {}

    plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "sans-serif"]
    plt.rcParams["axes.edgecolor"] = "#CBD5E1"
    plt.rcParams["axes.linewidth"] = 0.8

    # 0. Comparativa: Actual vs Promedio Histórico vs Mes Anterior
    comp = datos.get("comparativa") or {}
    hist = comp.get("historico") or {}
    mes_ant = comp.get("mes_anterior") or {}
    series_comp = [("Actual", [k["ventas_netas"], k["gastos_totales"], k["utilidad_neta"]], "#D97742")]
    if hist.get("n_periodos", 0) > 0:
        series_comp.append(
            (
                f"Prom. histórico ({hist['n_periodos']})",
                [hist["ventas_netas_prom"], hist["gastos_totales_prom"], hist["utilidad_neta_prom"]],
                "#57534E",
            )
        )
    if mes_ant.get("tiene_datos"):
        series_comp.append(
            (
                mes_ant.get("etiqueta_base") or f"Mes anterior",
                [mes_ant["ventas_netas_comp"], mes_ant["gastos_comp"], mes_ant["utilidad_neta_comp"]],
                "#B45309",
            )
        )
    if len(series_comp) >= 2 and (k["ventas_netas"] > 0 or k["gastos_totales"] > 0 or mes_ant.get("tiene_datos")):
        cats_cmp = ["Ventas Netas", "Gastos", "Utilidad Neta"]
        n_s = len(series_comp)
        w = 0.72 / n_s
        x_base = [0, 1, 2]
        todos_vals = [v for _, vals, _ in series_comp for v in vals] + [0.0]
        y_max = max(todos_vals)
        y_min = min(todos_vals)
        rango_y = max(y_max - y_min, 1.0)

        fig, ax = plt.subplots(figsize=(7.4, 3.4))
        for idx_s, (lbl_s, vals_s, col_s) in enumerate(series_comp):
            offset = (idx_s - (n_s - 1) / 2.0) * w
            xs = [xi + offset for xi in x_base]
            bars = ax.bar(xs, vals_s, width=w * 0.92, color=col_s, label=lbl_s)
            for b, val in zip(bars, vals_s):
                va = "bottom" if val >= 0 else "top"
                dy = rango_y * 0.02 if val >= 0 else -rango_y * 0.02
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    val + dy,
                    f"S/{val:,.0f}",
                    ha="center",
                    va=va,
                    fontsize=7.5,
                    color="#0F172A",
                    fontweight="bold",
                )
        ax.axhline(0, color="#94A3B8", linewidth=0.8)
        ax.set_ylim(y_min - rango_y * 0.16, y_max + rango_y * 0.18)
        ax.set_xticks(x_base)
        ax.set_xticklabels(cats_cmp, fontsize=9.5, fontweight="bold")
        ax.set_title("Comparativa: Actual vs Promedio Histórico vs Mes Anterior", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        ax.set_ylabel("Soles (S/)", fontsize=9, color="#334155")
        ax.grid(axis="y", linestyle=":", alpha=0.5, color="#CBD5E1")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=7.8)
        fig.tight_layout()
        graficos["chart_comparativa"] = {
            "bytes": _fig_to_png_bytes(fig, plt),
            "titulo": "Comparativa vs Promedio Histórico y Mes Anterior",
        }

    # 1. Evolución diaria (semanal / mensual con >= 2 días de movimiento)
    evol = datos.get("evolucion_diaria") or []
    dias_con_mov = [d for d in evol if d["ventas_netas"] > 0 or d["gastos"] > 0]
    if tipo in ("semanal", "mensual") and len(dias_con_mov) >= 2:
        # En mensual, mostrar todos los días del mes pero espaciar etiquetas si son muchos
        fechas_lbl = [d["fecha_corta"] for d in evol]
        v_vals = [d["ventas_netas"] for d in evol]
        g_vals = [d["gastos"] for d in evol]
        u_vals = [d["utilidad_neta"] for d in evol]

        fig, ax = plt.subplots(figsize=(7.6, 3.6))
        x = list(range(len(fechas_lbl)))
        w = 0.38
        ax.bar([i - w / 2 for i in x], v_vals, width=w, color="#D97742", label="Ventas Netas (S/)")
        ax.bar([i + w / 2 for i in x], g_vals, width=w, color="#9A3412", label="Gastos (S/)")
        ax.plot(x, u_vals, color="#15803D", marker="o", markersize=3.5, linewidth=2, label="Utilidad Neta (S/)")
        ax.axhline(0, color="#94A3B8", linewidth=0.8, linestyle="--")

        if len(x) > 12:
            paso = 2 if len(x) <= 22 else 3
            ticks = [i for i in x if i % paso == 0 or i == len(x) - 1]
            ax.set_xticks(ticks)
            ax.set_xticklabels([fechas_lbl[i] for i in ticks], rotation=30, ha="right", fontsize=8)
        else:
            ax.set_xticks(x)
            ax.set_xticklabels(fechas_lbl, rotation=25 if len(x) > 7 else 0, ha="center" if len(x) <= 7 else "right", fontsize=8.5)

        ax.set_title("Evolución diaria: Ventas vs Gastos y Utilidad Neta", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        ax.set_ylabel("Soles (S/)", fontsize=9, color="#334155")
        ax.grid(axis="y", linestyle=":", alpha=0.5, color="#CBD5E1")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(loc="upper left", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=8)
        fig.tight_layout()
        graficos["chart_evolucion"] = {
            "bytes": _fig_to_png_bytes(fig, plt),
            "titulo": "Evolución diaria de Ventas, Gastos y Utilidad Neta",
        }

    # 2. Gastos por tipo / categoría
    g_tipos = datos.get("gastos_por_tipo") or []
    debe_graficar_gastos = (
        (tipo == "diario" and len(g_tipos) >= 2)
        or (tipo in ("semanal", "mensual") and len(g_tipos) >= 1 and k["gastos_totales"] > 0)
    )
    if debe_graficar_gastos:
        top_g = g_tipos[:8][::-1]
        cats = [g["categoria"][:26] for g in top_g]
        montos = [g["monto"] for g in top_g]
        alto = max(2.6, 0.45 * len(cats) + 1.1)
        fig, ax = plt.subplots(figsize=(7.2, alto))
        bars = ax.barh(cats, montos, color="#9A3412", height=0.6)
        max_m = max(montos) if montos else 1.0
        for b, val in zip(bars, montos):
            ax.text(
                b.get_width() + max_m * 0.02,
                b.get_y() + b.get_height() / 2,
                f"S/ {val:,.2f}",
                va="center",
                fontsize=8.5,
                color="#0F172A",
                fontweight="bold",
            )
        ax.set_xlim(0, max_m * 1.24)
        ax.set_title("Distribución de Gastos por Tipo", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        ax.set_xlabel("Soles (S/)", fontsize=9, color="#334155")
        ax.grid(axis="x", linestyle=":", alpha=0.5, color="#CBD5E1")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        fig.tight_layout()
        graficos["chart_gastos_cat"] = {
            "bytes": _fig_to_png_bytes(fig, plt),
            "titulo": "Distribución de Gastos por Tipo",
        }

    # 3. Ingresos vs Gastos por Medio de Pago (Efectivo vs Yape/Plin)
    if (k["ventas_netas"] > 0 or k["gastos_totales"] > 0) and (
        tipo in ("semanal", "mensual") or (k["v_efectivo"] > 0 and k["v_yape"] > 0)
    ):
        fig, ax = plt.subplots(figsize=(6.8, 3.0))
        metodos = ["Efectivo", "Yape / Plin"]
        ingresos = [k["v_efectivo"], k["v_yape"]]
        egresos = [k["g_efectivo"], k["g_yape"]]
        x = [0, 1]
        w = 0.32
        b1 = ax.bar([i - w / 2 for i in x], ingresos, width=w, color="#D97742", label="Ingresos (S/)")
        b2 = ax.bar([i + w / 2 for i in x], egresos, width=w, color="#9A3412", label="Gastos (S/)")
        max_v = max(ingresos + egresos + [1.0])
        for b in list(b1) + list(b2):
            h = b.get_height()
            ax.text(
                b.get_x() + b.get_width() / 2,
                h + max_v * 0.02,
                f"S/ {h:,.2f}",
                ha="center",
                va="bottom",
                fontsize=8.5,
                color="#0F172A",
            )
        ax.set_ylim(0, max_v * 1.2)
        ax.set_xticks(x)
        ax.set_xticklabels(metodos, fontsize=9.5, fontweight="bold")
        ax.set_title("Flujo por Medio de Pago (Ingresos vs Gastos)", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        ax.grid(axis="y", linestyle=":", alpha=0.5, color="#CBD5E1")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=8.5)
        fig.tight_layout()
        graficos["chart_medios_pago"] = {
            "bytes": _fig_to_png_bytes(fig, plt),
            "titulo": "Flujo por Medio de Pago",
        }

    # 4. Ventas y Ganancia por Categoría (mensual o semanal con >= 3 categorías)
    cats_v = datos.get("ventas_por_categoria") or []
    if (tipo == "mensual" and len(cats_v) >= 2) or (tipo == "semanal" and len(cats_v) >= 3):
        top_cv = cats_v[:8][::-1]
        nombres_c = [c["categoria"][:22] for c in top_cv]
        ing_c = [c["ingresos"] for c in top_cv]
        gan_c = [c["ganancia"] for c in top_cv]
        y = list(range(len(nombres_c)))
        h = 0.36
        fig, ax = plt.subplots(figsize=(7.4, max(2.8, 0.52 * len(nombres_c) + 1.1)))
        ax.barh([i + h / 2 for i in y], ing_c, height=h, color="#D97742", label="Ventas (S/)")
        ax.barh([i - h / 2 for i in y], gan_c, height=h, color="#15803D", label="Ganancia Bruta (S/)")
        ax.set_yticks(y)
        ax.set_yticklabels(nombres_c, fontsize=8.5)
        ax.set_title("Ventas y Ganancia Bruta por Categoría", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        ax.set_xlabel("Soles (S/)", fontsize=9, color="#334155")
        ax.grid(axis="x", linestyle=":", alpha=0.5, color="#CBD5E1")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(loc="lower right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=8)
        fig.tight_layout()
        graficos["chart_categorias"] = {
            "bytes": _fig_to_png_bytes(fig, plt),
            "titulo": "Rendimiento por Categoría",
        }

    # 5. Top productos vendidos (semanal / mensual con >= 3 productos)
    top_p = datos.get("top_productos") or []
    if tipo in ("semanal", "mensual") and len(top_p) >= 3:
        muestra = top_p[:8][::-1]
        noms = [p["producto"][:30] for p in muestra]
        vals = [p["ingresos"] for p in muestra]
        fig, ax = plt.subplots(figsize=(7.4, max(2.8, 0.45 * len(noms) + 1.1)))
        bars = ax.barh(noms, vals, color="#C2612E", height=0.6)
        max_p = max(vals) if vals else 1.0
        for b, p_item in zip(bars, muestra):
            ax.text(
                b.get_width() + max_p * 0.02,
                b.get_y() + b.get_height() / 2,
                f"S/ {p_item['ingresos']:,.2f} ({fmt_cant(p_item['cantidad'])})",
                va="center",
                fontsize=8,
                color="#0F172A",
            )
        ax.set_xlim(0, max_p * 1.32)
        ax.set_title("Top Productos por Ingresos", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        ax.set_xlabel("Ingresos (S/)", fontsize=9, color="#334155")
        ax.grid(axis="x", linestyle=":", alpha=0.5, color="#CBD5E1")
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        fig.tight_layout()
        graficos["chart_top_prods"] = {
            "bytes": _fig_to_png_bytes(fig, plt),
            "titulo": "Top Productos por Ingresos",
        }

    return graficos


def generar_analisis_ia_informe(
    datos: dict,
    api_key: str,
    modelo: str = "gemini-3.5-flash-lite",
) -> dict:
    """Genera análisis ejecutivo con Gemini en Nivel 2 con tolerancia total a fallos."""
    if not datos.get("tiene_movimiento"):
        return {
            "ok": True,
            "titular": "Sin movimientos registrados en este período.",
            "puntos_clave": [
                "No se registraron ventas, gastos ni compras de mercadería en las fechas evaluadas."
            ],
            "acciones_sugeridas": [
                "Si la tienda atendió normalmente, verifica que las operaciones se hayan guardado en la app."
            ],
            "error": "",
        }

    if not api_key or not str(api_key).strip():
        return {"ok": False, "titular": "", "puntos_clave": [], "acciones_sugeridas": [], "error": "Sin GEMINI_API_KEY"}

    try:
        from google import genai
        from google.genai import types

        k = datos["kpis"]
        comp = datos["comparativa"]
        al = datos["alertas"]

        resumen_compacto = {
            "tipo": datos["tipo"],
            "periodo": datos["etiqueta_periodo"],
            "comparado_con": datos["etiqueta_prev"],
            "kpis": {
                "boletas": k["n_boletas"],
                "anuladas": k["n_anuladas"],
                "ventas_netas": round(k["ventas_netas"], 2),
                "devoluciones": round(k["devoluciones_tot"], 2),
                "costo_mercaderia": round(k["costo_mercaderia"], 2),
                "ganancia_bruta": round(k["ganancia_bruta"], 2),
                "margen_pct": round(k["margen_pct"], 1),
                "gastos_totales": round(k["gastos_totales"], 2),
                "utilidad_neta": round(k["utilidad_neta"], 2),
                "efectivo_ingresos": round(k["v_efectivo"], 2),
                "efectivo_gastos": round(k["g_efectivo"], 2),
                "yape_ingresos": round(k["v_yape"], 2),
                "yape_gastos": round(k["g_yape"], 2),
                "compras_reposicion": round(k["compras_totales"], 2),
                "ticket_promedio": round(k["ticket_promedio"], 2),
            },
            "comparativa_anterior": {
                "ventas_netas_prev": round(comp["ventas_netas_prev"], 2),
                "delta_ventas_pct": round(comp["delta_ventas_pct"], 1) if comp["delta_ventas_pct"] is not None else None,
                "gastos_prev": round(comp["gastos_totales_prev"], 2),
                "delta_gastos_pct": round(comp["delta_gastos_pct"], 1) if comp["delta_gastos_pct"] is not None else None,
                "utilidad_prev": round(comp["utilidad_neta_prev"], 2),
            },
            "comparativa_historica": {
                "periodos_activos": comp["historico"]["n_periodos"],
                "unidad": comp["historico"]["unidad_etiqueta"],
                "ventas_netas_prom": round(comp["historico"]["ventas_netas_prom"], 2),
                "gastos_prom": round(comp["historico"]["gastos_totales_prom"], 2),
                "utilidad_prom": round(comp["historico"]["utilidad_neta_prom"], 2),
                "delta_ventas_pct": round(comp["historico"]["delta_ventas_pct"], 1) if comp["historico"]["delta_ventas_pct"] is not None else None,
                "delta_utilidad_pct": round(comp["historico"]["delta_utilidad_pct"], 1) if comp["historico"]["delta_utilidad_pct"] is not None else None,
            },
            "comparativa_mes_anterior": {
                "mes": comp["mes_anterior"]["etiqueta_mes"],
                "base_comparable": comp["mes_anterior"]["etiqueta_base"],
                "tiene_datos": comp["mes_anterior"]["tiene_datos"],
                "ventas_totales_mes": round(comp["mes_anterior"]["ventas_netas_tot"], 2),
                "gastos_totales_mes": round(comp["mes_anterior"]["gastos_tot"], 2),
                "utilidad_total_mes": round(comp["mes_anterior"]["utilidad_neta_tot"], 2),
                "ventas_comparable": round(comp["mes_anterior"]["ventas_netas_comp"], 2),
                "gastos_comparable": round(comp["mes_anterior"]["gastos_comp"], 2),
                "utilidad_comparable": round(comp["mes_anterior"]["utilidad_neta_comp"], 2),
                "delta_ventas_pct": round(comp["mes_anterior"]["delta_ventas_pct"], 1) if comp["mes_anterior"]["delta_ventas_pct"] is not None else None,
                "delta_utilidad_pct": round(comp["mes_anterior"]["delta_utilidad_pct"], 1) if comp["mes_anterior"]["delta_utilidad_pct"] is not None else None,
            },
            "gastos_por_tipo": datos["gastos_por_tipo"][:8],
            "compras_reposicion_detalle": datos["compras_detalle"][:10],
            "top_productos": datos["top_productos"][:8],
            "ventas_por_categoria": datos["ventas_por_categoria"][:8],
            "alertas": {
                "agotados_vendidos_hoy": al["agotados_vendidos_periodo"][:8],
                "total_agotados_tienda": al["total_agotados_tienda"],
                "faltantes_anotados": al["faltantes_periodo"][:8],
                "consultas_no_hay": al["consultas_periodo"][:8],
                "costos_subidos": al["costos_subidos"][:8],
                "devoluciones": al["devoluciones_detalle"][:5],
            },
        }

        guia_tipo = {
            "diario": "Evalúa el cierre de hoy frente al promedio histórico diario y frente al mes anterior (además del balance Efectivo vs Yape, gastos, compras y reposición).",
            "semanal": "Evalúa la semana frente al promedio histórico semanal, frente al mes anterior y frente a la semana previa (tendencias, gastos, compras y reposiciones).",
            "mensual": "Haz un diagnóstico ejecutivo mensual frente al promedio histórico mensual y frente al mes anterior completo (rentabilidad, categorías clave, gastos y estrategia).",
        }.get(datos["tipo"], "Analiza el desempeño financiero y operativo del período.")

        prompt = f"""Eres el asesor financiero y operativo de una ferretería en Perú (moneda: Soles S/).
Redacta un análisis claro, directo y accionable para el dueño basado ÚNICAMENTE en estas cifras reales.
Enfoque del reporte ({datos['tipo']}): {guia_tipo}
Incluye explícitamente cómo estuvo el período frente al **promedio histórico** y frente al **mes anterior** cuando existan datos.

DATOS EXACTOS DEL PERÍODO:
{json.dumps(resumen_compacto, ensure_ascii=False)}

Devuelve SOLO un JSON válido con esta estructura exacta:
{{
  "titular": "Una oración ejecutiva resumiendo el resultado del período con cifras clave.",
  "puntos_clave": [
    "3 a 5 viñetas concretas citando montos/porcentajes exactos (ventas vs gastos, medio de pago, compras o variaciones)."
  ],
  "acciones_sugeridas": [
    "2 a 3 acciones prácticas concretas para el dueño (reposición, ajuste de precio si subió costo, control de gasto o producto sin stock)."
  ]
}}
No inventes cifras ni menciones alquileres o sueldos que no estén en los datos."""

        client = genai.Client(api_key=str(api_key).strip())
        response = _llamar_gemini_con_fallback(
            client,
            modelo,
            prompt,
            types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
        raw_text = (response.text or "").strip()
        if raw_text.startswith("```"):
            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
            raw_text = re.sub(r"\s*```$", "", raw_text)
        data = json.loads(raw_text)

        titular = str(data.get("titular", "") or "").strip()
        puntos = [str(p).strip() for p in (data.get("puntos_clave") or []) if str(p).strip()]
        acciones = [str(a).strip() for a in (data.get("acciones_sugeridas") or []) if str(a).strip()]
        if not titular and not puntos:
            return {"ok": False, "titular": "", "puntos_clave": [], "acciones_sugeridas": [], "error": "Respuesta vacía de Gemini"}

        return {
            "ok": True,
            "titular": titular,
            "puntos_clave": puntos,
            "acciones_sugeridas": acciones,
            "error": "",
        }
    except Exception as exc:
        return {"ok": False, "titular": "", "puntos_clave": [], "acciones_sugeridas": [], "error": str(exc)}


def _esc(texto) -> str:
    return html_lib.escape(str(texto or ""))


def _fmt_delta_html(delta_pct: float | None, inverso: bool = False) -> str:
    if delta_pct is None:
        return ""
    positivo_bueno = (delta_pct <= 0) if inverso else (delta_pct >= 0)
    color = "#059669" if positivo_bueno else "#DC2626"
    flecha = "▲" if delta_pct >= 0 else "▼"
    return f'<span style="color:{color};font-weight:600;font-size:11px;">{flecha} {abs(delta_pct):.1f}% vs anterior</span>'


def renderizar_html_informe(
    datos: dict,
    analisis_ia: dict,
    graficos: dict,
    modo_cid: bool = True,
    tiene_pdf: bool = False,
) -> tuple[str, str, str]:
    """Construye asunto, HTML responsive con estilos inline y versión de texto plano."""
    tipo = datos["tipo"]
    k = datos["kpis"]
    comp = datos["comparativa"]
    al = datos["alertas"]

    titulo_map = {
        "diario": "Informe Diario de Cierre",
        "semanal": "Resumen y Análisis Semanal",
        "mensual": "Resumen y Análisis Mensual",
    }
    prefijo_asunto = {
        "diario": "Informe Diario",
        "semanal": "Resumen Semanal",
        "mensual": "Resumen Mensual",
    }
    titulo_doc = titulo_map.get(tipo, "Informe Ferretería")
    asunto = (
        f"[Ferretería] {prefijo_asunto.get(tipo, 'Informe')}: {datos['etiqueta_periodo']} "
        f"| Ventas {fmt_soles(k['ventas_netas'])} | Utilidad {fmt_soles(k['utilidad_neta'])}"
    )

    # Bloques HTML
    def _card_kpi(label: str, val: str, sub: str = "", borde: str = "#E2E8F0") -> str:
        return (
            f'<td style="width:50%;padding:6px;vertical-align:top;">'
            f'<div style="background:#FFFFFF;border:1px solid {borde};border-radius:8px;padding:10px 12px;">'
            f'<div style="font-size:11px;color:#64748B;text-transform:uppercase;letter-spacing:0.4px;">{_esc(label)}</div>'
            f'<div style="font-size:19px;font-weight:700;color:#0F172A;margin-top:2px;">{_esc(val)}</div>'
            f'<div style="font-size:12px;color:#475569;margin-top:2px;">{sub}</div>'
            f'</div></td>'
        )

    sub_ventas = f"{k['n_boletas']} boletas · Ticket prom. {fmt_soles(k['ticket_promedio'])}"
    d_ventas = _fmt_delta_html(comp["delta_ventas_pct"])
    if d_ventas:
        sub_ventas += f"<br>{d_ventas}"

    sub_gan = f"Margen {k['margen_pct']:.1f}% · Costo merc. {fmt_soles(k['costo_mercaderia'])}"
    if k["devoluciones_tot"] > 0:
        sub_gan += f"<br>Devoluciones: {fmt_soles(k['devoluciones_tot'])}"

    sub_gastos = f"Efectivo {fmt_soles(k['g_efectivo'])} · Yape {fmt_soles(k['g_yape'])}"
    d_gastos = _fmt_delta_html(comp["delta_gastos_pct"], inverso=True)
    if d_gastos:
        sub_gastos += f"<br>{d_gastos}"

    sub_util = f"Flujo caja (s/compras): {fmt_soles(k['flujo_caja'])}"
    d_util = _fmt_delta_html(comp["delta_utilidad_pct"])
    if d_util:
        sub_util += f"<br>{d_util}"

    color_util_borde = "#10B981" if k["utilidad_neta"] >= 0 else "#EF4444"

    # Tabla Comparativa: Actual vs Promedio Histórico vs Mes Anterior
    hist = comp.get("historico") or {}
    mes_ant = comp.get("mes_anterior") or {}

    def _celda_comp(val_txt: str, delta: float | None, inverso: bool = False, disponible: bool = True) -> str:
        if not disponible:
            return '<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12px;color:#94A3B8;text-align:right;">Sin datos previos</td>'
        d_html = _fmt_delta_html(delta, inverso=inverso).replace(" vs anterior", "")
        return (
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;color:#0F172A;text-align:right;white-space:nowrap;">'
            f'<strong>{_esc(val_txt)}</strong>'
            f'{f"<br>{d_html}" if d_html else ""}</td>'
        )

    th_cmp = 'style="text-align:left;padding:8px;background:#EFEAE2;color:#1C1917;font-size:11.5px;border-bottom:1px solid #D6CCC2;"'
    th_cmp_r = 'style="text-align:right;padding:8px;background:#EFEAE2;color:#1C1917;font-size:11.5px;border-bottom:1px solid #D6CCC2;"'
    td_cmp = 'style="padding:7px 8px;border-bottom:1px solid #E5DDD3;font-size:12.5px;color:#1C1917;"'

    h_disp = hist.get("n_periodos", 0) > 0
    m_disp = bool(mes_ant.get("tiene_datos"))
    hdr_hist = f"Prom. Histórico ({hist.get('n_periodos', 0)} {hist.get('unidad_etiqueta', 'períodos')})" if h_disp else "Prom. Histórico"
    hdr_mes = mes_ant.get("etiqueta_base") or f"Mes Anterior ({mes_ant.get('etiqueta_mes', '')})"

    d_bol_h = _delta_pct(float(k["n_boletas"]), hist.get("boletas_prom", 0.0)) if h_disp else None
    d_bol_m = _delta_pct(float(k["n_boletas"]), mes_ant.get("boletas_comp", 0.0)) if m_disp else None

    nota_mes_tot = (
        f'<div style="font-size:11.5px;color:#475569;margin-top:5px;">'
        f'📅 Referencia total de <strong>{_esc(mes_ant["etiqueta_mes"])}</strong> ({mes_ant["dias_activos"]} días activos): '
        f'Ventas <strong>{fmt_soles(mes_ant["ventas_netas_tot"])}</strong> · '
        f'Gastos <strong>{fmt_soles(mes_ant["gastos_tot"])}</strong> · '
        f'Utilidad <strong>{fmt_soles(mes_ant["utilidad_neta_tot"])}</strong> · '
        f'{mes_ant["n_boletas_tot"]} boletas.</div>'
        if m_disp
        else ""
    )
    comparativa_html = f"""
      <h3 style="font-size:15px;color:#1C1917;border-bottom:2px solid #E5DDD3;padding-bottom:4px;margin-top:18px;">Comparativa: Actual vs Promedio Histórico vs Mes Anterior</h3>
      <table style="width:100%;border-collapse:collapse;background:#FFFFFF;border:1px solid #E5DDD3;border-radius:8px;">
        <thead>
          <tr>
            <th {th_cmp}>Indicador</th>
            <th {th_cmp_r}>Período Actual</th>
            <th {th_cmp_r}>{_esc(hdr_hist)}</th>
            <th {th_cmp_r}>{_esc(hdr_mes)}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td {td_cmp}><strong>Ventas Netas</strong></td>
            <td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;text-align:right;"><strong>{fmt_soles(k['ventas_netas'])}</strong></td>
            {_celda_comp(fmt_soles(hist.get('ventas_netas_prom', 0)), hist.get('delta_ventas_pct'), False, h_disp)}
            {_celda_comp(fmt_soles(mes_ant.get('ventas_netas_comp', 0)), mes_ant.get('delta_ventas_pct'), False, m_disp)}
          </tr>
          <tr>
            <td {td_cmp}><strong>Gastos Operativos</strong></td>
            <td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;text-align:right;"><strong>{fmt_soles(k['gastos_totales'])}</strong></td>
            {_celda_comp(fmt_soles(hist.get('gastos_totales_prom', 0)), hist.get('delta_gastos_pct'), True, h_disp)}
            {_celda_comp(fmt_soles(mes_ant.get('gastos_comp', 0)), mes_ant.get('delta_gastos_pct'), True, m_disp)}
          </tr>
          <tr>
            <td {td_cmp}><strong>Utilidad Neta Real</strong></td>
            <td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;text-align:right;"><strong>{fmt_soles(k['utilidad_neta'])}</strong></td>
            {_celda_comp(fmt_soles(hist.get('utilidad_neta_prom', 0)), hist.get('delta_utilidad_pct'), False, h_disp)}
            {_celda_comp(fmt_soles(mes_ant.get('utilidad_neta_comp', 0)), mes_ant.get('delta_utilidad_pct'), False, m_disp)}
          </tr>
          <tr>
            <td {td_cmp}><strong>Boletas Emitidas</strong></td>
            <td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;text-align:right;"><strong>{k['n_boletas']}</strong></td>
            {_celda_comp(f"{hist.get('boletas_prom', 0):.1f}", d_bol_h, False, h_disp)}
            {_celda_comp(f"{mes_ant.get('boletas_comp', 0):.1f}" if tipo != "mensual" else f"{mes_ant.get('n_boletas_tot', 0)}", d_bol_m, False, m_disp)}
          </tr>
        </tbody>
      </table>
      {nota_mes_tot}
    """

    # Bloque IA
    ia_html = ""
    if analisis_ia and analisis_ia.get("ok"):
        pts_li = "".join(f'<li style="margin:4px 0;">{_esc(p)}</li>' for p in analisis_ia.get("puntos_clave", []))
        acc_li = "".join(f'<li style="margin:4px 0;">{_esc(a)}</li>' for a in analisis_ia.get("acciones_sugeridas", []))
        ia_html = f"""
        <div style="background:#FFF7ED;border:1px solid #FDBA8C;border-left:4px solid #D97742;border-radius:8px;padding:14px 16px;margin:16px 0;">
          <div style="font-size:14px;font-weight:700;color:#9A3412;margin-bottom:6px;">Análisis Inteligente (Gemini)</div>
          <div style="font-size:13.5px;font-weight:600;color:#1C1917;margin-bottom:8px;">{_esc(analisis_ia.get('titular', ''))}</div>
          {f'<div style="font-size:12.5px;color:#292524;"><strong>Hallazgos clave:</strong><ul style="margin:4px 0 8px 18px;padding:0;">{pts_li}</ul></div>' if pts_li else ''}
          {f'<div style="font-size:12.5px;color:#292524;"><strong>Acciones recomendadas:</strong><ul style="margin:4px 0 0 18px;padding:0;">{acc_li}</ul></div>' if acc_li else ''}
        </div>
        """

    # Bloque Gráficos
    graficos_html = ""
    if graficos:
        imgs = []
        for cid, g_info in graficos.items():
            if modo_cid:
                src = f"cid:{cid}"
            else:
                b64 = base64.b64encode(g_info["bytes"]).decode("ascii")
                src = f"data:image/png;base64,{b64}"
            imgs.append(
                f'<div style="margin:12px 0;text-align:center;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:8px;padding:10px;">'
                f'<img src="{src}" alt="{_esc(g_info["titulo"])}" style="max-width:100%;height:auto;border-radius:4px;">'
                f'</div>'
            )
        graficos_html = (
            '<h3 style="font-size:15px;color:#0F172A;border-bottom:2px solid #E2E8F0;padding-bottom:4px;margin-top:20px;">📊 Gráficos del Período</h3>'
            + "".join(imgs)
        )

    # Tabla Gastos por Tipo + Detalle
    th_style = 'style="text-align:left;padding:8px;background:#F1F5F9;color:#334155;font-size:12px;border-bottom:1px solid #CBD5E1;"'
    th_r_style = 'style="text-align:right;padding:8px;background:#F1F5F9;color:#334155;font-size:12px;border-bottom:1px solid #CBD5E1;"'
    td_style = 'style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;color:#0F172A;"'
    td_r_style = 'style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-size:12.5px;color:#0F172A;text-align:right;white-space:nowrap;"'

    if datos["gastos_por_tipo"]:
        filas_gt = "".join(
            f"<tr><td {td_style}>{_esc(g['categoria'])}</td>"
            f"<td {td_r_style}>{g['n']}</td>"
            f"<td {td_r_style}><strong>{fmt_soles(g['monto'])}</strong></td>"
            f"<td {td_r_style}>{g['pct']:.1f}%</td></tr>"
            for g in datos["gastos_por_tipo"]
        )
        tabla_gt = (
            f'<table style="width:100%;border-collapse:collapse;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:8px;">'
            f'<thead><tr><th {th_style}>Tipo de Gasto</th><th {th_r_style}>Cant.</th><th {th_r_style}>Total</th><th {th_r_style}>%</th></tr></thead>'
            f'<tbody>{filas_gt}</tbody></table>'
        )
        limite_det_g = 25 if tipo == "diario" else 15
        filas_gd = "".join(
            f"<tr><td {td_style}>{_esc(g['fecha_hora'][5:16])}</td>"
            f"<td {td_style}>{_esc(g['categoria'])}</td>"
            f"<td {td_style}>{_esc(g['metodo_pago'])}</td>"
            f"<td {td_style}>{_esc((g['registrado_por'] + ' · ' if g['registrado_por'] else '') + (g['anotacion'] or '—'))}</td>"
            f"<td {td_r_style}>{fmt_soles(g['monto'])}</td></tr>"
            for g in datos["gastos_detalle"][:limite_det_g]
        )
        nota_g = (
            f'<div style="font-size:11.5px;color:#64748B;margin-top:4px;">Mostrando los {limite_det_g} gastos más recientes de {len(datos["gastos_detalle"])}.</div>'
            if len(datos["gastos_detalle"]) > limite_det_g
            else ""
        )
        tabla_gd = (
            f'<table style="width:100%;border-collapse:collapse;background:#FFFFFF;border:1px solid #E2E8F0;margin-top:8px;">'
            f'<thead><tr><th {th_style}>Fecha/Hora</th><th {th_style}>Tipo</th><th {th_style}>Pago</th><th {th_style}>Detalle</th><th {th_r_style}>Monto</th></tr></thead>'
            f'<tbody>{filas_gd}</tbody></table>{nota_g}'
        )
    else:
        tabla_gt = '<p style="font-size:13px;color:#64748B;">No se registraron gastos en este período.</p>'
        tabla_gd = ""

    # Tabla Compras / Reposiciones
    if datos["compras_detalle"]:
        filas_comp = []
        for c in datos["compras_detalle"][:25]:
            badge = ""
            if c["es_nuevo"]:
                badge = ' <span style="background:#DBEAFE;color:#1D4ED8;font-size:10px;padding:1px 5px;border-radius:4px;">Nuevo</span>'
            elif c["subio_costo"]:
                badge = f' <span style="background:#FEE2E2;color:#B91C1C;font-size:10px;padding:1px 5px;border-radius:4px;">Subió de {fmt_soles(c["precio_compra_anterior"])}</span>'
            filas_comp.append(
                f"<tr><td {td_style}>{_esc(c['fecha_hora'][5:16])}</td>"
                f"<td {td_style}>{_esc(c['producto'])}{badge}</td>"
                f"<td {td_r_style}>{fmt_cant(c['cantidad'])} {_esc(c['unidad'])}</td>"
                f"<td {td_r_style}>{fmt_soles(c['precio_compra_nuevo'])}</td>"
                f"<td {td_r_style}><strong>{fmt_soles(c['costo_total'])}</strong></td></tr>"
            )
        tabla_comp = (
            f'<table style="width:100%;border-collapse:collapse;background:#FFFFFF;border:1px solid #E2E8F0;">'
            f'<thead><tr><th {th_style}>Fecha</th><th {th_style}>Producto Comprado</th><th {th_r_style}>Cant.</th><th {th_r_style}>Costo Unit.</th><th {th_r_style}>Total</th></tr></thead>'
            f'<tbody>{"".join(filas_comp)}</tbody></table>'
        )
    else:
        tabla_comp = '<p style="font-size:13px;color:#64748B;">No se registraron compras/reposiciones de mercadería en este período.</p>'

    # Tabla Top Productos Vendidos
    if datos["top_productos"]:
        filas_tp = "".join(
            f"<tr><td {td_style}>{_esc(p['producto'])}</td>"
            f"<td {td_r_style}>{fmt_cant(p['cantidad'])} {_esc(p['unidad'])}</td>"
            f"<td {td_r_style}><strong>{fmt_soles(p['ingresos'])}</strong></td>"
            f"<td {td_r_style}>{p['margen_pct']:.1f}%</td></tr>"
            for p in datos["top_productos"]
        )
        tabla_tp = (
            f'<table style="width:100%;border-collapse:collapse;background:#FFFFFF;border:1px solid #E2E8F0;">'
            f'<thead><tr><th {th_style}>Producto Más Vendido</th><th {th_r_style}>Unidades</th><th {th_r_style}>Ingresos</th><th {th_r_style}>Margen</th></tr></thead>'
            f'<tbody>{filas_tp}</tbody></table>'
        )
    else:
        tabla_tp = '<p style="font-size:13px;color:#64748B;">Sin ventas registradas en este período.</p>'

    # Detalles importantes y alertas
    items_alerta = []
    if al["agotados_vendidos_periodo"]:
        noms = ", ".join(f"{x['producto']} (vend. {fmt_cant(x['vendido'])})" for x in al["agotados_vendidos_periodo"][:8])
        items_alerta.append(f"<li><strong>🔴 Se quedaron en Stock 0 tras venderse:</strong> {_esc(noms)}</li>")
    items_alerta.append(f"<li><strong>📦 Total de productos activos con Stock 0 en tienda:</strong> {al['total_agotados_tienda']}</li>")
    if al["costos_subidos"]:
        noms_cs = ", ".join(
            f"{c['producto']} ({fmt_soles(c['precio_compra_anterior'])} → {fmt_soles(c['precio_compra_nuevo'])})"
            for c in al["costos_subidos"][:6]
        )
        items_alerta.append(f"<li><strong>🔺 Compras con subida de costo:</strong> {_esc(noms_cs)}</li>")
    if al["faltantes_periodo"]:
        noms_f = ", ".join(f"{f['nombre']} (Prio {f['prioridad']})" for f in al["faltantes_periodo"][:8])
        items_alerta.append(f"<li><strong>📝 Faltantes anotados ({len(al['faltantes_periodo'])}):</strong> {_esc(noms_f)}</li>")
    if al["consultas_periodo"]:
        noms_q = ", ".join(f"{q['producto']} (x{q['veces']})" for q in al["consultas_periodo"][:8])
        items_alerta.append(f"<li><strong>🗣️ Preguntaron y no hubo ({len(al['consultas_periodo'])}):</strong> {_esc(noms_q)}</li>")
    if al["devoluciones_detalle"]:
        tot_d = fmt_soles(k["devoluciones_tot"])
        items_alerta.append(f"<li><strong>🔄 Devoluciones ({len(al['devoluciones_detalle'])}):</strong> {tot_d}</li>")
    if al["n_anuladas"] > 0:
        items_alerta.append(f"<li><strong>🚫 Boletas anuladas:</strong> {al['n_anuladas']}</li>")

    alertas_html = (
        '<div style="background:#FFFBEB;border:1px solid #FDE68A;border-left:4px solid #D97706;border-radius:8px;padding:12px 16px;margin-top:16px;">'
        '<div style="font-size:14px;font-weight:700;color:#92400E;margin-bottom:6px;">⚠️ Detalles Importantes y Alertas</div>'
        f'<ul style="margin:4px 0 0 18px;padding:0;font-size:12.5px;color:#451A03;">{"".join(items_alerta)}</ul>'
        '</div>'
    )

    aviso_pdf_html = (
        '<div style="font-size:12px;color:#FDBA8C;margin-top:4px;">Informe completo adjunto en formato PDF.</div>'
        if tiene_pdf
        else ""
    )

    html_body = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:16px;background:#F3EFEA;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#1C1917;">
  <div style="max-width:680px;margin:0 auto;background:#FAF7F2;border-radius:12px;overflow:hidden;border:1px solid #E5DDD3;">
    <div style="background:linear-gradient(135deg,#1C1917,#292421);border-bottom:3px solid #D97742;color:#F5F0EB;padding:18px 22px;">
      <div style="font-size:19px;font-weight:700;">{_esc(titulo_doc)}</div>
      <div style="font-size:13.5px;color:#D6CCC2;margin-top:4px;">{_esc(datos['etiqueta_periodo'])} · Generado {_esc(datos['generado_en'])} (Hora Perú)</div>
      {aviso_pdf_html}
    </div>

    <div style="padding:18px 20px;">
      <table style="width:100%;border-collapse:collapse;">
        <tr>
          {_card_kpi("Ventas Netas", fmt_soles(k['ventas_netas']), sub_ventas, "#D97742")}
          {_card_kpi("Ganancia Bruta", fmt_soles(k['ganancia_bruta']), sub_gan, "#E5DDD3")}
        </tr>
        <tr>
          {_card_kpi("Gastos Operativos", fmt_soles(k['gastos_totales']), sub_gastos, "#B45309")}
          {_card_kpi("Utilidad Neta Real", fmt_soles(k['utilidad_neta']), sub_util, color_util_borde)}
        </tr>
        <tr>
          {_card_kpi("Balance Efectivo", fmt_soles(k['balance_efectivo']), f"Ingresos {fmt_soles(k['v_efectivo'])} · Gastos {fmt_soles(k['g_efectivo'])}", "#E5DDD3")}
          {_card_kpi("Balance Yape / Plin", fmt_soles(k['balance_yape']), f"Ingresos {fmt_soles(k['v_yape'])} · Gastos {fmt_soles(k['g_yape'])}", "#E5DDD3")}
        </tr>
      </table>

      <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:8px;padding:10px 14px;margin-top:8px;font-size:13px;color:#334155;">
        📦 <strong>Inversión en Compras / Reposición de Mercadería:</strong> {fmt_soles(k['compras_totales'])}
        <span style="color:#64748B;font-size:12px;">({len(datos['compras_detalle'])} registros; entra como inventario y no se resta como gasto operativo)</span>
      </div>

      {comparativa_html}
      {ia_html}
      {graficos_html}

      <h3 style="font-size:15px;color:#0F172A;border-bottom:2px solid #E2E8F0;padding-bottom:4px;margin-top:20px;">💸 Gastos por Tipo y Detalle</h3>
      {tabla_gt}
      {tabla_gd}

      <h3 style="font-size:15px;color:#0F172A;border-bottom:2px solid #E2E8F0;padding-bottom:4px;margin-top:20px;">📦 Compras / Mercadería Ingresada</h3>
      {tabla_comp}

      <h3 style="font-size:15px;color:#0F172A;border-bottom:2px solid #E2E8F0;padding-bottom:4px;margin-top:20px;">🏆 Productos Más Vendidos</h3>
      {tabla_tp}

      {alertas_html}

      <div style="text-align:center;font-size:11.5px;color:#94A3B8;margin-top:20px;">
        Reporte automático generado para tu Ferretería · Rango SQL: {_esc(datos['fecha_ini'])} a {_esc(datos['fecha_fin'])}
      </div>
    </div>
  </div>
</body>
</html>"""

    # Texto plano de respaldo
    lineas_txt = [
        f"{titulo_doc} — {datos['etiqueta_periodo']}",
        f"Ventas Netas: {fmt_soles(k['ventas_netas'])} ({k['n_boletas']} boletas | Efectivo {fmt_soles(k['v_efectivo'])} | Yape {fmt_soles(k['v_yape'])})",
        f"Ganancia Bruta: {fmt_soles(k['ganancia_bruta'])} ({k['margen_pct']:.1f}%)",
        f"Gastos Operativos: {fmt_soles(k['gastos_totales'])}",
        f"Utilidad Neta Real: {fmt_soles(k['utilidad_neta'])}",
        f"Compras / Reposición: {fmt_soles(k['compras_totales'])} ({len(datos['compras_detalle'])} ítems)",
    ]
    if h_disp:
        lineas_txt.append(
            f"Prom. Histórico ({hist['n_periodos']} {hist['unidad_etiqueta']}): "
            f"Ventas {fmt_soles(hist['ventas_netas_prom'])} | Gastos {fmt_soles(hist['gastos_totales_prom'])} | Utilidad {fmt_soles(hist['utilidad_neta_prom'])}"
        )
    if m_disp:
        lineas_txt.append(
            f"Mes Anterior ({mes_ant['etiqueta_base']}): "
            f"Ventas {fmt_soles(mes_ant['ventas_netas_comp'])} | Gastos {fmt_soles(mes_ant['gastos_comp'])} | Utilidad {fmt_soles(mes_ant['utilidad_neta_comp'])} "
            f"(Total mes: Ventas {fmt_soles(mes_ant['ventas_netas_tot'])}, Utilidad {fmt_soles(mes_ant['utilidad_neta_tot'])})"
        )
    if analisis_ia and analisis_ia.get("ok"):
        lineas_txt.append("")
        lineas_txt.append(f"Análisis IA: {analisis_ia.get('titular', '')}")
        for p in analisis_ia.get("puntos_clave", []):
            lineas_txt.append(f"- {p}")
    if datos["gastos_por_tipo"]:
        lineas_txt.append("")
        lineas_txt.append("Gastos por tipo:")
        for g in datos["gastos_por_tipo"]:
            lineas_txt.append(f"- {g['categoria']}: {fmt_soles(g['monto'])} ({g['n']})")
    if datos["compras_detalle"]:
        lineas_txt.append("")
        lineas_txt.append("Compras registradas:")
        for c in datos["compras_detalle"][:15]:
            lineas_txt.append(f"- {c['producto']} x{fmt_cant(c['cantidad'])}: {fmt_soles(c['costo_total'])}")

    return asunto, html_body, "\n".join(lineas_txt)


def _limpiar_texto_pdf(texto) -> str:
    """Elimina emojis y selectores fuera del plano BMP para evitar cuadros negros en PDF."""
    s = str(texto or "")
    out = []
    for ch in s:
        cp = ord(ch)
        if cp in (0xFE0E, 0xFE0F, 0x200D):
            continue
        if cp > 0xFFFF or (0x2600 <= cp <= 0x27BF):
            continue
        out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _registrar_fuentes_pdf() -> tuple[str, str]:
    """Registra una fuente Unicode (DejaVuSans o Arial) si existe en el sistema."""
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidatos = []
    try:
        import matplotlib

        ttf_dir = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        candidatos.append((ttf_dir / "DejaVuSans.ttf", ttf_dir / "DejaVuSans-Bold.ttf", "DejaVuPDF"))
    except Exception:
        pass
    candidatos.extend(
        [
            (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), "DejaVuPDF"),
            (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf"), "ArialPDF"),
        ]
    )
    for reg_p, bold_p, fam in candidatos:
        if reg_p.exists() and bold_p.exists():
            try:
                if fam not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(fam, str(reg_p)))
                    pdfmetrics.registerFont(TTFont(f"{fam}-Bold", str(bold_p)))
                return fam, f"{fam}-Bold"
            except Exception:
                continue
    return "Helvetica", "Helvetica-Bold"


def _fmt_delta_pdf(delta_pct: float | None) -> str:
    if delta_pct is None:
        return ""
    signo = "+" if delta_pct >= 0 else "-"
    return f" ({signo}{abs(delta_pct):.1f}%)"


def generar_pdf_informe(
    datos: dict,
    analisis_ia: dict,
    graficos: dict,
) -> tuple[str | None, bytes | None]:
    """Genera el informe completo en formato PDF A4 con tablas, comparativas, IA y gráficos."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image as RLImage, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except Exception:
        return None, None

    tipo = datos["tipo"]
    k = datos["kpis"]
    comp = datos["comparativa"]
    hist = comp.get("historico") or {}
    mes_ant = comp.get("mes_anterior") or {}
    al = datos["alertas"]

    if tipo == "diario":
        nombre_pdf = f"Informe_Diario_{datos['fecha_ini']}.pdf"
        titulo_pdf = "Informe Diario de Cierre - Ferretería"
    elif tipo == "semanal":
        nombre_pdf = f"Resumen_Semanal_{datos['fecha_ini']}_a_{datos['fecha_fin']}.pdf"
        titulo_pdf = "Resumen y Análisis Semanal - Ferretería"
    else:
        nombre_pdf = f"Resumen_Mensual_{datos['fecha_ini'][:7]}.pdf"
        titulo_pdf = "Resumen y Análisis Mensual - Ferretería"

    font_reg, font_bold = _registrar_fuentes_pdf()
    base_styles = getSampleStyleSheet()

    st_title = ParagraphStyle("FTit", parent=base_styles["Normal"], fontName=font_bold, fontSize=15, leading=19, textColor=colors.white)
    st_sub = ParagraphStyle("FSub", parent=base_styles["Normal"], fontName=font_reg, fontSize=9.5, leading=13, textColor=colors.HexColor("#CBD5E1"))
    st_h2 = ParagraphStyle("FH2", parent=base_styles["Normal"], fontName=font_bold, fontSize=11, leading=14, textColor=colors.HexColor("#0F172A"), spaceBefore=10, spaceAfter=4)
    st_body = ParagraphStyle("FBody", parent=base_styles["Normal"], fontName=font_reg, fontSize=8.8, leading=12, textColor=colors.HexColor("#1E293B"))
    st_small = ParagraphStyle("FSmall", parent=base_styles["Normal"], fontName=font_reg, fontSize=8, leading=10.5, textColor=colors.HexColor("#475569"))
    st_kpi_lbl = ParagraphStyle("FKpiL", parent=base_styles["Normal"], fontName=font_reg, fontSize=7.5, leading=10, textColor=colors.HexColor("#64748B"))
    st_kpi_val = ParagraphStyle("FKpiV", parent=base_styles["Normal"], fontName=font_bold, fontSize=12, leading=15, textColor=colors.HexColor("#0F172A"))
    st_th = ParagraphStyle("FTh", parent=base_styles["Normal"], fontName=font_bold, fontSize=8.2, leading=10.5, textColor=colors.HexColor("#1E293B"))
    st_th_r = ParagraphStyle("FThR", parent=st_th, alignment=2)
    st_td = ParagraphStyle("FTd", parent=base_styles["Normal"], fontName=font_reg, fontSize=8.2, leading=10.5, textColor=colors.HexColor("#0F172A"))
    st_td_r = ParagraphStyle("FTdR", parent=st_td, alignment=2)

    def _p(txt: str, style=st_body) -> Paragraph:
        return Paragraph(html_lib.escape(_limpiar_texto_pdf(txt)), style)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.4 * cm,
        title=titulo_pdf,
    )
    ancho_util = A4[0] - 3.0 * cm

    story = []

    # Portada / Banner superior
    banner = Table(
        [
            [_p(titulo_pdf, st_title)],
            [_p(f"Período: {datos['etiqueta_periodo']}  |  Generado: {datos['generado_en']} (Hora Perú)", st_sub)],
        ],
        colWidths=[ancho_util],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#1C1917")),
                ("LINEBELOW", (0, 1), (-1, 1), 2.5, colors.HexColor("#D97742")),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 0.35 * cm))

    # Grid KPIs (2x3)
    def _kpi_cell(lbl: str, val: str, sub: str) -> list:
        return [_p(lbl.upper(), st_kpi_lbl), _p(val, st_kpi_val), _p(sub, st_small)]

    kpi_grid = Table(
        [
            [
                _kpi_cell("Ventas Netas", fmt_soles(k["ventas_netas"]), f"{k['n_boletas']} boletas | Ticket prom. {fmt_soles(k['ticket_promedio'])}"),
                _kpi_cell("Ganancia Bruta", fmt_soles(k["ganancia_bruta"]), f"Margen {k['margen_pct']:.1f}% | Costo {fmt_soles(k['costo_mercaderia'])}"),
            ],
            [
                _kpi_cell("Gastos Operativos", fmt_soles(k["gastos_totales"]), f"Efectivo {fmt_soles(k['g_efectivo'])} | Yape {fmt_soles(k['g_yape'])}"),
                _kpi_cell("Utilidad Neta Real", fmt_soles(k["utilidad_neta"]), f"Flujo caja (s/compras): {fmt_soles(k['flujo_caja'])}"),
            ],
            [
                _kpi_cell("Balance Efectivo", fmt_soles(k["balance_efectivo"]), f"Ingresos {fmt_soles(k['v_efectivo'])} | Gastos {fmt_soles(k['g_efectivo'])}"),
                _kpi_cell("Balance Yape / Plin", fmt_soles(k["balance_yape"]), f"Ingresos {fmt_soles(k['v_yape'])} | Gastos {fmt_soles(k['g_yape'])}"),
            ],
        ],
        colWidths=[ancho_util / 2.0, ancho_util / 2.0],
    )
    kpi_grid.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FAF7F2")),
                ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#D6CCC2")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5DDD3")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(kpi_grid)
    story.append(Spacer(1, 0.2 * cm))
    story.append(
        _p(
            f"Inversión en Compras / Reposición de Stock en el período: {fmt_soles(k['compras_totales'])} ({len(datos['compras_detalle'])} registros; ingresa como inventario).",
            st_small,
        )
    )

    # Tabla Comparativa: Actual vs Promedio Histórico vs Mes Anterior
    h_disp = hist.get("n_periodos", 0) > 0
    m_disp = bool(mes_ant.get("tiene_datos"))
    hdr_h = f"Prom. Histórico ({hist.get('n_periodos', 0)} {hist.get('unidad_etiqueta', 'períodos')})" if h_disp else "Prom. Histórico"
    hdr_m = mes_ant.get("etiqueta_base") or f"Mes Anterior ({mes_ant.get('etiqueta_mes', '')})"

    d_bol_h = _delta_pct(float(k["n_boletas"]), hist.get("boletas_prom", 0.0)) if h_disp else None
    d_bol_m = _delta_pct(float(k["n_boletas"]), mes_ant.get("boletas_comp", 0.0)) if m_disp else None

    filas_cmp = [
        [_p("Indicador", st_th), _p("Actual", st_th_r), _p(hdr_h, st_th_r), _p(hdr_m, st_th_r)],
        [
            _p("Ventas Netas", st_td),
            _p(fmt_soles(k["ventas_netas"]), st_td_r),
            _p(f"{fmt_soles(hist.get('ventas_netas_prom', 0))}{_fmt_delta_pdf(hist.get('delta_ventas_pct'))}" if h_disp else "Sin datos previos", st_td_r),
            _p(f"{fmt_soles(mes_ant.get('ventas_netas_comp', 0))}{_fmt_delta_pdf(mes_ant.get('delta_ventas_pct'))}" if m_disp else "Sin datos previos", st_td_r),
        ],
        [
            _p("Gastos Operativos", st_td),
            _p(fmt_soles(k["gastos_totales"]), st_td_r),
            _p(f"{fmt_soles(hist.get('gastos_totales_prom', 0))}{_fmt_delta_pdf(hist.get('delta_gastos_pct'))}" if h_disp else "Sin datos previos", st_td_r),
            _p(f"{fmt_soles(mes_ant.get('gastos_comp', 0))}{_fmt_delta_pdf(mes_ant.get('delta_gastos_pct'))}" if m_disp else "Sin datos previos", st_td_r),
        ],
        [
            _p("Utilidad Neta Real", st_td),
            _p(fmt_soles(k["utilidad_neta"]), st_td_r),
            _p(f"{fmt_soles(hist.get('utilidad_neta_prom', 0))}{_fmt_delta_pdf(hist.get('delta_utilidad_pct'))}" if h_disp else "Sin datos previos", st_td_r),
            _p(f"{fmt_soles(mes_ant.get('utilidad_neta_comp', 0))}{_fmt_delta_pdf(mes_ant.get('delta_utilidad_pct'))}" if m_disp else "Sin datos previos", st_td_r),
        ],
        [
            _p("Boletas Emitidas", st_td),
            _p(str(k["n_boletas"]), st_td_r),
            _p(f"{hist.get('boletas_prom', 0):.1f}{_fmt_delta_pdf(d_bol_h)}" if h_disp else "Sin datos previos", st_td_r),
            _p((f"{mes_ant.get('boletas_comp', 0):.1f}" if tipo != "mensual" else str(mes_ant.get("n_boletas_tot", 0))) + _fmt_delta_pdf(d_bol_m) if m_disp else "Sin datos previos", st_td_r),
        ],
    ]
    t_cmp = Table(filas_cmp, colWidths=[ancho_util * 0.25, ancho_util * 0.21, ancho_util * 0.27, ancho_util * 0.27])
    t_cmp.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EFEAE2")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D6CCC2")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(_p("Comparativa: Actual vs Promedio Histórico vs Mes Anterior", st_h2))
    story.append(t_cmp)
    if m_disp:
        story.append(
            _p(
                f"Referencia total de {mes_ant['etiqueta_mes']} ({mes_ant['dias_activos']} días activos): "
                f"Ventas {fmt_soles(mes_ant['ventas_netas_tot'])} | Gastos {fmt_soles(mes_ant['gastos_tot'])} | "
                f"Utilidad {fmt_soles(mes_ant['utilidad_neta_tot'])} ({mes_ant['n_boletas_tot']} boletas).",
                st_small,
            )
        )

    # Análisis IA
    if analisis_ia and analisis_ia.get("ok"):
        elementos_ia = [
            _p("Análisis Inteligente (Gemini)", ParagraphStyle("FIA", parent=st_th, fontSize=10, textColor=colors.HexColor("#9A3412"))),
            Spacer(1, 0.1 * cm),
            _p(analisis_ia.get("titular", ""), ParagraphStyle("FIAT", parent=st_body, fontName=font_bold)),
        ]
        for pt in analisis_ia.get("puntos_clave", []):
            elementos_ia.append(_p(f"- {pt}", st_body))
        if analisis_ia.get("acciones_sugeridas"):
            elementos_ia.append(Spacer(1, 0.08 * cm))
            elementos_ia.append(_p("Acciones sugeridas:", ParagraphStyle("FIAA", parent=st_body, fontName=font_bold)))
            for ac in analisis_ia.get("acciones_sugeridas", []):
                elementos_ia.append(_p(f"- {ac}", st_body))

        caja_ia = Table([[elementos_ia]], colWidths=[ancho_util])
        caja_ia.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF7ED")),
                    ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#D97742")),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.append(Spacer(1, 0.25 * cm))
        story.append(caja_ia)

    # Gráficos
    if graficos:
        story.append(_p("Gráficos del Período", st_h2))
        for g_info in graficos.values():
            try:
                img_reader = ImageReader(io.BytesIO(g_info["bytes"]))
                iw, ih = img_reader.getSize()
                max_w = ancho_util * 0.94
                scale = max_w / float(iw) if iw else 1.0
                draw_h = min(float(ih) * scale, 8.8 * cm)
                draw_w = float(iw) * (draw_h / float(ih)) if ih else max_w
                rl_img = RLImage(io.BytesIO(g_info["bytes"]), width=draw_w, height=draw_h)
                story.append(KeepTogether([_p(g_info.get("titulo", ""), st_small), rl_img, Spacer(1, 0.25 * cm)]))
            except Exception:
                continue

    def _tabla_simple(titulo: str, headers: list[tuple[str, bool]], filas: list[list[str]], col_ratios: list[float]):
        story.append(_p(titulo, st_h2))
        data_tbl = [[_p(h, st_th_r if es_r else st_th) for h, es_r in headers]]
        for fl in filas:
            data_tbl.append([_p(c, st_td_r if headers[idx][1] else st_td) for idx, c in enumerate(fl)])
        tbl = Table(data_tbl, colWidths=[ancho_util * r for r in col_ratios], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EFEAE2")),
                    ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#D6CCC2")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(tbl)

    # Gastos por Tipo + Detalle
    if datos["gastos_por_tipo"]:
        _tabla_simple(
            "Gastos por Tipo",
            [("Tipo de Gasto", False), ("Cant.", True), ("Total", True), ("%", True)],
            [[g["categoria"], str(g["n"]), fmt_soles(g["monto"]), f"{g['pct']:.1f}%"] for g in datos["gastos_por_tipo"]],
            [0.50, 0.14, 0.22, 0.14],
        )
        limite_g = 30 if tipo == "diario" else 20
        filas_gd_pdf = [
            [
                g["fecha_hora"][5:16],
                g["categoria"],
                g["metodo_pago"],
                (g["registrado_por"] + " - " if g["registrado_por"] else "") + (g["anotacion"] or "-"),
                fmt_soles(g["monto"]),
            ]
            for g in datos["gastos_detalle"][:limite_g]
        ]
        _tabla_simple(
            "Detalle de Gastos",
            [("Fecha/Hora", False), ("Tipo", False), ("Pago", False), ("Detalle", False), ("Monto", True)],
            filas_gd_pdf,
            [0.16, 0.20, 0.14, 0.34, 0.16],
        )
    else:
        story.append(_p("Gastos", st_h2))
        story.append(_p("No se registraron gastos en este período.", st_small))

    # Compras / Reposiciones
    if datos["compras_detalle"]:
        filas_cp_pdf = []
        for c in datos["compras_detalle"][:25]:
            nom_c = c["producto"]
            if c["es_nuevo"]:
                nom_c += " [Nuevo]"
            elif c["subio_costo"]:
                nom_c += f" [Subió de {fmt_soles(c['precio_compra_anterior'])}]"
            filas_cp_pdf.append(
                [
                    c["fecha_hora"][5:16],
                    nom_c,
                    f"{fmt_cant(c['cantidad'])} {c['unidad']}",
                    fmt_soles(c["precio_compra_nuevo"]),
                    fmt_soles(c["costo_total"]),
                ]
            )
        _tabla_simple(
            "Compras / Mercadería Ingresada",
            [("Fecha", False), ("Producto", False), ("Cant.", True), ("Costo Unit.", True), ("Total", True)],
            filas_cp_pdf,
            [0.15, 0.41, 0.14, 0.15, 0.15],
        )
    else:
        story.append(_p("Compras / Mercadería Ingresada", st_h2))
        story.append(_p("No se registraron compras o reposiciones en este período.", st_small))

    # Top Productos Vendidos
    if datos["top_productos"]:
        _tabla_simple(
            "Productos Más Vendidos",
            [("Producto", False), ("Unidades", True), ("Ingresos", True), ("Margen", True)],
            [
                [p["producto"], f"{fmt_cant(p['cantidad'])} {p['unidad']}", fmt_soles(p["ingresos"]), f"{p['margen_pct']:.1f}%"]
                for p in datos["top_productos"]
            ],
            [0.50, 0.18, 0.18, 0.14],
        )

    # Detalles importantes y alertas
    bullets_pdf = [f"- Total de productos activos con Stock 0 en tienda: {al['total_agotados_tienda']}"]
    if al["agotados_vendidos_periodo"]:
        noms = ", ".join(f"{x['producto']} (vend. {fmt_cant(x['vendido'])})" for x in al["agotados_vendidos_periodo"][:8])
        bullets_pdf.insert(0, f"- Se quedaron en Stock 0 tras venderse: {noms}")
    if al["costos_subidos"]:
        noms_cs = ", ".join(
            f"{c['producto']} ({fmt_soles(c['precio_compra_anterior'])} -> {fmt_soles(c['precio_compra_nuevo'])})"
            for c in al["costos_subidos"][:6]
        )
        bullets_pdf.append(f"- Compras con subida de costo: {noms_cs}")
    if al["faltantes_periodo"]:
        noms_f = ", ".join(f"{f['nombre']} (Prio {f['prioridad']})" for f in al["faltantes_periodo"][:8])
        bullets_pdf.append(f"- Faltantes anotados ({len(al['faltantes_periodo'])}): {noms_f}")
    if al["consultas_periodo"]:
        noms_q = ", ".join(f"{q['producto']} (x{q['veces']})" for q in al["consultas_periodo"][:8])
        bullets_pdf.append(f"- Preguntaron y no hubo ({len(al['consultas_periodo'])}): {noms_q}")
    if al["devoluciones_detalle"]:
        bullets_pdf.append(f"- Devoluciones ({len(al['devoluciones_detalle'])}): {fmt_soles(k['devoluciones_tot'])}")
    if al["n_anuladas"] > 0:
        bullets_pdf.append(f"- Boletas anuladas: {al['n_anuladas']}")

    box_al = Table([[([_p("Detalles Importantes y Alertas", ParagraphStyle("FAl", parent=st_th, textColor=colors.HexColor("#92400E")))] + [_p(b, st_body) for b in bullets_pdf])]], colWidths=[ancho_util])
    box_al.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")),
                ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#F59E0B")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story.append(Spacer(1, 0.25 * cm))
    story.append(box_al)

    def _pie_pagina(canvas_obj, doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont(font_reg, 7.5)
        canvas_obj.setFillColor(colors.HexColor("#94A3B8"))
        canvas_obj.drawString(1.5 * cm, 0.85 * cm, f"Ferretería Control | Rango: {datos['fecha_ini']} a {datos['fecha_fin']}")
        canvas_obj.drawRightString(A4[0] - 1.5 * cm, 0.85 * cm, f"Página {doc_obj.page}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_pie_pagina, onLaterPages=_pie_pagina)
    buf.seek(0)
    return nombre_pdf, buf.getvalue()


def _limpiar_destinatarios(raw_to: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;]", str(raw_to or "")) if x.strip()]


def enviar_correo_informe(
    asunto: str,
    html_body: str,
    texto_plano: str,
    graficos: dict,
    config: dict,
    pdf_adjunto: tuple[str, bytes] | None = None,
) -> str:
    """Envía el informe HTML con imágenes inline y PDF adjunto por Resend API o SMTP."""
    destinatarios = _limpiar_destinatarios(config.get("email_to", ""))
    if not destinatarios:
        raise ValueError("Falta configurar EMAIL_TO con al menos un correo destinatario.")

    resend_key = str(config.get("resend_api_key", "") or "").strip()
    smtp_user = str(config.get("smtp_user", "") or "").strip()
    smtp_password = str(config.get("smtp_password", "") or "").strip()

    if resend_key:
        email_from = str(config.get("email_from", "") or "").strip() or "Ferreteria Control <onboarding@resend.dev>"
        attachments = []
        for cid, g_info in (graficos or {}).items():
            attachments.append(
                {
                    "filename": f"{cid}.png",
                    "content": base64.b64encode(g_info["bytes"]).decode("ascii"),
                    "content_id": cid,
                }
            )
        if pdf_adjunto and pdf_adjunto[0] and pdf_adjunto[1]:
            attachments.append(
                {
                    "filename": pdf_adjunto[0],
                    "content": base64.b64encode(pdf_adjunto[1]).decode("ascii"),
                }
            )
        payload = {
            "from": email_from,
            "to": destinatarios,
            "subject": asunto,
            "html": html_body,
            "text": texto_plano,
        }
        if attachments:
            payload["attachments"] = attachments

        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {resend_key}",
                "Content-Type": "application/json",
                "User-Agent": "FerreteriaControl/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp_body = resp.read().decode("utf-8", errors="replace")
            return f"Enviado vía Resend ({resp.status}): {resp_body[:120]}"
        except urllib.error.HTTPError as exc:
            err_txt = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Error HTTP Resend {exc.code}: {err_txt}") from exc

    if smtp_user and smtp_password:
        smtp_host = str(config.get("smtp_host", "") or "").strip() or "smtp.gmail.com"
        try:
            smtp_port = int(config.get("smtp_port") or 465)
        except (TypeError, ValueError):
            smtp_port = 465
        email_from = str(config.get("email_from", "") or "").strip() or smtp_user

        msg = EmailMessage()
        msg["Subject"] = asunto
        msg["From"] = email_from
        msg["To"] = ", ".join(destinatarios)
        msg["Message-ID"] = make_msgid()
        msg.set_content(texto_plano)
        msg.add_alternative(html_body, subtype="html")

        html_part = msg.get_payload()[1]
        for cid, g_info in (graficos or {}).items():
            html_part.add_related(
                g_info["bytes"],
                maintype="image",
                subtype="png",
                cid=f"<{cid}>",
                filename=f"{cid}.png",
            )
        if pdf_adjunto and pdf_adjunto[0] and pdf_adjunto[1]:
            msg.add_attachment(
                pdf_adjunto[1],
                maintype="application",
                subtype="pdf",
                filename=pdf_adjunto[0],
            )

        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as srv:
                srv.login(smtp_user, smtp_password)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as srv:
                srv.starttls()
                srv.login(smtp_user, smtp_password)
                srv.send_message(msg)
        return f"Enviado vía SMTP ({smtp_host}:{smtp_port}) a {', '.join(destinatarios)}"

    raise ValueError(
        "No hay credenciales de envío configuradas. Configura RESEND_API_KEY o bien SMTP_USER + SMTP_PASSWORD."
    )
