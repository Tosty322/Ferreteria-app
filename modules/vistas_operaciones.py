from datetime import date, timedelta

import pandas as pd
from sqlalchemy import text
import streamlit as st

from modules.db_helpers import asegurar_tabla_devoluciones
from modules.estilos import renderizar_kpis_nogal
from modules.utils import (
    CATEGORIAS_DISPONIBLES,
    CATEGORIAS_GASTOS,
    flash_success,
    fmt_cant,
    fmt_soles,
    mostrar_tabla,
    normalizar_texto,
    obtener_hora_peru,
    rango_fechas_sql,
)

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


def _es_unidad_fraccionable(unidad: str) -> bool:
    u = str(unidad or "").strip().lower()
    return u in ("metro", "kilo", "litro", "m", "kg", "l")


def _filtrar_df_productos_texto(df: pd.DataFrame, texto_busq: str, cols_busq=("nombre", "codigo_interno")) -> pd.DataFrame:
    if df is None or df.empty or not str(texto_busq or "").strip():
        return df
    tokens = [t for t in normalizar_texto(texto_busq).split() if t]
    if not tokens:
        return df

    def _coincide(row) -> bool:
        combinado = normalizar_texto(" ".join(str(row.get(c, "") or "") for c in cols_busq))
        return all(tok in combinado for tok in tokens)

    mask = df.apply(_coincide, axis=1)
    return df[mask].copy()


def _agregar_a_carrito(p_id: int, p_nombre: str, unidad_sel: str, p_stock: float, p_precio: float, p_costo: float, cant_add: float):
    existente = next((it for it in st.session_state.carrito if it["id"] == p_id), None)
    cant_total = float(cant_add) + (float(existente["cantidad"]) if existente else 0.0)
    if cant_total > p_stock:
        st.session_state["pos_stock_warn"] = (
            f"Stock insuficiente en '{p_nombre}' ({fmt_cant(p_stock)} {unidad_sel} disponibles). Se agregó al ticket y quedará en 0."
        )
    if existente:
        existente["cantidad"] = cant_total
        existente["precio"] = float(p_precio)
        existente["subtotal"] = float(cant_total * float(p_precio))
    else:
        st.session_state.carrito.append(
            {
                "id": int(p_id),
                "nombre": str(p_nombre),
                "unidad": str(unidad_sel),
                "cantidad": float(cant_add),
                "precio": float(p_precio),
                "costo": float(p_costo),
                "subtotal": float(cant_add) * float(p_precio),
            }
        )
    st.session_state.carrito_version += 1


def _set_pago_con_pos(key_widget: str, monto_val: float):
    st.session_state[key_widget] = round(float(monto_val), 2)


def vista_pos(conn):
    st.header("Caja / Punto de Venta")

    if "pos_success_msg" in st.session_state:
        st.success(st.session_state.pop("pos_success_msg"))
    if "pos_stock_warn" in st.session_state:
        st.warning(st.session_state.pop("pos_stock_warn"))

    if "carrito" not in st.session_state:
        st.session_state.carrito = []
    if "carrito_version" not in st.session_state:
        st.session_state.carrito_version = 0

    df_todos_pos = conn.query(
        "SELECT id, codigo_interno, nombre, stock, precio_venta, precio_compra, unidad_medida FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' ORDER BY nombre",
        ttl=0,
    )
    try:
        df_top_ids = conn.query(
            """
            SELECT dv.producto_id, SUM(dv.cantidad) AS total_v
            FROM detalle_ventas dv
            JOIN ventas v ON dv.venta_id = v.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
            GROUP BY dv.producto_id
            ORDER BY total_v DESC
            LIMIT 8
            """,
            ttl=0,
        )
    except Exception:
        df_top_ids = pd.DataFrame()

    col_cat, col_ticket = st.columns([1.3, 1.15], gap="large")

    with col_cat:
        with st.container(border=True):
            filtro_pos = st.text_input(
                "Buscar producto (nombre o código, sin tildes)",
                placeholder="Ej: tubo 4, cemento sol, klerat...",
                key="pos_busq_rapida",
            )

            df_filtrados = _filtrar_df_productos_texto(df_todos_pos, filtro_pos)

            if df_filtrados.empty:
                st.info("No se encontró ningún producto activo con esa búsqueda. Puedes anotarlo en Faltantes y Pedidos IA -> Preguntan y No Hay.")
            else:
                df_filtrados["opcion_pos"] = (
                    df_filtrados["nombre"]
                    + " ["
                    + df_filtrados["unidad_medida"]
                    + "] · Stock: "
                    + df_filtrados["stock"].apply(fmt_cant)
                    + " · Venta: "
                    + df_filtrados["precio_venta"].apply(fmt_soles)
                    + " · Costo: "
                    + df_filtrados["precio_compra"].apply(fmt_soles)
                )

                prod_elegido = st.selectbox("Producto encontrado:", df_filtrados["opcion_pos"], key="pos_sel_prod")
                idx_sel = df_filtrados[df_filtrados["opcion_pos"] == prod_elegido].index[0]
                row_sel = df_filtrados.loc[idx_sel]
                unidad_sel = str(row_sel["unidad_medida"] or "Unidad")
                es_frac = _es_unidad_fraccionable(unidad_sel)
                costo_ref = float(row_sel["precio_compra"] or 0.0)
                precio_base = max(float(row_sel["precio_venta"] or 0.0), 0.0)

                col_cnt, col_pv = st.columns(2)
                with col_cnt:
                    if es_frac:
                        cantidad_vender = st.number_input(
                            f"Cant. ({unidad_sel})",
                            min_value=0.05,
                            value=1.0,
                            step=0.5,
                            format="%.2f",
                            key=f"pos_qty_f_{int(row_sel['id'])}",
                        )
                    else:
                        cantidad_vender = st.number_input(
                            f"Cant. ({unidad_sel})",
                            min_value=1.0,
                            value=1.0,
                            step=1.0,
                            format="%.0f",
                            key=f"pos_qty_i_{int(row_sel['id'])}",
                        )

                with col_pv:
                    precio_vender = st.number_input(
                        "Precio Venta (S/)",
                        min_value=0.0,
                        value=precio_base,
                        step=0.10,
                        format="%.2f",
                        key=f"pos_pv_sel_{int(row_sel['id'])}",
                    )

                margen_unit = float(precio_vender) - costo_ref
                st.caption(f"Costo de compra: {fmt_soles(costo_ref)} · Margen con este precio: {fmt_soles(margen_unit)}")
                if float(precio_vender) < costo_ref:
                    st.warning("El precio de venta ingresado es menor al costo de compra registrado.")

                if st.button("Agregar al ticket", type="primary", use_container_width=True, key="pos_btn_add_main"):
                    _agregar_a_carrito(
                        int(row_sel["id"]),
                        row_sel["nombre"],
                        unidad_sel,
                        float(row_sel["stock"]),
                        float(precio_vender),
                        costo_ref,
                        float(cantidad_vender),
                    )
                    st.rerun()

        if not df_todos_pos.empty and not df_top_ids.empty:
            mapa_prods_id = {int(r["id"]): r for _, r in df_todos_pos.iterrows()}
            top_rows = []
            for _, tr in df_top_ids.iterrows():
                pid_t = int(tr["producto_id"])
                if pid_t in mapa_prods_id:
                    top_rows.append(mapa_prods_id[pid_t])
            if top_rows:
                with st.container(border=True):
                    st.subheader("Más vendidos (1 toque)")
                    st.caption("Toca cualquier producto para sumar +1 unidad al ticket.")
                    for idx_row in range(0, len(top_rows), 2):
                        c_q1, c_q2 = st.columns(2)
                        for col_obj, r_top in zip((c_q1, c_q2), top_rows[idx_row : idx_row + 2]):
                            nom_c = str(r_top["nombre"])
                            nom_btn = (nom_c[:22] + "...") if len(nom_c) > 25 else nom_c
                            with col_obj:
                                if st.button(
                                    f"+1 {nom_btn} · {fmt_soles(r_top['precio_venta'])}",
                                    key=f"pos_quick_top_{int(r_top['id'])}",
                                    use_container_width=True,
                                ):
                                    _agregar_a_carrito(
                                        int(r_top["id"]),
                                        r_top["nombre"],
                                        str(r_top["unidad_medida"] or "Unidad"),
                                        float(r_top["stock"]),
                                        float(r_top["precio_venta"]),
                                        float(r_top["precio_compra"]),
                                        1.0,
                                    )
                                    st.rerun()

    with col_ticket:
        with st.container(border=True):
            st.subheader("Ticket Actual")
            if not st.session_state.carrito:
                st.info("Ticket vacío. Selecciona un producto o toca uno de los más vendidos a la izquierda.")
                return

            cv = st.session_state.carrito_version
            item_a_quitar = None
            cambio_carrito = False

            for i, item in enumerate(st.session_state.carrito):
                unidad_txt = str(item.get("unidad", "Unidad"))
                paso = 0.5 if _es_unidad_fraccionable(unidad_txt) else 1.0
                costo_item = float(item.get("costo", 0.0) or 0.0)
                with st.container(border=True):
                    c_nom, c_del = st.columns([4.5, 0.7])
                    with c_nom:
                        st.markdown(f"**{item['nombre']}** ({unidad_txt}) · *Costo: {fmt_soles(costo_item)}*")
                    with c_del:
                        if st.button("×", key=f"pos_del_{cv}_{i}_{item['id']}", help="Quitar del ticket", use_container_width=True):
                            item_a_quitar = i

                    c_menos, c_cant, c_mas, c_pv, c_sub = st.columns([0.55, 0.75, 0.55, 1.45, 1.15])
                    with c_menos:
                        if st.button("−", key=f"pos_dec_{cv}_{i}_{item['id']}", use_container_width=True):
                            nueva_c = float(item["cantidad"]) - paso
                            if nueva_c <= 1e-6:
                                item_a_quitar = i
                            else:
                                item["cantidad"] = round(nueva_c, 4)
                                item["subtotal"] = float(item["cantidad"]) * float(item["precio"])
                                cambio_carrito = True
                    with c_cant:
                        st.markdown(f"<div style='text-align:center;padding-top:0.35rem;font-weight:700;'>{fmt_cant(item['cantidad'])}</div>", unsafe_allow_html=True)
                    with c_mas:
                        if st.button("+", key=f"pos_inc_{cv}_{i}_{item['id']}", use_container_width=True):
                            item["cantidad"] = round(float(item["cantidad"]) + paso, 4)
                            item["subtotal"] = float(item["cantidad"]) * float(item["precio"])
                            cambio_carrito = True
                    with c_pv:
                        nuevo_pv = st.number_input(
                            "Precio Venta (S/)",
                            min_value=0.0,
                            value=max(float(item["precio"]), 0.0),
                            step=0.10,
                            format="%.2f",
                            key=f"pos_item_pv_{cv}_{i}_{item['id']}",
                            label_visibility="collapsed",
                            help="Precio unitario de venta (S/)",
                        )
                        if abs(float(nuevo_pv) - float(item["precio"])) > 1e-6:
                            item["precio"] = float(nuevo_pv)
                            item["subtotal"] = float(item["cantidad"]) * float(nuevo_pv)
                            cambio_carrito = True
                    with c_sub:
                        st.markdown(f"<div style='text-align:right;padding-top:0.35rem;font-weight:700;'>{fmt_soles(item['subtotal'])}</div>", unsafe_allow_html=True)

            if item_a_quitar is not None:
                st.session_state.carrito.pop(item_a_quitar)
                st.session_state.carrito_version += 1
                st.rerun()
            if cambio_carrito:
                st.session_state.carrito_version += 1
                st.rerun()

            total_original = sum(float(it["subtotal"]) for it in st.session_state.carrito)
            st.markdown(
                f'<div class="nogal-ticket-box">'
                f'<span class="nogal-ticket-lbl">Subtotal Ticket ({len(st.session_state.carrito)} ítems)</span>'
                f'<span class="nogal-ticket-total">{fmt_soles(total_original)}</span>'
                f'</div>',
                unsafe_allow_html=True,
            )

            total_venta = st.number_input(
                "Total Final / Ajuste o Descuento (S/):",
                min_value=0.0,
                value=round(float(total_original), 2),
                step=0.10,
                format="%.2f",
                key=f"pos_total_v{cv}",
            )

            st.markdown("**Modalidad de Pago**")
            metodo_pago = st.radio(
                "Modalidad de pago:",
                ["Efectivo", "Yape / Plin", "Mixto (Yape/Plin + Efectivo)"],
                horizontal=True,
                label_visibility="collapsed",
                key=f"pos_metodo_v{cv}",
            )

            monto_yape = 0.0
            monto_efectivo = 0.0
            if metodo_pago == "Mixto (Yape/Plin + Efectivo)":
                col_p1, col_p2 = st.columns(2)
                with col_p1:
                    monto_yape = st.number_input(
                        "Monto Yape / Plin (S/)",
                        min_value=0.0,
                        max_value=float(total_venta),
                        value=round(float(total_venta) / 2, 2),
                        step=0.50,
                        format="%.2f",
                        key=f"pos_yape_v{cv}",
                    )
                with col_p2:
                    monto_efectivo = max(float(total_venta) - float(monto_yape), 0.0)
                    st.metric("Efectivo restante", fmt_soles(monto_efectivo))
            elif metodo_pago == "Yape / Plin":
                monto_yape = float(total_venta)
            elif metodo_pago == "Efectivo":
                monto_efectivo = float(total_venta)

            if monto_efectivo > 0:
                key_pago_con = f"pos_pagocon_v{cv}"
                st.caption("Pago rápido con billete:")
                b_cols = st.columns(5)
                montos_billetes = [("Exacto", monto_efectivo), ("S/ 10", 10.0), ("S/ 20", 20.0), ("S/ 50", 50.0), ("S/ 100", 100.0)]
                for idx_b, (lbl_b, val_b) in enumerate(montos_billetes):
                    with b_cols[idx_b]:
                        st.button(
                            lbl_b,
                            key=f"pos_bil_{cv}_{idx_b}",
                            use_container_width=True,
                            on_click=_set_pago_con_pos,
                            args=(key_pago_con, val_b),
                        )

                col_v1, col_v2 = st.columns(2)
                with col_v1:
                    pago_con = st.number_input(
                        "Cliente entrega en efectivo (S/):",
                        min_value=0.0,
                        value=0.0,
                        step=1.0,
                        format="%.2f",
                        key=key_pago_con,
                    )
                with col_v2:
                    if pago_con > 0:
                        if pago_con >= monto_efectivo:
                            vuelto = pago_con - monto_efectivo
                            st.success(f"**Vuelto: {fmt_soles(vuelto)}**")
                        else:
                            faltante = monto_efectivo - pago_con
                            st.warning(f"Faltan **{fmt_soles(faltante)}** para cubrir el efectivo.")

            col_btn1, col_btn2 = st.columns([2.2, 1])
            with col_btn1:
                if st.button("Cobrar y Registrar Venta", type="primary", use_container_width=True, key=f"pos_confirmar_{cv}"):
                    try:
                        fecha_venta = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        with conn.session as s:
                            if conn.engine.dialect.name != "sqlite":
                                s.execute(text("ALTER TABLE ventas ADD COLUMN IF NOT EXISTS anulada BOOLEAN DEFAULT FALSE"))
                                s.execute(text("ALTER TABLE detalle_ventas ADD COLUMN IF NOT EXISTS precio_compra NUMERIC(15,5)"))

                            res = s.execute(
                                text(
                                    """
                                    INSERT INTO ventas (fecha_hora, total, metodo_pago, monto_yape, monto_efectivo, anulada)
                                    VALUES (:f_h, :tot, :m_p, :m_y, :m_e, FALSE)
                                    RETURNING id
                                    """
                                ),
                                dict(
                                    f_h=fecha_venta,
                                    tot=float(total_venta),
                                    m_p=metodo_pago,
                                    m_y=float(monto_yape),
                                    m_e=float(monto_efectivo),
                                ),
                            )
                            venta_id = res.fetchone()[0]
                            factor = total_venta / total_original if total_original > 0 else 1.0
                            for item in st.session_state.carrito:
                                subtotal_proporcional = item["subtotal"] * factor
                                precio_unitario_proporcional = subtotal_proporcional / item["cantidad"]
                                s.execute(
                                    text(
                                        """
                                        INSERT INTO detalle_ventas (venta_id, producto_id, cantidad, precio_unitario, precio_compra, subtotal)
                                        VALUES (:v_id, :p_id, :cant, :p_u, :p_c, :sub)
                                        """
                                    ),
                                    dict(
                                        v_id=int(venta_id),
                                        p_id=int(item["id"]),
                                        cant=float(item["cantidad"]),
                                        p_u=float(precio_unitario_proporcional),
                                        p_c=float(item["costo"]),
                                        sub=float(subtotal_proporcional),
                                    ),
                                )
                                s.execute(
                                    text(
                                        """
                                        UPDATE productos
                                        SET stock = CASE
                                            WHEN stock >= :cant THEN stock - :cant
                                            ELSE 0
                                        END
                                        WHERE id = :p_id
                                        """
                                    ),
                                    dict(cant=float(item["cantidad"]), p_id=int(item["id"])),
                                )
                            s.commit()
                        flash_success(
                            f"¡Venta registrada! **N° Boleta #{int(venta_id):04d}** — Total: **{fmt_soles(total_venta)}** ({metodo_pago})"
                        )
                        st.session_state.carrito = []
                        st.session_state.carrito_version += 1
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Error al guardar la venta: {e}")
            with col_btn2:
                if st.button("Vaciar", use_container_width=True, key=f"pos_vaciar_{cv}"):
                    st.session_state.carrito = []
                    st.session_state.carrito_version += 1
                    st.rerun()


def vista_devoluciones(conn):
    st.header("Gestión y Registro de Devoluciones")
    asegurar_tabla_devoluciones(conn)

    busqueda_venta = st.text_input("🔍 Buscar venta por ID de boleta (Ej: 1, 2, 3...):")

    if busqueda_venta.strip():
        try:
            venta_id_busq = int(busqueda_venta.strip())
            df_v_encontrada = conn.query(
                "SELECT *, COALESCE(anulada, FALSE) AS esta_anulada FROM ventas WHERE id = :v_id",
                params=dict(v_id=venta_id_busq),
                ttl=0,
            )
        except ValueError:
            df_v_encontrada = pd.DataFrame()
    else:
        df_v_encontrada = conn.query(
            "SELECT *, COALESCE(anulada, FALSE) AS esta_anulada FROM ventas WHERE (anulada IS NULL OR anulada = FALSE) ORDER BY id DESC LIMIT 15",
            ttl=0,
        )

    if df_v_encontrada.empty:
        st.info("No se encontró la venta especificada.")
        return

    if not busqueda_venta.strip():
        st.caption("Mostrando las últimas ventas activas registradas. Usa el buscador superior para buscar un ID específico.")

    df_v_encontrada["opcion_v"] = (
        "Boleta ID #"
        + df_v_encontrada["id"].astype(str)
        + " - Fecha: "
        + df_v_encontrada["fecha_hora"].astype(str)
        + " - Total: "
        + df_v_encontrada["total"].apply(fmt_soles)
        + df_v_encontrada["esta_anulada"].apply(lambda x: " ❌ [ANULADA]" if bool(x) else "")
    )
    venta_seleccionada = st.selectbox("Selecciona la venta a devolver:", df_v_encontrada["opcion_v"])
    if not venta_seleccionada:
        return

    idx_v = df_v_encontrada[df_v_encontrada["opcion_v"] == venta_seleccionada].index[0]
    id_venta_sel = int(df_v_encontrada.loc[idx_v, "id"])
    if bool(df_v_encontrada.loc[idx_v, "esta_anulada"]):
        st.error(f"⚠️ La **Boleta #{id_venta_sel:04d}** ya fue **ANULADA** en Historial de Ventas. No se pueden registrar devoluciones sobre una boleta anulada.")
        return

    df_detalle = conn.query(
        """
        SELECT dv.producto_id, p.nombre AS producto, SUM(dv.cantidad) AS cantidad,
               AVG(dv.precio_unitario) AS precio_unitario, SUM(dv.subtotal) AS subtotal,
               p.unidad_medida
        FROM detalle_ventas dv
        JOIN productos p ON dv.producto_id = p.id
        WHERE dv.venta_id = :v_id
        GROUP BY dv.producto_id, p.nombre, p.unidad_medida
        ORDER BY p.nombre ASC
        """,
        params=dict(v_id=id_venta_sel),
        ttl=0,
    )

    if df_detalle.empty:
        st.warning("Esta venta no tiene detalles de productos registrados.")
        return

    df_ya_dev = conn.query(
        """
        SELECT producto_id, COALESCE(SUM(cantidad), 0) AS ya_devuelto
        FROM devoluciones
        WHERE venta_id = :v_id
        GROUP BY producto_id
        """,
        params=dict(v_id=id_venta_sel),
        ttl=0,
    )
    mapa_ya_dev = (
        {int(r["producto_id"]): float(r["ya_devuelto"]) for _, r in df_ya_dev.iterrows()}
        if not df_ya_dev.empty
        else {}
    )

    df_detalle["ya_devuelto"] = df_detalle["producto_id"].apply(lambda pid: mapa_ya_dev.get(int(pid), 0.0))
    df_detalle["disponible"] = (df_detalle["cantidad"].astype(float) - df_detalle["ya_devuelto"]).clip(lower=0.0)

    st.subheader(f"Productos de la Boleta #{id_venta_sel:04d}")
    df_tabla_det = pd.DataFrame(
        {
            "Producto": df_detalle["producto"],
            "Unidad": df_detalle["unidad_medida"],
            "Comprado": df_detalle["cantidad"].apply(fmt_cant),
            "Ya devuelto": df_detalle["ya_devuelto"].apply(fmt_cant),
            "Disponible p/ devolver": df_detalle["disponible"].apply(fmt_cant),
            "P. Unitario": df_detalle["precio_unitario"].apply(fmt_soles),
            "Subtotal": df_detalle["subtotal"].apply(fmt_soles),
        }
    )
    mostrar_tabla(df_tabla_det)

    df_disponibles = df_detalle[df_detalle["disponible"] > 1e-6].copy()
    if df_disponibles.empty:
        st.info("✅ Todos los productos de esta boleta ya fueron devueltos en su totalidad. No quedan unidades disponibles para devolver.")
        return

    st.subheader("Registrar Devolución")
    df_disponibles["opcion_prod"] = (
        df_disponibles["producto"]
        + " (Disp: "
        + df_disponibles["disponible"].apply(fmt_cant)
        + " de "
        + df_disponibles["cantidad"].apply(fmt_cant)
        + " "
        + df_disponibles["unidad_medida"]
        + ")"
    )
    prod_dev_elegido = st.selectbox(
        "Selecciona el producto a devolver:",
        df_disponibles["opcion_prod"],
        key=f"sel_prod_dev_{id_venta_sel}",
    )

    idx_d = df_disponibles[df_disponibles["opcion_prod"] == prod_dev_elegido].index[0]
    prod_id = int(df_disponibles.loc[idx_d, "producto_id"])
    prod_nom = str(df_disponibles.loc[idx_d, "producto"])
    cant_comprada = float(df_disponibles.loc[idx_d, "cantidad"])
    ya_devuelto = float(df_disponibles.loc[idx_d, "ya_devuelto"])
    disponible = float(df_disponibles.loc[idx_d, "disponible"])
    precio_u = float(df_disponibles.loc[idx_d, "precio_unitario"])
    unidad_p = str(df_disponibles.loc[idx_d, "unidad_medida"] or "Unid.")

    with st.form(f"form_devolucion_{id_venta_sel}_{prod_id}"):
        st.caption(
            f"Comprado: **{fmt_cant(cant_comprada)} {unidad_p}** | Ya devuelto: **{fmt_cant(ya_devuelto)} {unidad_p}** | Máximo devolvible ahora: **{fmt_cant(disponible)} {unidad_p}**"
        )
        cantidad_a_devolver = st.number_input(
            f"Cantidad a devolver ({unidad_p})",
            min_value=0.00001,
            max_value=float(disponible),
            value=float(disponible),
            step=1.0 if disponible >= 1.0 else 0.1,
            format="%.5f",
        )
        motivo_devolucion = st.text_input("Motivo de la devolución (Ej: Producto defectuoso, error de medida)")
        registrado_por = st.text_input("Registrado por (Tu nombre)")

        btn_procesar_dev = st.form_submit_button("🔄 Procesar Devolución y Reponer Stock", type="primary")
        if btn_procesar_dev:
            if not motivo_devolucion.strip() or not registrado_por.strip():
                st.warning("⚠️ Por favor, ingresa el motivo y quién registra la devolución.")
            else:
                try:
                    # Doble verificación contra concurrencia o doble envío
                    df_check_dev = conn.query(
                        "SELECT COALESCE(SUM(cantidad), 0) AS ya FROM devoluciones WHERE venta_id = :v_id AND producto_id = :p_id",
                        params=dict(v_id=id_venta_sel, p_id=prod_id),
                        ttl=0,
                    )
                    ya_real = float(df_check_dev.iloc[0]["ya"]) if not df_check_dev.empty else 0.0
                    disp_real = max(cant_comprada - ya_real, 0.0)
                    if float(cantidad_a_devolver) > disp_real + 1e-6:
                        st.error(
                            f"❌ No puedes devolver {fmt_cant(cantidad_a_devolver)} {unidad_p}: solo quedan {fmt_cant(disp_real)} {unidad_p} disponibles en esta boleta."
                        )
                    else:
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        monto_reembolso = float(cantidad_a_devolver) * precio_u
                        with conn.session as s:
                            s.execute(
                                text(
                                    """
                                    INSERT INTO devoluciones (venta_id, producto_id, cantidad, monto_reembolso, motivo, registrado_por, fecha_hora)
                                    VALUES (:v_id, :p_id, :cant, :monto, :mot, :reg, :f_h)
                                    """
                                ),
                                dict(
                                    v_id=id_venta_sel,
                                    p_id=prod_id,
                                    cant=float(cantidad_a_devolver),
                                    monto=float(monto_reembolso),
                                    mot=motivo_devolucion.strip(),
                                    reg=registrado_por.strip(),
                                    f_h=fecha_ahora,
                                ),
                            )
                            s.execute(
                                text("UPDATE productos SET stock = stock + :cant WHERE id = :p_id"),
                                dict(cant=float(cantidad_a_devolver), p_id=prod_id),
                            )
                            s.commit()
                        flash_success(
                            f"✅ ¡Devolución registrada con éxito! Se repusieron **{fmt_cant(cantidad_a_devolver)} {unidad_p}** de **{prod_nom}** al stock (reembolso: {fmt_soles(monto_reembolso)})."
                        )
                        st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al procesar la devolución: {e}")


def vista_historial_ventas(conn):
    st.header("Historial de Ventas y Anulación de Boletas")
    asegurar_tabla_devoluciones(conn)

    query_historial_completo = """
        SELECT v.id AS n_boleta, v.fecha_hora, p.nombre AS producto, dv.cantidad,
               p.unidad_medida, dv.precio_compra, dv.precio_unitario, dv.subtotal, v.metodo_pago,
               v.monto_yape, v.monto_efectivo, v.total AS total_boleta,
               COALESCE(v.anulada, FALSE) AS anulada
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        JOIN productos p ON dv.producto_id = p.id
        ORDER BY v.id DESC, v.fecha_hora DESC
    """
    df_historial = conn.query(query_historial_completo, ttl=0)

    if df_historial.empty:
        st.info("No hay ventas registradas todavía.")
        return

    df_mostrar = df_historial.copy()
    df_mostrar["n_boleta_str"] = df_mostrar["n_boleta"].apply(lambda x: f"#{int(x):04d}")
    df_mostrar["Estado"] = df_mostrar["anulada"].apply(lambda x: "❌ ANULADA" if bool(x) else "✅ Válida")

    mostrar_tabla(df_mostrar)

    csv_data = df_historial.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="📥 Descargar Historial Detallado en Excel (CSV)",
        data=csv_data,
        file_name=f"historial_ventas_boletas_{obtener_hora_peru().strftime('%Y-%m-%d')}.csv",
        mime="text/csv",
    )

    st.divider()
    st.subheader("Anular Boleta / Venta")
    st.write("Si anulas una venta, esta **desaparecerá del Resumen Diario** (descontando el dinero) y **devolverá únicamente el stock pendiente** (descontando lo que ya se haya devuelto antes en Devoluciones).")

    df_validas = df_historial[~df_historial["anulada"].astype(bool)].drop_duplicates(subset=["n_boleta"])

    if df_validas.empty:
        st.info("No hay boletas activas disponibles para anular.")
        return

    df_validas["opcion_anular"] = (
        "Boleta #"
        + df_validas["n_boleta"].astype(str).str.zfill(4)
        + " - Fecha: "
        + df_validas["fecha_hora"].astype(str)
        + " - Total: "
        + df_validas["total_boleta"].apply(fmt_soles)
    )
    boleta_elegida = st.selectbox("Selecciona la boleta que deseas anular:", df_validas["opcion_anular"])
    if not boleta_elegida:
        return

    idx_b = df_validas[df_validas["opcion_anular"] == boleta_elegida].index[0]
    id_boleta_anular = int(df_validas.loc[idx_b, "n_boleta"])

    if st.button("❌ Confirmar Anulación de Boleta", type="primary"):
        try:
            with conn.session as s:
                row_estado = s.execute(
                    text("SELECT COALESCE(anulada, FALSE) FROM ventas WHERE id = :v_id"),
                    dict(v_id=id_boleta_anular),
                ).fetchone()
                if row_estado and bool(row_estado[0]):
                    st.warning("⚠️ Esta boleta ya fue anulada previamente.")
                    return

                items_venta = conn.query(
                    """
                    SELECT producto_id, COALESCE(SUM(cantidad), 0) AS cantidad
                    FROM detalle_ventas
                    WHERE venta_id = :v_id
                    GROUP BY producto_id
                    """,
                    params=dict(v_id=id_boleta_anular),
                    ttl=0,
                )
                dev_previas = conn.query(
                    """
                    SELECT producto_id, COALESCE(SUM(cantidad), 0) AS ya_devuelto
                    FROM devoluciones
                    WHERE venta_id = :v_id
                    GROUP BY producto_id
                    """,
                    params=dict(v_id=id_boleta_anular),
                    ttl=0,
                )
                mapa_dev_prev = (
                    {int(r["producto_id"]): float(r["ya_devuelto"]) for _, r in dev_previas.iterrows()}
                    if not dev_previas.empty
                    else {}
                )

                s.execute(
                    text("UPDATE ventas SET anulada = TRUE WHERE id = :v_id"),
                    dict(v_id=id_boleta_anular),
                )

                total_repuesto = 0.0
                omitido_por_dev = 0.0
                for _, item in items_venta.iterrows():
                    pid_it = int(item["producto_id"])
                    cant_vendida = float(item["cantidad"])
                    ya_dev = mapa_dev_prev.get(pid_it, 0.0)
                    pendiente_reponer = max(cant_vendida - ya_dev, 0.0)
                    omitido_por_dev += min(cant_vendida, ya_dev)
                    if pendiente_reponer > 1e-6:
                        s.execute(
                            text("UPDATE productos SET stock = stock + :cant WHERE id = :p_id"),
                            dict(cant=pendiente_reponer, p_id=pid_it),
                        )
                        total_repuesto += pendiente_reponer

                s.commit()

            nota_extra = (
                f" (No se duplicaron {fmt_cant(omitido_por_dev)} unidad(es) que ya habían sido devueltas antes)."
                if omitido_por_dev > 1e-6
                else ""
            )
            flash_success(
                f"✅ ¡Boleta #{id_boleta_anular:04d} anulada con éxito! Se repusieron {fmt_cant(total_repuesto)} unidades al stock{nota_extra}"
            )
            st.rerun()
        except Exception as e:
            st.error(f"❌ Error al anular la venta: {e}")


def vista_gastos(conn):
    st.header("Control y Registro de Gastos")

    with st.form("form_gasto"):
        st.subheader("Registrar Nuevo Gasto")
        col_g1, col_g2 = st.columns(2)
        with col_g1:
            categoria_gasto = st.selectbox("Categoría de Gasto", CATEGORIAS_GASTOS)
            monto_gasto = st.number_input("Monto del Gasto (S/)", min_value=0.0, value=0.0, step=0.50, format="%.2f")
            metodo_pago_gasto = st.selectbox("¿Cómo se pagó este gasto?", ["Efectivo", "Yape / Plin"])
        with col_g2:
            registrado_por = st.text_input("Registrado por (Tu nombre o responsable)")
            anotacion_gasto = st.text_area("Anotación / Detalle (Opcional)")

        btn_guardar_gasto = st.form_submit_button("💾 Guardar Gasto", type="primary")
        if btn_guardar_gasto:
            if monto_gasto > 0 and registrado_por.strip():
                try:
                    fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                    with conn.session as s:
                        s.execute(
                            text(
                                """
                                INSERT INTO gastos (fecha_hora, categoria, monto, anotacion, registrado_por, metodo_pago)
                                VALUES (:f_h, :cat, :monto, :anot, :reg, :m_p)
                                """
                            ),
                            dict(
                                f_h=fecha_ahora,
                                cat=categoria_gasto,
                                monto=float(monto_gasto),
                                anot=anotacion_gasto.strip(),
                                reg=registrado_por.strip(),
                                m_p=metodo_pago_gasto,
                            ),
                        )
                        s.commit()
                    flash_success(
                        f"✅ Gasto de **{fmt_soles(monto_gasto)}** en **{categoria_gasto}** ({metodo_pago_gasto}) registrado con éxito."
                    )
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al registrar el gasto: {e}")
            else:
                st.warning("⚠️ Por favor, ingresa un monto mayor a S/ 0.00 y quién registra el gasto.")

    st.divider()
    st.subheader("Historial de Gastos Registrados")
    filtro_cat_gasto = st.selectbox(
        "📂 Filtrar gastos por categoría:",
        ["Todas las Categorías"] + CATEGORIAS_GASTOS,
        key="filtro_g",
    )

    query_gastos = "SELECT * FROM gastos"
    params_gastos = {}
    if filtro_cat_gasto != "Todas las Categorías":
        query_gastos += " WHERE categoria = :cat"
        params_gastos["cat"] = filtro_cat_gasto
    query_gastos += " ORDER BY fecha_hora DESC"

    df_gastos = conn.query(query_gastos, params=params_gastos, ttl=0)
    if df_gastos.empty:
        st.info("No hay gastos registrados todavía.")
    else:
        mostrar_tabla(df_gastos)


def vista_modificar_gastos(conn):
    st.header("Modificar o Eliminar Gastos Registrados")

    col_fg1, _ = st.columns(2)
    with col_fg1:
        fecha_filtro_gasto = st.date_input("📅 Filtrar gastos por fecha:", obtener_hora_peru())

    fecha_g_str = fecha_filtro_gasto.strftime("%Y-%m-%d")
    ini_str, fin_sig_str = rango_fechas_sql(fecha_filtro_gasto, fecha_filtro_gasto)

    df_g_edit = conn.query(
        """
        SELECT id, fecha_hora, categoria, monto, metodo_pago, anotacion, registrado_por
        FROM gastos
        WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora DESC
        """,
        params=dict(ini=ini_str, fin_sig=fin_sig_str),
        ttl=0,
    )

    if df_g_edit.empty:
        st.info(f"No hay gastos registrados para la fecha {fecha_g_str}.")
        return

    df_g_edit["opcion_gasto"] = (
        "["
        + df_g_edit["fecha_hora"].astype(str)
        + "] "
        + df_g_edit["categoria"]
        + " - "
        + df_g_edit["monto"].apply(fmt_soles)
        + " (Resp: "
        + df_g_edit["registrado_por"].fillna("N/A")
        + ")"
    )

    gasto_elegido = st.selectbox("Selecciona el gasto que deseas modificar o eliminar:", df_g_edit["opcion_gasto"])
    if not gasto_elegido:
        return

    idx_g = df_g_edit[df_g_edit["opcion_gasto"] == gasto_elegido].index[0]
    g_id = int(df_g_edit.loc[idx_g, "id"])
    g_cat_actual = df_g_edit.loc[idx_g, "categoria"]
    g_monto_actual = float(df_g_edit.loc[idx_g, "monto"])
    g_metodo_actual = df_g_edit.loc[idx_g, "metodo_pago"]
    g_anot_actual = df_g_edit.loc[idx_g, "anotacion"]
    g_reg_actual = df_g_edit.loc[idx_g, "registrado_por"]

    try:
        cat_g_index = CATEGORIAS_GASTOS.index(g_cat_actual)
    except ValueError:
        cat_g_index = 0

    metodos_pago_disp = ["Efectivo", "Yape / Plin"]
    try:
        met_g_index = metodos_pago_disp.index(g_metodo_actual)
    except ValueError:
        met_g_index = 0

    st.divider()
    with st.form(f"form_editar_gasto_{g_id}"):
        st.subheader(f"Editando Gasto ID: #{g_id}")

        col_e1, col_e2 = st.columns(2)
        with col_e1:
            nuevo_cat_g = st.selectbox("Categoría de Gasto", CATEGORIAS_GASTOS, index=cat_g_index)
            nuevo_monto_g = st.number_input("Monto del Gasto (S/)", min_value=0.0, value=g_monto_actual, step=0.50, format="%.2f")
            nuevo_metodo_g = st.selectbox("Método de Pago", metodos_pago_disp, index=met_g_index)
        with col_e2:
            nuevo_reg_g = st.text_input("Registrado por", value=str(g_reg_actual) if pd.notna(g_reg_actual) else "")
            nueva_anot_g = st.text_area("Anotación / Detalle", value=str(g_anot_actual) if pd.notna(g_anot_actual) else "")

        col_btn_g1, col_btn_g2 = st.columns(2)
        with col_btn_g1:
            btn_actualizar_gasto = st.form_submit_button("💾 Guardar Cambios", type="primary")
        with col_btn_g2:
            btn_eliminar_gasto = st.form_submit_button("🗑️ Eliminar Gasto Permanentemente")

        if btn_actualizar_gasto:
            if nuevo_monto_g > 0 and nuevo_reg_g.strip():
                try:
                    with conn.session as s:
                        s.execute(
                            text(
                                """
                                UPDATE gastos
                                SET categoria = :cat, monto = :monto, metodo_pago = :met, anotacion = :anot, registrado_por = :reg
                                WHERE id = :g_id
                                """
                            ),
                            dict(
                                cat=nuevo_cat_g,
                                monto=float(nuevo_monto_g),
                                met=nuevo_metodo_g,
                                anot=nueva_anot_g.strip(),
                                reg=nuevo_reg_g.strip(),
                                g_id=g_id,
                            ),
                        )
                        s.commit()
                    flash_success(f"✅ ¡El gasto ID #{g_id} se actualizó correctamente!")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al actualizar el gasto: {e}")
            else:
                st.warning("⚠️ El monto debe ser mayor a S/ 0.00 y debes indicar quién lo registró.")

        if btn_eliminar_gasto:
            try:
                with conn.session as s:
                    s.execute(text("DELETE FROM gastos WHERE id = :g_id"), dict(g_id=g_id))
                    s.commit()
                flash_success(f"🗑️ El gasto ID #{g_id} fue eliminado correctamente.")
                st.rerun()
            except Exception as e:
                st.error(f"❌ Error al eliminar el gasto: {e}")


def vista_resumen_diario(conn):
    st.header("Resumen Diario y Balance Independiente")

    col_f1, _ = st.columns(2)
    with col_f1:
        fecha_resumen = st.date_input("📅 Selecciona la fecha para consultar el resumen:", obtener_hora_peru())

    fecha_str = fecha_resumen.strftime("%Y-%m-%d")
    ini_str, fin_sig_str = rango_fechas_sql(fecha_resumen, fecha_resumen)
    params_rango = dict(ini=ini_str, fin_sig=fin_sig_str)

    df_ventas_dia = conn.query(
        """
        SELECT * FROM ventas
        WHERE (anulada IS NULL OR anulada = FALSE)
          AND CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora DESC
        """,
        params=params_rango,
        ttl=0,
    )

    venta_efectivo_dia = float(df_ventas_dia["monto_efectivo"].fillna(0).sum()) if not df_ventas_dia.empty and "monto_efectivo" in df_ventas_dia.columns else 0.0
    venta_yape_dia = float(df_ventas_dia["monto_yape"].fillna(0).sum()) if not df_ventas_dia.empty and "monto_yape" in df_ventas_dia.columns else 0.0
    ventas_brutas_dia = float(df_ventas_dia["total"].fillna(0).sum()) if not df_ventas_dia.empty else 0.0

    df_gastos_dia = conn.query(
        """
        SELECT * FROM gastos
        WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora DESC
        """,
        params=params_rango,
        ttl=0,
    )
    gasto_efectivo_dia = float(df_gastos_dia[df_gastos_dia["metodo_pago"] == "Efectivo"]["monto"].fillna(0).sum()) if not df_gastos_dia.empty and "metodo_pago" in df_gastos_dia.columns else 0.0
    gasto_yape_dia = float(df_gastos_dia[df_gastos_dia["metodo_pago"] == "Yape / Plin"]["monto"].fillna(0).sum()) if not df_gastos_dia.empty and "metodo_pago" in df_gastos_dia.columns else 0.0
    gastos_totales_dia = float(df_gastos_dia["monto"].fillna(0).sum()) if not df_gastos_dia.empty else 0.0

    try:
        df_dev_dia = conn.query(
            """
            SELECT d.*, p.nombre AS producto_nombre, COALESCE(p.precio_compra, 0) AS costo_prod
            FROM devoluciones d
            LEFT JOIN ventas v ON d.venta_id = v.id
            LEFT JOIN productos p ON d.producto_id = p.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
              AND CAST(d.fecha_hora AS TEXT) >= :ini AND CAST(d.fecha_hora AS TEXT) < :fin_sig
            ORDER BY d.fecha_hora DESC
            """,
            params=params_rango,
            ttl=0,
        )
    except Exception:
        df_dev_dia = pd.DataFrame()

    devoluciones_dia = float(df_dev_dia["monto_reembolso"].fillna(0).sum()) if not df_dev_dia.empty else 0.0
    costo_devuelto_dia = float((df_dev_dia["cantidad"].fillna(0) * df_dev_dia["costo_prod"].fillna(0)).sum()) if not df_dev_dia.empty else 0.0

    df_det_dia = conn.query(
        """
        SELECT v.fecha_hora, dv.cantidad, COALESCE(dv.precio_compra, p.precio_compra, 0) AS costo_unitario
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        LEFT JOIN productos p ON dv.producto_id = p.id
        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
          AND CAST(v.fecha_hora AS TEXT) >= :ini AND CAST(v.fecha_hora AS TEXT) < :fin_sig
        """,
        params=params_rango,
        ttl=0,
    )
    costo_vendido_bruto = (
        float((df_det_dia["cantidad"].fillna(0) * df_det_dia["costo_unitario"].fillna(0)).sum())
        if not df_det_dia.empty
        else 0.0
    )

    ventas_netas_dia = ventas_brutas_dia - devoluciones_dia
    flujo_neto_dia = ventas_netas_dia - gastos_totales_dia
    costo_mercaderia_neto = max(costo_vendido_bruto - costo_devuelto_dia, 0.0)
    utilidad_bruta_dia = ventas_netas_dia - costo_mercaderia_neto
    margen_pct = (utilidad_bruta_dia / ventas_netas_dia * 100.0) if ventas_netas_dia > 0 else 0.0

    ganancia_efectivo = venta_efectivo_dia - gasto_efectivo_dia
    ganancia_yape = venta_yape_dia - gasto_yape_dia

    st.subheader(f"Reporte para la fecha: {fecha_str}")

    st.markdown("### Resumen General y Utilidad Real")
    renderizar_kpis_nogal(
        [
            {"label": "Ventas Brutas", "value": fmt_soles(ventas_brutas_dia), "tone": "copper"},
            {
                "label": "Devoluciones",
                "value": f"- {fmt_soles(devoluciones_dia)}" if devoluciones_dia > 0 else fmt_soles(0),
                "tone": "crimson" if devoluciones_dia > 0 else "neutral",
            },
            {"label": "Ventas Netas", "value": fmt_soles(ventas_netas_dia), "tone": "copper"},
            {"label": "Gastos Totales", "value": fmt_soles(gastos_totales_dia), "tone": "amber"},
        ]
    )
    renderizar_kpis_nogal(
        [
            {"label": "Flujo Neto de Caja", "value": fmt_soles(flujo_neto_dia), "sub": "Ventas Netas menos Gastos del día", "tone": "copper"},
            {"label": "Costo Mercadería Vendida", "value": fmt_soles(costo_mercaderia_neto), "tone": "neutral"},
            {
                "label": "Ganancia Bruta (Margen)",
                "value": fmt_soles(utilidad_bruta_dia),
                "sub": f"{margen_pct:.1f}% margen",
                "tone": "sage" if utilidad_bruta_dia >= 0 else "crimson",
            },
        ]
    )

    if devoluciones_dia > 0:
        st.info(f"🔄 Se registraron **{len(df_dev_dia)} devolución(es)** por **{fmt_soles(devoluciones_dia)}**, ya descontadas de las Ventas Netas, Flujo Neto y Margen.")

    st.divider()
    st.markdown("### Balance por Medio de Pago")
    renderizar_kpis_nogal(
        [
            {
                "label": "Balance Efectivo",
                "value": fmt_soles(ganancia_efectivo),
                "sub": f"Vendido {fmt_soles(venta_efectivo_dia)} | Gastado {fmt_soles(gasto_efectivo_dia)}",
                "tone": "sage" if ganancia_efectivo >= 0 else "crimson",
            },
            {
                "label": "Balance Yape / Plin",
                "value": fmt_soles(ganancia_yape),
                "sub": f"Vendido {fmt_soles(venta_yape_dia)} | Gastado {fmt_soles(gasto_yape_dia)}",
                "tone": "copper" if ganancia_yape >= 0 else "crimson",
            },
        ]
    )
    st.divider()

    lista_movimientos = []
    if not df_ventas_dia.empty:
        for _, row in df_ventas_dia.iterrows():
            detalle_pago = f"Efectivo: {fmt_soles(row['monto_efectivo'])} | Yape/Plin: {fmt_soles(row['monto_yape'])}"
            lista_movimientos.append(
                {
                    "fecha_hora": row["fecha_hora"],
                    "tipo": "INGRESO (Venta)",
                    "metodo_pago": row["metodo_pago"],
                    "monto": round(float(row["total"]), 2),
                    "detalle": f"Boleta #{int(row['id']):04d} — {detalle_pago}",
                }
            )

    if not df_gastos_dia.empty:
        for _, row in df_gastos_dia.iterrows():
            lista_movimientos.append(
                {
                    "fecha_hora": row["fecha_hora"],
                    "tipo": f"GASTO ({row['categoria']})",
                    "metodo_pago": row["metodo_pago"],
                    "monto": -round(float(row["monto"]), 2),
                    "detalle": row["anotacion"] if pd.notna(row["anotacion"]) else "",
                }
            )

    if not df_dev_dia.empty:
        for _, row in df_dev_dia.iterrows():
            prod_nom = row["producto_nombre"] if pd.notna(row["producto_nombre"]) else f"Prod ID {row['producto_id']}"
            motivo = row["motivo"] if pd.notna(row["motivo"]) else ""
            lista_movimientos.append(
                {
                    "fecha_hora": row["fecha_hora"],
                    "tipo": "DEVOLUCIÓN (Reembolso)",
                    "metodo_pago": "Reembolso",
                    "monto": -round(float(row["monto_reembolso"]), 2),
                    "detalle": f"Boleta #{int(row['venta_id']):04d} — {prod_nom} ({fmt_cant(row['cantidad'])}) | {motivo}",
                }
            )

    df_resumen_combinado = pd.DataFrame(lista_movimientos)

    st.subheader(f"Movimientos Registrados el {fecha_str}")
    if not df_resumen_combinado.empty:
        df_resumen_combinado["fecha_hora"] = pd.to_datetime(df_resumen_combinado["fecha_hora"])
        df_resumen_combinado = df_resumen_combinado.sort_values(by="fecha_hora", ascending=False)
        mostrar_tabla(df_resumen_combinado)

        csv_resumen = df_resumen_combinado.to_csv(index=False).encode("utf-8")
        st.download_button(
            label=f"📥 Descargar Resumen del Día - {fecha_str} (CSV)",
            data=csv_resumen,
            file_name=f"resumen_diario_{fecha_str}.csv",
            mime="text/csv",
        )
    else:
        st.info(f"No hay movimientos registrados para la fecha seleccionada ({fecha_str}). Cada día comienza limpio de manera independiente.")


def _rango_mes(anio: int, mes: int):
    f_ini = date(anio, mes, 1)
    if mes == 12:
        f_fin = date(anio + 1, 1, 1) - timedelta(days=1)
    else:
        f_fin = date(anio, mes + 1, 1) - timedelta(days=1)
    return f_ini, f_fin


def vista_reporte_fechas(conn):
    st.header("Reporte por Fechas y Cierre Mensual")
    st.caption("Consulta ventas netas, costo de mercadería, ganancia real, gastos por categoría/persona, ranking de productos y evolución diaria para cualquier mes o rango.")

    hoy = obtener_hora_peru().date()

    # Detectar meses con historial para ofrecer atajos exactos (ej: Octubre 2026)
    meses_hist = []
    try:
        df_meses = conn.query(
            """
            SELECT DISTINCT SUBSTR(CAST(fecha_hora AS TEXT), 1, 7) AS ym
            FROM ventas
            WHERE (anulada IS NULL OR anulada = FALSE)
            ORDER BY ym DESC
            """,
            ttl=0,
        )
        if not df_meses.empty:
            for ym in df_meses["ym"].dropna().tolist():
                ym_s = str(ym).strip()
                if len(ym_s) == 7 and ym_s[4] == "-":
                    meses_hist.append(ym_s)
    except Exception:
        pass

    opciones_periodo = ["Este mes", "Mes anterior", "Últimos 7 días", "Últimos 30 días"]
    mapa_mes_label = {}
    for ym_s in meses_hist:
        try:
            a, m = int(ym_s[:4]), int(ym_s[5:7])
            etq = f"Mes: {ym_s} ({MESES_ES.get(m, str(m))} {a})"
            opciones_periodo.append(etq)
            mapa_mes_label[etq] = (a, m)
        except ValueError:
            pass
    opciones_periodo.append("Rango personalizado")

    col_p1, col_p2 = st.columns([2, 1.5])
    with col_p1:
        periodo_sel = st.selectbox("📆 Período a analizar:", opciones_periodo, key="rep_periodo_sel")
    with col_p2:
        costos_fijos_extra = st.number_input(
            "🏢 Costos fijos del período (Ej. alquiler, luz) S/:",
            min_value=0.0,
            value=0.0,
            step=50.0,
            format="%.2f",
            key="rep_costos_fijos",
            help="Opcional: ingresa alquiler u otros costos fijos mensuales para ver tu Utilidad Neta Final al instante.",
        )

    if periodo_sel == "Este mes":
        f_ini, f_fin = _rango_mes(hoy.year, hoy.month)
    elif periodo_sel == "Mes anterior":
        if hoy.month == 1:
            f_ini, f_fin = _rango_mes(hoy.year - 1, 12)
        else:
            f_ini, f_fin = _rango_mes(hoy.year, hoy.month - 1)
    elif periodo_sel == "Últimos 7 días":
        f_ini, f_fin = hoy - timedelta(days=6), hoy
    elif periodo_sel == "Últimos 30 días":
        f_ini, f_fin = hoy - timedelta(days=29), hoy
    elif periodo_sel in mapa_mes_label:
        a, m = mapa_mes_label[periodo_sel]
        f_ini, f_fin = _rango_mes(a, m)
    else:
        c_d1, c_d2 = st.columns(2)
        with c_d1:
            f_ini = st.date_input("Desde:", hoy.replace(day=1), key="rep_f_ini")
        with c_d2:
            f_fin = st.date_input("Hasta:", hoy, key="rep_f_fin")

    if f_fin < f_ini:
        st.warning("⚠️ La fecha final no puede ser menor a la inicial; se ajustó el rango automáticamente.")
        f_ini, f_fin = f_fin, f_ini

    ini_str, fin_sig_str = rango_fechas_sql(f_ini, f_fin)
    params_rango = dict(ini=ini_str, fin_sig=fin_sig_str)
    st.info(f"📅 Analizando del **{f_ini.strftime('%d/%m/%Y')}** al **{f_fin.strftime('%d/%m/%Y')}**")

    df_ventas = conn.query(
        """
        SELECT id, fecha_hora, total, metodo_pago,
               COALESCE(monto_yape, 0) AS monto_yape,
               COALESCE(monto_efectivo, 0) AS monto_efectivo
        FROM ventas
        WHERE (anulada IS NULL OR anulada = FALSE)
          AND CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora ASC
        """,
        params=params_rango,
        ttl=0,
    )
    df_det = conn.query(
        """
        SELECT v.fecha_hora, dv.producto_id, p.nombre AS producto,
               COALESCE(p.categoria, 'Otros') AS categoria,
               COALESCE(p.unidad_medida, 'Unid.') AS unidad_medida,
               dv.cantidad, dv.subtotal,
               COALESCE(dv.precio_compra, p.precio_compra, 0) AS costo_unitario
        FROM detalle_ventas dv
        JOIN ventas v ON dv.venta_id = v.id
        LEFT JOIN productos p ON dv.producto_id = p.id
        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
          AND CAST(v.fecha_hora AS TEXT) >= :ini AND CAST(v.fecha_hora AS TEXT) < :fin_sig
        """,
        params=params_rango,
        ttl=0,
    )
    df_gastos = conn.query(
        """
        SELECT id, fecha_hora, categoria, monto, metodo_pago, anotacion, registrado_por
        FROM gastos
        WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        ORDER BY fecha_hora DESC
        """,
        params=params_rango,
        ttl=0,
    )
    try:
        df_dev = conn.query(
            """
            SELECT d.fecha_hora, d.cantidad, d.monto_reembolso,
                   COALESCE(p.precio_compra, 0) AS costo_prod
            FROM devoluciones d
            LEFT JOIN ventas v ON d.venta_id = v.id
            LEFT JOIN productos p ON d.producto_id = p.id
            WHERE (v.anulada IS NULL OR v.anulada = FALSE)
              AND CAST(d.fecha_hora AS TEXT) >= :ini AND CAST(d.fecha_hora AS TEXT) < :fin_sig
            """,
            params=params_rango,
            ttl=0,
        )
    except Exception:
        df_dev = pd.DataFrame()
    df_compras = conn.query(
        """
        SELECT fecha_hora, costo_total
        FROM compras
        WHERE CAST(fecha_hora AS TEXT) >= :ini AND CAST(fecha_hora AS TEXT) < :fin_sig
        """,
        params=params_rango,
        ttl=0,
    )

    n_boletas = int(len(df_ventas))
    ventas_brutas = float(df_ventas["total"].fillna(0).sum()) if not df_ventas.empty else 0.0
    v_efectivo = float(df_ventas["monto_efectivo"].fillna(0).sum()) if not df_ventas.empty else 0.0
    v_yape = float(df_ventas["monto_yape"].fillna(0).sum()) if not df_ventas.empty else 0.0

    devoluciones_tot = float(df_dev["monto_reembolso"].fillna(0).sum()) if not df_dev.empty else 0.0
    costo_dev = float((df_dev["cantidad"].fillna(0) * df_dev["costo_prod"].fillna(0)).sum()) if not df_dev.empty else 0.0

    costo_bruto = float((df_det["cantidad"].fillna(0) * df_det["costo_unitario"].fillna(0)).sum()) if not df_det.empty else 0.0
    costo_mercaderia = max(costo_bruto - costo_dev, 0.0)

    ventas_netas = ventas_brutas - devoluciones_tot
    ganancia_bruta = ventas_netas - costo_mercaderia
    margen_pct = (ganancia_bruta / ventas_netas * 100.0) if ventas_netas > 0 else 0.0

    gastos_totales = float(df_gastos["monto"].fillna(0).sum()) if not df_gastos.empty else 0.0
    g_efectivo = float(df_gastos[df_gastos["metodo_pago"] == "Efectivo"]["monto"].fillna(0).sum()) if not df_gastos.empty else 0.0
    g_yape = float(df_gastos[df_gastos["metodo_pago"] == "Yape / Plin"]["monto"].fillna(0).sum()) if not df_gastos.empty else 0.0
    compras_totales = float(df_compras["costo_total"].fillna(0).sum()) if not df_compras.empty else 0.0

    utilidad_neta = ganancia_bruta - gastos_totales - float(costos_fijos_extra)
    flujo_caja = ventas_netas - gastos_totales - float(costos_fijos_extra)

    # KPIs Ejecutivos
    renderizar_kpis_nogal(
        [
            {"label": f"Ventas Brutas ({n_boletas} bol.)", "value": fmt_soles(ventas_brutas), "tone": "copper"},
            {
                "label": "Devoluciones",
                "value": fmt_soles(devoluciones_tot),
                "tone": "crimson" if devoluciones_tot > 0 else "neutral",
            },
            {"label": "Ventas Netas", "value": fmt_soles(ventas_netas), "tone": "copper"},
            {"label": "Costo Mercadería Vendida", "value": fmt_soles(costo_mercaderia), "tone": "neutral"},
        ]
    )
    renderizar_kpis_nogal(
        [
            {"label": "Ganancia Bruta (Margen)", "value": fmt_soles(ganancia_bruta), "sub": f"{margen_pct:.1f}% margen", "tone": "sage"},
            {"label": "Gastos Operativos", "value": fmt_soles(gastos_totales + float(costos_fijos_extra)), "tone": "amber"},
            {
                "label": "Utilidad Neta Real",
                "value": fmt_soles(utilidad_neta),
                "sub": "Ganancia bruta menos gastos",
                "tone": "sage" if utilidad_neta >= 0 else "crimson",
            },
            {
                "label": "Flujo Neto de Caja",
                "value": fmt_soles(flujo_caja),
                "sub": f"Compras reposición: {fmt_soles(compras_totales)}",
                "tone": "copper" if flujo_caja >= 0 else "crimson",
            },
        ]
    )

    if compras_totales > 0:
        st.caption(f"📥 Inversión adicional registrada en **Compras / Reposición de Stock** durante este período: **{fmt_soles(compras_totales)}** (ingresó como inventario, por eso no se descuenta como gasto operativo).")

    st.divider()
    st.subheader("Resumen por Medio de Pago")
    renderizar_kpis_nogal(
        [
            {
                "label": "Balance Efectivo",
                "value": fmt_soles(v_efectivo - g_efectivo),
                "sub": f"Ingresos {fmt_soles(v_efectivo)} | Gastos {fmt_soles(g_efectivo)}",
                "tone": "sage" if (v_efectivo - g_efectivo) >= 0 else "crimson",
            },
            {
                "label": "Balance Yape / Plin",
                "value": fmt_soles(v_yape - g_yape),
                "sub": f"Ingresos {fmt_soles(v_yape)} | Gastos {fmt_soles(g_yape)}",
                "tone": "copper" if (v_yape - g_yape) >= 0 else "crimson",
            },
        ]
    )

    tab_dias, tab_prods, tab_gastos = st.tabs([
        "Evolución Día por Día",
        "Productos Más Vendidos y Rentables",
        "Desglose de Gastos",
    ])

    # Preparar tabla diaria
    with tab_dias:
        def _serie_dia(df, col_val):
            if df.empty:
                return pd.Series(dtype=float)
            tmp = df.copy()
            tmp["_d"] = pd.to_datetime(tmp["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
            return tmp.groupby("_d")[col_val].sum()

        s_bol = pd.Series(dtype=int)
        if not df_ventas.empty:
            tmp_v = df_ventas.copy()
            tmp_v["_d"] = pd.to_datetime(tmp_v["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
            s_bol = tmp_v.groupby("_d")["id"].count()

        s_vb = _serie_dia(df_ventas, "total")
        s_dev = _serie_dia(df_dev, "monto_reembolso")
        s_gas = _serie_dia(df_gastos, "monto")
        if not df_det.empty:
            tmp_det = df_det.copy()
            tmp_det["_d"] = pd.to_datetime(tmp_det["fecha_hora"], errors="coerce").dt.strftime("%Y-%m-%d")
            tmp_det["_costo"] = tmp_det["cantidad"].fillna(0) * tmp_det["costo_unitario"].fillna(0)
            s_costo = tmp_det.groupby("_d")["_costo"].sum()
        else:
            s_costo = pd.Series(dtype=float)

        todos_dias = sorted(set(s_vb.index) | set(s_dev.index) | set(s_gas.index), reverse=False)
        if not todos_dias:
            st.info("No hay movimientos registrados en este rango de fechas.")
        else:
            filas_dias = []
            for d_str in todos_dias:
                vb = float(s_vb.get(d_str, 0.0))
                dv = float(s_dev.get(d_str, 0.0))
                vn = vb - dv
                cs = float(s_costo.get(d_str, 0.0))
                gb = vn - cs
                gs = float(s_gas.get(d_str, 0.0))
                filas_dias.append(
                    {
                        "Fecha": d_str,
                        "Boletas": int(s_bol.get(d_str, 0)),
                        "Ventas Brutas": round(vb, 2),
                        "Devoluciones": round(dv, 2),
                        "Ventas Netas": round(vn, 2),
                        "Costo Mercadería": round(cs, 2),
                        "Ganancia Bruta": round(gb, 2),
                        "Gastos": round(gs, 2),
                        "Utilidad Día": round(gb - gs, 2),
                    }
                )
            df_dias = pd.DataFrame(filas_dias)
            chart_df = df_dias.set_index("Fecha")[["Ventas Netas", "Ganancia Bruta", "Gastos"]]
            st.bar_chart(chart_df)
            df_dias_ord = df_dias.sort_values(by="Fecha", ascending=False).reset_index(drop=True)
            df_dias_vista = pd.DataFrame(
                {
                    "Fecha": df_dias_ord["Fecha"],
                    "Boletas": df_dias_ord["Boletas"],
                    "Ventas Brutas": df_dias_ord["Ventas Brutas"].apply(fmt_soles),
                    "Devoluciones": df_dias_ord["Devoluciones"].apply(fmt_soles),
                    "Ventas Netas": df_dias_ord["Ventas Netas"].apply(fmt_soles),
                    "Costo Mercadería": df_dias_ord["Costo Mercadería"].apply(fmt_soles),
                    "Ganancia Bruta": df_dias_ord["Ganancia Bruta"].apply(fmt_soles),
                    "Gastos": df_dias_ord["Gastos"].apply(fmt_soles),
                    "Utilidad Día": df_dias_ord["Utilidad Día"].apply(fmt_soles),
                }
            )
            mostrar_tabla(df_dias_vista)
            st.download_button(
                label="📥 Descargar Evolución Diaria (CSV)",
                data=df_dias_ord.to_csv(index=False).encode("utf-8"),
                file_name=f"reporte_diario_{f_ini}_{f_fin}.csv",
                mime="text/csv",
                key="dl_rep_dias",
            )

    with tab_prods:
        if df_det.empty:
            st.info("No hubo ventas de productos en este período.")
        else:
            tmp_p = df_det.copy()
            tmp_p["costo_linea"] = tmp_p["cantidad"].fillna(0) * tmp_p["costo_unitario"].fillna(0)
            df_top_p = (
                tmp_p.groupby(["producto", "categoria", "unidad_medida"], dropna=False)
                .agg(
                    unidades=("cantidad", "sum"),
                    ingresos=("subtotal", "sum"),
                    costo_est=("costo_linea", "sum"),
                )
                .reset_index()
            )
            df_top_p["ganancia"] = df_top_p["ingresos"] - df_top_p["costo_est"]
            df_top_p["margen_pct"] = df_top_p.apply(
                lambda r: round(float(r["ganancia"]) / float(r["ingresos"]) * 100.0, 1) if float(r["ingresos"]) > 0 else 0.0,
                axis=1,
            )
            df_top_p = df_top_p.sort_values(by="ingresos", ascending=False).reset_index(drop=True)
            df_top_csv = pd.DataFrame(
                {
                    "Producto": df_top_p["producto"],
                    "Categoría": df_top_p["categoria"],
                    "Unidad": df_top_p["unidad_medida"],
                    "Cant. Vendida": df_top_p["unidades"].apply(fmt_cant),
                    "Ingresos (S/)": df_top_p["ingresos"].round(2),
                    "Costo Est. (S/)": df_top_p["costo_est"].round(2),
                    "Ganancia (S/)": df_top_p["ganancia"].round(2),
                    "Margen %": df_top_p["margen_pct"],
                }
            )
            df_top_vista = pd.DataFrame(
                {
                    "Producto": df_top_p["producto"],
                    "Categoría": df_top_p["categoria"],
                    "Unidad": df_top_p["unidad_medida"],
                    "Cant. Vendida": df_top_p["unidades"].apply(fmt_cant),
                    "Ingresos": df_top_p["ingresos"].apply(fmt_soles),
                    "Costo Est.": df_top_p["costo_est"].apply(fmt_soles),
                    "Ganancia": df_top_p["ganancia"].apply(fmt_soles),
                    "Margen %": df_top_p["margen_pct"].apply(lambda v: f"{float(v):.1f}%"),
                }
            )
            mostrar_tabla(df_top_vista)
            st.download_button(
                label="📥 Descargar Ranking de Productos (CSV)",
                data=df_top_csv.to_csv(index=False).encode("utf-8"),
                file_name=f"ranking_productos_{f_ini}_{f_fin}.csv",
                mime="text/csv",
                key="dl_rep_prods",
            )

    with tab_gastos:
        if df_gastos.empty:
            st.info("No se registraron gastos operativos en este período.")
        else:
            col_gd1, col_gd2 = st.columns(2)
            with col_gd1:
                st.markdown("**📂 Gastos por Categoría**")
                df_g_cat = (
                    df_gastos.groupby("categoria", dropna=False)["monto"]
                    .agg(Movimientos="count", Total="sum")
                    .reset_index()
                    .sort_values(by="Total", ascending=False)
                )
                df_g_cat["% del Total"] = df_g_cat["Total"].apply(
                    lambda x: f"{(float(x) / gastos_totales * 100.0):.1f}%" if gastos_totales > 0 else "0.0%"
                )
                df_g_cat["Total"] = df_g_cat["Total"].apply(fmt_soles)
                df_g_cat = df_g_cat.rename(columns={"categoria": "Categoría"})
                mostrar_tabla(df_g_cat)
            with col_gd2:
                st.markdown("**👤 Gastos por Responsable**")
                tmp_gr = df_gastos.copy()
                tmp_gr["registrado_por"] = tmp_gr["registrado_por"].fillna("Sin especificar").replace("", "Sin especificar")
                df_g_resp = (
                    tmp_gr.groupby("registrado_por")["monto"]
                    .agg(Movimientos="count", Total="sum")
                    .reset_index()
                    .sort_values(by="Total", ascending=False)
                )
                df_g_resp["Total"] = df_g_resp["Total"].apply(fmt_soles)
                df_g_resp = df_g_resp.rename(columns={"registrado_por": "Responsable"})
                mostrar_tabla(df_g_resp)

            st.markdown("**📋 Detalle Completo de Gastos del Período**")
            df_g_det_vista = df_gastos.copy()
            if "monto" in df_g_det_vista.columns:
                df_g_det_vista["monto"] = df_g_det_vista["monto"].apply(fmt_soles)
            mostrar_tabla(df_g_det_vista)


def vista_faltantes(conn):
    st.header("Apuntar y Gestionar Productos Faltantes")

    with st.form("form_faltante"):
        st.subheader("Anotar nuevo producto que falta")
        col_f1, col_f2 = st.columns(2)
        with col_f1:
            nombre_faltante = st.text_input("Nombre del producto o material que falta")
            cantidad_sug = st.text_input("Cantidad aproximada / Observación (Ej: 5.5 unidades)")
            cat_faltante = st.selectbox("Categoría del Faltante", CATEGORIAS_DISPONIBLES)
        with col_f2:
            persona_apunto = st.text_input("Tu nombre (¿Quién anota este faltante?)")
            motivo_falta = st.text_input("Motivo (Ej: Se agotó, cliente pidió más)")
            prioridad_faltante = st.slider("Prioridad (1 = Baja, 5 = Urgente)", min_value=1, max_value=5, value=3)

        btn_guardar_faltante = st.form_submit_button("📌 Guardar en la Lista de Faltantes", type="primary")
        if btn_guardar_faltante:
            if nombre_faltante.strip() and persona_apunto.strip():
                try:
                    fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                    with conn.session as s:
                        s.execute(
                            text(
                                """
                                INSERT INTO productos_faltantes (nombre_producto, cantidad_sugerida, motivo, apuntado_por, fecha_hora, categoria, prioridad)
                                VALUES (:nom, :cant, :mot, :per, :f_h, :cat, :prio)
                                """
                            ),
                            dict(
                                nom=nombre_faltante.strip(),
                                cant=cantidad_sug.strip(),
                                mot=motivo_falta.strip(),
                                per=persona_apunto.strip(),
                                f_h=fecha_ahora,
                                cat=cat_faltante,
                                prio=int(prioridad_faltante),
                            ),
                        )
                        s.commit()
                    flash_success(f"✅ '{nombre_faltante.strip()}' fue agregado a la lista de faltantes correctamente.")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al guardar el producto faltante: {e}")
            else:
                st.warning("⚠️ Por favor, completa al menos el 'Nombre del producto' y 'Tu nombre'.")

    st.divider()
    st.subheader("Lista Actual de Productos Faltantes")

    col_filt_1, col_filt_2 = st.columns(2)
    with col_filt_1:
        cat_filtro_faltantes = st.selectbox(
            "📂 Filtrar lista por categoría:",
            ["Todas las Categorías"] + CATEGORIAS_DISPONIBLES,
            key="filtro_f",
        )
    with col_filt_2:
        filtro_prioridad = st.slider("🔍 Filtrar por Prioridad mínima:", min_value=1, max_value=5, value=1, key="slider_filtro_prio")

    query_faltantes = "SELECT * FROM productos_faltantes WHERE 1=1"
    params_falt = {"prio": int(filtro_prioridad)}
    if cat_filtro_faltantes != "Todas las Categorías":
        query_faltantes += " AND categoria = :cat"
        params_falt["cat"] = cat_filtro_faltantes
    query_faltantes += " AND prioridad >= :prio"
    query_faltantes += " ORDER BY prioridad DESC, fecha_hora DESC"

    df_faltantes = conn.query(query_faltantes, params=params_falt, ttl=0)

    if df_faltantes.empty:
        st.info("🎉 ¡Excelente noticia! No hay ningún producto faltante anotado con este filtro de prioridad.")
        return

    mostrar_tabla(df_faltantes)
    st.markdown("---")
    st.subheader("Marcar como Solucionado / Eliminar Faltante")
    df_faltantes["opcion_eliminar_faltante"] = (
        "["
        + df_faltantes["fecha_hora"].astype(str)
        + "] "
        + df_faltantes["nombre_producto"]
        + " (Prio: "
        + df_faltantes["prioridad"].astype(str)
        + ") - "
        + df_faltantes["apuntado_por"].fillna("")
    )
    faltante_a_borrar = st.selectbox(
        "Selecciona el faltante que ya compraste o deseas quitar de la lista:",
        df_faltantes["opcion_eliminar_faltante"],
    )
    if st.button("❌ Eliminar de la lista de faltantes"):
        idx_f = df_faltantes[df_faltantes["opcion_eliminar_faltante"] == faltante_a_borrar].index[0]
        id_f_borrar = df_faltantes.loc[idx_f, "id"]
        try:
            with conn.session as s:
                s.execute(text("DELETE FROM productos_faltantes WHERE id = :f_id"), dict(f_id=int(id_f_borrar)))
                s.commit()
            flash_success("✅ El producto fue eliminado de la lista de faltantes con éxito.")
            st.rerun()
        except Exception as e:
            st.error(f"❌ Error al eliminar el registro: {e}")
