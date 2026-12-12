import math
import re

import pandas as pd
from sqlalchemy import text
import streamlit as st

from modules.db_helpers import (
    _limpiar_proveedor_nombre,
    asegurar_tabla_consultas,
    asegurar_tabla_lista_final,
    asegurar_tabla_producto_proveedores,
    guardar_items_en_lista_final,
    obtener_mapa_proveedores_producto,
)
from modules.estilos import renderizar_kpis_nogal
from modules.ia_gemini import (
    analizar_boleta_con_gemini,
    calcular_metricas_rotacion_productos,
    construir_contexto_asistente,
    generar_informe_compras_ia,
    generar_recomendaciones_coyuntura_ia,
    interpretar_dictado_lista_final,
    obtener_gemini_api_key,
    optimizar_sugerencias_proveedor_ia,
    procesar_instruccion_asistente,
)
from modules.utils import (
    CATEGORIAS_DISPONIBLES,
    CATEGORIAS_GASTOS,
    buscar_producto_similar,
    fmt_cant,
    fmt_soles,
    mostrar_tabla,
    normalizar_texto,
    obtener_hora_peru,
)


def vista_consultas_y_listas(conn):
    st.header("Demanda de Clientes, Informe IA y Listas de Compra")
    asegurar_tabla_consultas(conn)
    asegurar_tabla_lista_final(conn)

    if "consulta_success_msg" in st.session_state:
        st.success(st.session_state.pop("consulta_success_msg"))
    if "lista_final_msg" in st.session_state:
        st.success(st.session_state.pop("lista_final_msg"))

    tab_consultas, tab_informe_ia, tab_listas_prov, tab_coyuntura, tab_lista_final = st.tabs([
        "Preguntan y No Hay",
        "Informe IA",
        "Sugerencias x Proveedor",
        "Por Coyuntura",
        "Mi Lista Final",
    ])

    # TAB 1: LO QUE PREGUNTAN LOS CLIENTES Y NO HAY
    with tab_consultas:
        st.subheader("Registrar producto que preguntó un cliente y no hay")
        st.caption("Anota rápido lo que piden en mostrador. Si otro cliente vuelve a preguntar por lo mismo, solo pulsa **+1** en la lista de abajo.")

        with st.form("form_consulta_cliente"):
            col_cc1, col_cc2 = st.columns(2)
            with col_cc1:
                prod_preg = st.text_input("¿Qué producto preguntó el cliente?", placeholder='Ej: Broca concreto 3/8, Silicona transparente, Tubo PVC 6"')
                cat_preg = st.selectbox("Categoría", CATEGORIAS_DISPONIBLES)
                cant_preg = st.text_input("Cantidad aproximada que pidió (Opcional)", placeholder="Ej: 2 unidades, 1 caja")
            with col_cc2:
                reg_por_preg = st.text_input("¿Quién anotó? (Opcional)", placeholder="Ej: Luis, Percy...")
                precio_ref_preg = st.text_input("Precio de referencia / marca pedida (Opcional)", placeholder="Ej: Pavco, S/ 15 aprox.")
                obs_preg = st.text_input("Observación (Opcional)", placeholder="Ej: Dijo que volverá el lunes")

            btn_guardar_consulta = st.form_submit_button("💾 Guardar Consulta de Cliente", type="primary")
            if btn_guardar_consulta:
                if prod_preg.strip():
                    try:
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        with conn.session as s:
                            s.execute(
                                text(
                                    """
                                    INSERT INTO consultas_clientes
                                        (producto_consultado, categoria, cantidad_preguntada, precio_referencia, observacion, registrado_por, veces_preguntado, atendido, fecha_hora)
                                    VALUES (:prod, :cat, :cant, :pref, :obs, :reg, 1, FALSE, :f_h)
                                    """
                                ),
                                dict(
                                    prod=prod_preg.strip(),
                                    cat=cat_preg,
                                    cant=cant_preg.strip(),
                                    pref=precio_ref_preg.strip(),
                                    obs=obs_preg.strip(),
                                    reg=reg_por_preg.strip(),
                                    f_h=fecha_ahora,
                                ),
                            )
                            s.commit()
                        st.session_state["consulta_success_msg"] = f"✅ Se anotó la consulta: **{prod_preg.strip()}**."
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Error al guardar la consulta: {e}")
                else:
                    st.warning("⚠️ Escribe qué producto preguntó el cliente.")

        st.divider()
        st.subheader("Demanda Registrada (Ordenada por lo más preguntado)")

        col_fc1, col_fc2 = st.columns([2, 1])
        with col_fc1:
            cat_filtro_cc = st.selectbox("📂 Filtrar por categoría:", ["Todas las Categorías"] + CATEGORIAS_DISPONIBLES, key="filtro_cc_cat")
        with col_fc2:
            mostrar_atendidos_cc = st.checkbox("Mostrar ya conseguidos", value=False, key="mostrar_atendidos_cc")

        query_cc = "SELECT * FROM consultas_clientes WHERE 1=1"
        params_cc = {}
        if not mostrar_atendidos_cc:
            query_cc += " AND (atendido IS NULL OR atendido = FALSE)"
        if cat_filtro_cc != "Todas las Categorías":
            query_cc += " AND categoria = :cat"
            params_cc["cat"] = cat_filtro_cc
        query_cc += " ORDER BY veces_preguntado DESC, fecha_hora DESC"

        df_cc = conn.query(query_cc, params=params_cc, ttl=0)

        if df_cc.empty:
            st.info("Todavía no hay consultas de clientes registradas con este filtro.")
        else:
            col_m1, col_m2 = st.columns(2)
            col_m1.metric("Productos distintos consultados", f"{len(df_cc)}")
            col_m2.metric("Total de preguntas acumuladas", f"{int(df_cc['veces_preguntado'].fillna(1).sum())}")

            for _, row in df_cc.iterrows():
                cid = int(row["id"])
                veces = int(row["veces_preguntado"]) if pd.notna(row["veces_preguntado"]) else 1
                esta_atendido = bool(row["atendido"]) if pd.notna(row["atendido"]) else False
                estado_txt = "✅ Conseguido" if esta_atendido else f"🔥 {veces}x preguntado"

                with st.container(border=True):
                    c1, c2, c3, c4 = st.columns([4.2, 1.2, 1.3, 0.9])
                    with c1:
                        st.markdown(f"**{row['producto_consultado']}**  —  `{row['categoria'] or 'Otros'}`  |  {estado_txt}")
                        detalles = []
                        if row["cantidad_preguntada"]:
                            detalles.append(f"Cant: {row['cantidad_preguntada']}")
                        if row["precio_referencia"]:
                            detalles.append(f"Ref: {row['precio_referencia']}")
                        if row["observacion"]:
                            detalles.append(f"Obs: {row['observacion']}")
                        if row["registrado_por"]:
                            detalles.append(f"Por: {row['registrado_por']}")
                        detalles.append(f"Última vez: {row['fecha_hora']}")
                        st.caption(" | ".join(detalles))
                    with c2:
                        if not esta_atendido and st.button("➕ +1 vez", key=f"cc_plus_{cid}", help="Sumar otra consulta del mismo producto"):
                            fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                            with conn.session as s:
                                s.execute(
                                    text("UPDATE consultas_clientes SET veces_preguntado = COALESCE(veces_preguntado, 1) + 1, fecha_hora = :f_h WHERE id = :cid"),
                                    dict(f_h=fecha_ahora, cid=cid),
                                )
                                s.commit()
                            st.rerun()
                    with c3:
                        if not esta_atendido:
                            if st.button("✅ Conseguido", key=f"cc_done_{cid}"):
                                with conn.session as s:
                                    s.execute(text("UPDATE consultas_clientes SET atendido = TRUE WHERE id = :cid"), dict(cid=cid))
                                    s.commit()
                                st.rerun()
                        else:
                            if st.button("↩️ Reabrir", key=f"cc_reopen_{cid}"):
                                with conn.session as s:
                                    s.execute(text("UPDATE consultas_clientes SET atendido = FALSE WHERE id = :cid"), dict(cid=cid))
                                    s.commit()
                                st.rerun()
                    with c4:
                        if st.button("🗑️", key=f"cc_del_{cid}", help="Eliminar registro"):
                            with conn.session as s:
                                s.execute(text("DELETE FROM consultas_clientes WHERE id = :cid"), dict(cid=cid))
                                s.commit()
                            st.rerun()

    # TAB 2: INFORME IA (GEMINI) - QUÉ CONVIENE COMPRAR
    with tab_informe_ia:
        st.subheader("Informe Inteligente: ¿Qué te conviene comprar?")
        st.caption("Cruza **lo que preguntan tus clientes**, tus **productos más vendidos y con mejor margen**, tus **faltantes** y tu **stock bajo** usando Gemini.")

        api_key_guardada = obtener_gemini_api_key()
        if api_key_guardada:
            st.success("🔑 Gemini API Key cargada correctamente desde `secrets.toml`.")
            api_key_inf = api_key_guardada
        else:
            api_key_inf = st.text_input("🔑 Ingresa tu Gemini API Key:", type="password", key="api_key_informe_ia").strip()

        col_ia1, col_ia2 = st.columns([2.2, 1.3])
        with col_ia1:
            nota_presupuesto = st.text_input(
                "🎯 Indicación o presupuesto opcional para el informe:",
                placeholder="Ej: Tengo S/ 600 para invertir esta semana, prioriza Gasfitería y Electricidad",
                key="nota_informe_ia",
            )
        with col_ia2:
            modelo_inf = st.selectbox(
                "Modelo Gemini:",
                ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
                index=0,
                key="modelo_informe_ia",
            )

        if st.button("🚀 Generar Informe de Compras con Gemini", type="primary", disabled=not bool(api_key_inf)):
            with st.spinner("Analizando tus ventas, márgenes, stock bajo y consultas de clientes con Gemini..."):
                try:
                    df_c_pend = conn.query(
                        "SELECT * FROM consultas_clientes WHERE (atendido IS NULL OR atendido = FALSE) ORDER BY veces_preguntado DESC, fecha_hora DESC",
                        ttl=0,
                    )
                    df_f_pend = conn.query(
                        "SELECT * FROM productos_faltantes ORDER BY prioridad DESC, fecha_hora DESC",
                        ttl=0,
                    )
                    df_top_v = conn.query(
                        """
                        SELECT p.nombre, p.categoria, p.unidad_medida, p.stock,
                               SUM(dv.cantidad) AS unidades_vendidas,
                               SUM(dv.subtotal) AS ingresos,
                               SUM(dv.subtotal - (dv.cantidad * COALESCE(dv.precio_compra, p.precio_compra, 0))) AS ganancia_est
                        FROM detalle_ventas dv
                        JOIN ventas v ON dv.venta_id = v.id
                        JOIN productos p ON dv.producto_id = p.id
                        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
                        GROUP BY p.id, p.nombre, p.categoria, p.unidad_medida, p.stock
                        ORDER BY ingresos DESC
                        """,
                        ttl=0,
                    )
                    df_cat_v = conn.query(
                        """
                        SELECT COALESCE(p.categoria, 'Otros') AS categoria,
                               COUNT(dv.id) AS num_ventas,
                               SUM(dv.subtotal) AS ingresos,
                               SUM(dv.subtotal - (dv.cantidad * COALESCE(dv.precio_compra, p.precio_compra, 0))) AS ganancia_est
                        FROM detalle_ventas dv
                        JOIN ventas v ON dv.venta_id = v.id
                        JOIN productos p ON dv.producto_id = p.id
                        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
                        GROUP BY COALESCE(p.categoria, 'Otros')
                        ORDER BY ingresos DESC
                        """,
                        ttl=0,
                    )
                    df_sb = conn.query(
                        """
                        SELECT p.nombre, p.categoria, p.stock, COALESCE(p.stock_ideal, 0) AS stock_ideal,
                               p.precio_compra, pr.nombre AS proveedor
                        FROM productos p
                        LEFT JOIN proveedores pr ON p.proveedor_id = pr.id
                        WHERE UPPER(p.nombre) NOT LIKE '%[INACTIVO]%'
                          AND ((COALESCE(p.stock_ideal, 0) > 0 AND p.stock <= p.stock_ideal) OR p.stock <= 0)
                        ORDER BY p.stock ASC
                        """,
                        ttl=0,
                    )

                    informe_md = generar_informe_compras_ia(
                        df_c_pend, df_f_pend, df_top_v, df_cat_v, df_sb, nota_presupuesto, api_key_inf, modelo=modelo_inf
                    )
                    st.session_state["informe_compras_ia"] = informe_md
                    st.session_state["informe_compras_fecha"] = obtener_hora_peru().strftime("%Y-%m-%d %H:%M")
                except Exception as e:
                    st.error(f"❌ Error al generar el informe con Gemini: {e}")

        if st.session_state.get("informe_compras_ia"):
            st.divider()
            fecha_inf = st.session_state.get("informe_compras_fecha", "")
            st.caption(f"🕒 Informe generado el {fecha_inf}")
            st.markdown(st.session_state["informe_compras_ia"])
            st.download_button(
                label="📥 Descargar Informe (.md)",
                data=st.session_state["informe_compras_ia"].encode("utf-8"),
                file_name=f"informe_compras_ia_{obtener_hora_peru().strftime('%Y-%m-%d')}.md",
                mime="text/markdown",
            )

    # TAB 3: LISTAS DE COMPRA ORDENADAS POR PROVEEDOR (+ ROTACIÓN E IA GEMINI)
    with tab_listas_prov:
        st.subheader("Listas de Compra Ordenadas por Proveedor")
        st.caption("Analiza qué tan rápido rota cada producto, cuántos días de stock te quedan y optimiza tus pedidos por proveedor con **Gemini IA** o con las alertas clásicas de stock ideal.")

        def _filas_df_a_lista_final(df_sub):
            items_out = []
            for _, rr in df_sub.iterrows():
                pid_o = int(rr["producto_id"]) if pd.notna(rr["producto_id"]) else None
                prid_o = int(rr["proveedor_id"]) if pd.notna(rr["proveedor_id"]) else None
                items_out.append(
                    {
                        "producto_id": pid_o,
                        "nombre_producto": rr["producto"],
                        "codigo_interno": rr["codigo"],
                        "unidad_medida": rr["unidad"],
                        "cantidad": float(rr["cantidad_sugerida"]),
                        "cantidad_texto": rr["cantidad_texto"],
                        "costo_unitario": float(rr["costo_unitario"]),
                        "proveedor_id": prid_o,
                        "proveedor_nombre": _limpiar_proveedor_nombre(rr["proveedor"]),
                        "proveedor_telefono": rr["telefono"],
                        "proveedor_contacto": rr["contacto"],
                        "es_registrado": int(rr["es_registrado"]),
                    }
                )
            return items_out

        api_key_guardada_lp = obtener_gemini_api_key()
        with st.container(border=True):
            st.markdown("#### 🤖 Optimización Inteligente por Rotación y Cobertura (Gemini IA)")
            if api_key_guardada_lp:
                api_key_lp = api_key_guardada_lp
            else:
                api_key_lp = st.text_input("🔑 Ingresa tu Gemini API Key:", type="password", key="api_key_lp_ia").strip()

            c_rot1, c_rot2, c_rot3, c_rot4 = st.columns(4)
            with c_rot1:
                mapa_ventanas = {
                    "Últimos 30 días activos": 30,
                    "Últimos 60 días activos": 60,
                    "Todo el historial": 0,
                }
                ventana_sel = st.selectbox(
                    "📊 Historial a analizar:",
                    list(mapa_ventanas.keys()),
                    index=1,
                    key="lp_ventana_rot",
                )
                ventana_dias_val = mapa_ventanas[ventana_sel]
            with c_rot2:
                dias_cubrir = st.selectbox(
                    "🗓️ Días de stock a cubrir:",
                    [7, 15, 21, 30],
                    index=1,
                    key="lp_dias_cubrir",
                )
            with c_rot3:
                presupuesto_lp = st.number_input(
                    "💰 Presupuesto máx. S/ (0 = libre):",
                    min_value=0.0,
                    value=0.0,
                    step=50.0,
                    format="%.2f",
                    key="lp_presupuesto",
                )
            with c_rot4:
                criterio_lp = st.selectbox(
                    "🎯 Criterio:",
                    [
                        "⚖️ Equilibrado (Rotación + Urgencia)",
                        "💰 Máxima Ganancia y Margen",
                        "🚨 Solo Urgentes por Agotarse",
                    ],
                    key="lp_criterio",
                )

            rot_data = calcular_metricas_rotacion_productos(
                conn,
                ventana_dias=ventana_dias_val,
                dias_cobertura_obj=int(dias_cubrir),
            )
            df_metricas_rot = rot_data["df_metricas"]
            proveedores_unicos_rot = sorted(
                df_metricas_rot["proveedor"].unique().tolist(),
                key=lambda x: (x.startswith("⚠️"), x.lower()),
            ) if not df_metricas_rot.empty else []

            c_ia_p1, c_ia_p2 = st.columns([2, 1.3])
            with c_ia_p1:
                prov_filtro_lp = st.selectbox(
                    "🤝 Filtrar por proveedor específico:",
                    ["Todos los Proveedores"] + proveedores_unicos_rot,
                    key="filtro_lp_prov",
                )
            with c_ia_p2:
                modelo_lp_ia = st.selectbox(
                    "⚙️ Modelo Gemini:",
                    ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
                    index=0,
                    key="modelo_lp_ia",
                )

            nota_hist = " (ajustado a la última fecha con ventas)" if rot_data["es_ref_historica"] else ""
            st.caption(
                f"📊 Velocidad de rotación calculada sobre **{rot_data['dias_base']} días** "
                f"({rot_data['fecha_ini'].strftime('%d/%m/%Y')} al {rot_data['fecha_ref'].strftime('%d/%m/%Y')}){nota_hist}."
            )

            if st.button(
                "🚀 Generar Sugerencias Optimizadas con Gemini IA",
                type="primary",
                disabled=not bool(api_key_lp),
                key="btn_generar_sug_prov_ia",
            ):
                with st.spinner("Calculando velocidad de venta, cobertura y optimizando pedido por proveedor con Gemini..."):
                    try:
                        df_falt_ia = conn.query("SELECT * FROM productos_faltantes ORDER BY prioridad DESC, fecha_hora DESC", ttl=0)
                        df_cons_ia = conn.query(
                            "SELECT * FROM consultas_clientes WHERE (atendido IS NULL OR atendido = FALSE) ORDER BY veces_preguntado DESC, fecha_hora DESC",
                            ttl=0,
                        )
                        df_provs_ia = conn.query("SELECT id, nombre, telefono, contacto FROM proveedores ORDER BY nombre ASC", ttl=0)
                        res_ia_opt = optimizar_sugerencias_proveedor_ia(
                            df_metricas=df_metricas_rot,
                            df_faltantes=df_falt_ia,
                            df_consultas=df_cons_ia,
                            df_proveedores=df_provs_ia,
                            dias_cobertura_obj=int(dias_cubrir),
                            presupuesto_max=float(presupuesto_lp),
                            criterio=criterio_lp,
                            prov_filtro=prov_filtro_lp,
                            api_key=api_key_lp,
                            modelo=modelo_lp_ia,
                        )
                        res_ia_opt["meta"] = {
                            "fecha": obtener_hora_peru().strftime("%Y-%m-%d %H:%M"),
                            "dias_cubrir": int(dias_cubrir),
                            "presupuesto": float(presupuesto_lp),
                            "criterio": criterio_lp,
                            "prov_filtro": prov_filtro_lp,
                        }
                        st.session_state["sug_prov_ia_res"] = res_ia_opt
                    except Exception as e:
                        st.error(f"❌ Error al optimizar sugerencias con Gemini: {e}")

        res_opt_ia = st.session_state.get("sug_prov_ia_res")
        if res_opt_ia:
            st.divider()
            meta_ia = res_opt_ia.get("meta", {})
            df_comprar_ia = res_opt_ia.get("df_comprar", pd.DataFrame())
            df_pausar_ia = res_opt_ia.get("df_pausar", pd.DataFrame())
            ahorro_ia = float(res_opt_ia.get("ahorro_estimado", 0.0) or 0.0)

            col_hdr1, col_hdr2 = st.columns([3.3, 1.2])
            with col_hdr1:
                st.markdown(f"### ✨ Pedido Optimizado por Gemini IA ({meta_ia.get('dias_cubrir', 15)} días · {meta_ia.get('criterio', '')})")
                st.caption(f"🕒 Generado el {meta_ia.get('fecha', '')} · Filtro: {meta_ia.get('prov_filtro', 'Todos')}")
            with col_hdr2:
                if st.button("🧹 Limpiar / Ver clásica", key="btn_limpiar_sug_ia"):
                    st.session_state.pop("sug_prov_ia_res", None)
                    res_opt_ia = None
        if res_opt_ia:

            if res_opt_ia.get("resumen_ejecutivo"):
                st.info(f"🧠 **Diagnóstico IA:** {res_opt_ia['resumen_ejecutivo']}")

            if not df_comprar_ia.empty:
                provs_ia_ord = sorted(
                    df_comprar_ia["proveedor"].unique().tolist(),
                    key=lambda g: (
                        g.startswith("⚠️"),
                        -int(df_comprar_ia[df_comprar_ia["proveedor"] == g]["urgencia_peso"].max()),
                        -float(df_comprar_ia[df_comprar_ia["proveedor"] == g]["costo_estimado"].sum()),
                    ),
                )
                inv_opt_tot = float(df_comprar_ia["costo_estimado"].sum())
                presup_ref = float(meta_ia.get("presupuesto", 0.0) or 0.0)
                delta_presup = f"Tope: {fmt_soles(presup_ref)}" if presup_ref > 0 else None

                renderizar_kpis_nogal(
                    [
                        {"label": "Proveedores a Pedir", "value": f"{len(provs_ia_ord)}", "tone": "copper"},
                        {"label": "Ítems Priorizados IA", "value": f"{len(df_comprar_ia)}", "tone": "copper"},
                        {"label": "Inversión Optimizada IA", "value": fmt_soles(inv_opt_tot), "sub": delta_presup or "sin tope fijo", "tone": "sage"},
                        {"label": "Ahorro en Baja Rotación", "value": fmt_soles(ahorro_ia), "tone": "neutral"},
                    ]
                )

                col_ag1, col_ag2 = st.columns(2)
                with col_ag1:
                    st.download_button(
                        label="📥 Descargar Pedido Optimizado IA (CSV)",
                        data=df_comprar_ia.sort_values(by=["proveedor", "urgencia_peso"], ascending=[True, False]).to_csv(index=False).encode("utf-8"),
                        file_name=f"pedido_optimizado_ia_{obtener_hora_peru().strftime('%Y-%m-%d')}.csv",
                        mime="text/csv",
                        key="dl_ia_opt_all",
                    )
                with col_ag2:
                    if st.button(f"🛒 Trasladar TODO el Pedido IA ({len(df_comprar_ia)} ítems) a Mi Lista Final", type="primary", key="btn_tras_ia_todo"):
                        ins, act = guardar_items_en_lista_final(conn, _filas_df_a_lista_final(df_comprar_ia), sumar_si_existe=False)
                        st.session_state["consulta_success_msg"] = f"✅ Pedido Optimizado IA trasladado a **🛒 Mi Lista Final**: {ins} nuevos y {act} actualizados."
                        st.rerun()

                st.divider()
                for idx_pi, prov_nom_i in enumerate(provs_ia_ord):
                    df_pi = (
                        df_comprar_ia[df_comprar_ia["proveedor"] == prov_nom_i]
                        .sort_values(by=["urgencia_peso", "unidades_vendidas"], ascending=[False, False])
                        .reset_index(drop=True)
                    )
                    tel_pi = next((t for t in df_pi["telefono"].tolist() if t), "")
                    cont_pi = next((c for c in df_pi["contacto"].tolist() if c), "")
                    costo_pi = float(df_pi["costo_estimado"].sum())

                    titulo_expi = f"🤝 {prov_nom_i}  —  {len(df_pi)} ítems  |  Est.: {fmt_soles(costo_pi)}"
                    if tel_pi:
                        titulo_expi += f"  |  📞 {tel_pi}"

                    with st.expander(titulo_expi, expanded=(len(provs_ia_ord) == 1 or idx_pi < 3)):
                        info_pi = []
                        if cont_pi:
                            info_pi.append(f"**Contacto:** {cont_pi}")
                        if tel_pi:
                            info_pi.append(f"**Teléfono:** {tel_pi}")
                        if info_pi:
                            st.markdown("  |  ".join(info_pi))

                        df_tab_ia = pd.DataFrame(
                            {
                                "Urgencia": df_pi["urgencia"],
                                "Producto": df_pi["producto"],
                                "Stock": df_pi["stock_actual"].apply(fmt_cant),
                                "Vendidos": df_pi["unidades_vendidas"].apply(fmt_cant),
                                "Cobertura": df_pi["cobertura_txt"],
                                "Cant. IA": df_pi["cantidad_texto"],
                                "Costo Unit.": df_pi["costo_unitario"].apply(fmt_soles),
                                "Subtotal Est.": df_pi["costo_estimado"].apply(fmt_soles),
                                "Margen": df_pi["margen_pct"].apply(lambda m: f"{float(m):.0f}%"),
                                "Motivo IA": df_pi["motivo"],
                            }
                        )
                        mostrar_tabla(df_tab_ia)

                        opc_ia_tr = [f"{r['producto']} ({r['cantidad_texto']})" for _, r in df_pi.iterrows()]
                        eleg_ia = st.multiselect(
                            "Selecciona productos específicos para trasladar (opcional):",
                            opc_ia_tr,
                            key=f"ms_ia_prov_{idx_pi}",
                        )
                        c_tr_ia1, c_tr_ia2 = st.columns(2)
                        with c_tr_ia1:
                            if st.button("➡️ Trasladar elegidos a Mi Lista Final", key=f"btn_ia_tr_sel_{idx_pi}", disabled=len(eleg_ia) == 0):
                                idxs_s = [opc_ia_tr.index(o) for o in eleg_ia]
                                df_s_ia = df_pi.iloc[idxs_s]
                                ins, act = guardar_items_en_lista_final(conn, _filas_df_a_lista_final(df_s_ia), sumar_si_existe=False)
                                st.session_state["consulta_success_msg"] = f"✅ Se trasladaron {len(df_s_ia)} ítem(s) de **{prov_nom_i}** a **🛒 Mi Lista Final** ({ins} nuevos, {act} actualizados)."
                                st.rerun()
                        with c_tr_ia2:
                            if st.button(f"🛒 Trasladar todo {prov_nom_i} ({len(df_pi)}) a Mi Lista Final", type="primary", key=f"btn_ia_tr_all_{idx_pi}"):
                                ins, act = guardar_items_en_lista_final(conn, _filas_df_a_lista_final(df_pi), sumar_si_existe=False)
                                st.session_state["consulta_success_msg"] = f"✅ Todo **{prov_nom_i}** ({len(df_pi)} ítems IA) pasó a **🛒 Mi Lista Final** ({ins} nuevos, {act} actualizados)."
                                st.rerun()

                        lineas_wsp_ia = [f"Hola{(' ' + cont_pi) if cont_pi else ''}, te envío el pedido para {prov_nom_i}:"]
                        for n_i, (_, r_it) in enumerate(df_pi.iterrows(), start=1):
                            lineas_wsp_ia.append(f"{n_i}. {r_it['producto']} — Cant: {r_it['cantidad_texto']}")
                        st.caption("📱 Lista optimizada para copiar y enviar por WhatsApp:")
                        st.code("\n".join(lineas_wsp_ia), language=None)
            else:
                st.warning("La IA no encontró ítems urgentes para comprar con los criterios elegidos.")

            if not df_pausar_ia.empty:
                with st.expander(f"⏸️ Productos que la IA recomienda PAUSAR o no pedir aún ({len(df_pausar_ia)} ítems · Ahorro est.: {fmt_soles(ahorro_ia)})", expanded=False):
                    df_pausar_vista = pd.DataFrame(
                        {
                            "Producto": df_pausar_ia["producto"],
                            "Proveedor": df_pausar_ia["proveedor"],
                            "Stock Actual": df_pausar_ia["stock_actual"].apply(fmt_cant),
                            "Stock Ideal": df_pausar_ia["stock_ideal"].apply(fmt_cant),
                            "Ventas Período": df_pausar_ia["unidades_vendidas"].apply(fmt_cant),
                            "Cobertura": df_pausar_ia["cobertura_txt"],
                            "Motivo IA": df_pausar_ia["motivo"],
                        }
                    )
                    mostrar_tabla(df_pausar_vista)

        st.divider()
        with st.expander("📋 Vista Clásica por Reglas de Stock + Rotación (sin usar Gemini API)", expanded=not bool(res_opt_ia)):
            col_lp1, col_lp2, col_lp3, col_lp4 = st.columns(4)
            with col_lp1:
                inc_rotacion_urg = st.checkbox(f"🔥 Cobertura ≤ {dias_cubrir}d", value=True, key="lp_rot_urg")
            with col_lp2:
                inc_stock_ideal = st.checkbox("📉 Bajo Stock Ideal", value=True, key="lp_stock_ideal")
            with col_lp3:
                inc_stock_cero = st.checkbox("🚨 Stock en 0", value=True, key="lp_stock_cero")
            with col_lp4:
                inc_faltantes_manual = st.checkbox("📝 Faltantes", value=True, key="lp_faltantes")

            pct_stock_pedido = st.slider(
                "Umbral de Stock Ideal para reposición (%):",
                min_value=10,
                max_value=150,
                value=100,
                step=10,
                disabled=not inc_stock_ideal,
                help="100% incluye productos cuyo stock actual sea igual o menor a su stock ideal.",
            )

            df_falt_all = conn.query("SELECT * FROM productos_faltantes ORDER BY prioridad DESC, fecha_hora DESC", ttl=0)
            mapa_provs_lp = rot_data["mapa_provs"]

            filas_pedido = []
            ids_ya_incluidos = set()

            if not df_metricas_rot.empty and (inc_stock_ideal or inc_stock_cero or inc_rotacion_urg):
                for _, row in df_metricas_rot.iterrows():
                    stock_val = float(row["stock_actual"])
                    ideal_val = float(row["stock_ideal"])
                    dias_cob = row["dias_cobertura"]
                    u_vend = float(row["unidades_vendidas"])

                    es_rot_urg = inc_rotacion_urg and (u_vend > 0) and (dias_cob is not None) and (not pd.isna(dias_cob)) and (float(dias_cob) <= float(dias_cubrir))
                    es_bajo_ideal = inc_stock_ideal and ideal_val > 0 and (stock_val <= ideal_val * (pct_stock_pedido / 100.0))
                    es_cero = inc_stock_cero and stock_val <= 0

                    if es_rot_urg or es_bajo_ideal or es_cero:
                        pid_row = int(row["producto_id"])
                        if es_rot_urg and float(row["cant_rotacion"]) > 0:
                            cant_sug = float(row["cant_rotacion"])
                        elif ideal_val > stock_val:
                            cant_sug = ideal_val - stock_val
                        else:
                            cant_sug = 1.0

                        costo_u = float(row["costo_unitario"])
                        if es_rot_urg and stock_val <= 0:
                            origen_txt = "🔥 Alta rotación agotado"
                        elif es_rot_urg:
                            origen_txt = f"🔥 Cobertura {float(dias_cob):.1f}d"
                        else:
                            origen_txt = "Stock bajo / Agotado"

                        if row["alternativas_txt"]:
                            origen_txt += f" | Alt: {row['alternativas_txt']}"

                        cob_str = f"{float(dias_cob):.1f} d" if (dias_cob is not None and not pd.isna(dias_cob)) else "Sin ventas"
                        filas_pedido.append(
                            {
                                "producto_id": pid_row,
                                "proveedor_id": row["proveedor_id"],
                                "es_registrado": 1,
                                "proveedor": row["proveedor"],
                                "telefono": row["telefono"],
                                "contacto": row["contacto"],
                                "producto": row["producto"],
                                "codigo": row["codigo"],
                                "categoria": row["categoria"],
                                "unidad": row["unidad"],
                                "stock_actual": stock_val,
                                "stock_ideal": ideal_val,
                                "unidades_vendidas": u_vend,
                                "cobertura_txt": cob_str,
                                "cantidad_sugerida": cant_sug,
                                "cantidad_texto": f"{fmt_cant(cant_sug)} {row['unidad']}",
                                "costo_unitario": costo_u,
                                "costo_estimado": cant_sug * costo_u,
                                "origen": origen_txt,
                                "prioridad": 5 if (stock_val <= 0 or es_rot_urg) else 3,
                            }
                        )
                        ids_ya_incluidos.add(pid_row)

            if inc_faltantes_manual and not df_falt_all.empty:
                catalogo_norm = (
                    [{"norm": normalizar_texto(r["producto"]), "row": r} for _, r in df_metricas_rot.iterrows()]
                    if not df_metricas_rot.empty
                    else []
                )

                for _, frow in df_falt_all.iterrows():
                    match = buscar_producto_similar(frow["nombre_producto"], catalogo_norm)
                    if match is not None and int(match["producto_id"]) in ids_ya_incluidos:
                        for fp in filas_pedido:
                            if fp["producto_id"] == int(match["producto_id"]):
                                fp["origen"] = fp["origen"] + " + Faltante"
                                fp["prioridad"] = max(fp["prioridad"], int(frow["prioridad"]) if pd.notna(frow["prioridad"]) else 3)
                                break
                        continue

                    origen_f_txt = f"Faltante (Prio {int(frow['prioridad']) if pd.notna(frow['prioridad']) else 3})"
                    if match is not None:
                        prod_id_val = int(match["producto_id"])
                        es_reg_val = 1
                        cod = match["codigo"]
                        uni = match["unidad"]
                        costo_u = float(match["costo_unitario"])
                        stock_a = float(match["stock_actual"])
                        stock_i = float(match["stock_ideal"])
                        u_vend_m = float(match["unidades_vendidas"])
                        dias_c_m = match["dias_cobertura"]
                        cob_str_m = f"{float(dias_c_m):.1f} d" if (dias_c_m is not None and not pd.isna(dias_c_m)) else "Sin ventas"
                        prov_nom = match["proveedor"]
                        prov_id_val = match["proveedor_id"]
                        tel = match["telefono"]
                        cont = match["contacto"]
                        if match["alternativas_txt"]:
                            origen_f_txt += f" | Alt: {match['alternativas_txt']}"
                    else:
                        prov_nom = "⚠️ Sin proveedor asignado"
                        prov_id_val = None
                        tel = ""
                        cont = ""
                        cod = "-"
                        uni = "Unidad"
                        costo_u = 0.0
                        stock_a = 0.0
                        stock_i = 0.0
                        u_vend_m = 0.0
                        cob_str_m = "Nuevo"
                        prod_id_val = None
                        es_reg_val = 0

                    cant_txt_raw = (
                        str(frow["cantidad_sugerida"]).strip()
                        if pd.notna(frow["cantidad_sugerida"]) and str(frow["cantidad_sugerida"]).strip()
                        else "Por definir"
                    )
                    num_match = re.search(r"(\d+(?:\.\d+)?)", cant_txt_raw)
                    cant_num = float(num_match.group(1)) if num_match else 1.0
                    filas_pedido.append(
                        {
                            "producto_id": prod_id_val,
                            "proveedor_id": prov_id_val,
                            "es_registrado": es_reg_val,
                            "proveedor": prov_nom,
                            "telefono": tel,
                            "contacto": cont,
                            "producto": str(frow["nombre_producto"]).strip(),
                            "codigo": cod,
                            "categoria": str(frow["categoria"]).strip() if pd.notna(frow["categoria"]) and str(frow["categoria"]).strip() else "Otros",
                            "unidad": uni,
                            "stock_actual": stock_a,
                            "stock_ideal": stock_i,
                            "unidades_vendidas": u_vend_m,
                            "cobertura_txt": cob_str_m,
                            "cantidad_sugerida": cant_num,
                            "cantidad_texto": cant_txt_raw,
                            "costo_unitario": costo_u,
                            "costo_estimado": cant_num * costo_u,
                            "origen": origen_f_txt,
                            "prioridad": int(frow["prioridad"]) if pd.notna(frow["prioridad"]) else 3,
                        }
                    )

            if not filas_pedido:
                st.success("🎉 ¡No hay productos pendientes de compra con los filtros seleccionados!")
            else:
                df_pedidos = pd.DataFrame(filas_pedido)
                proveedores_unicos = sorted(
                    df_pedidos["proveedor"].unique().tolist(),
                    key=lambda x: (x.startswith("⚠️"), x.lower()),
                )

                if prov_filtro_lp != "Todos los Proveedores":
                    df_pedidos_vista = df_pedidos[df_pedidos["proveedor"] == prov_filtro_lp].copy()
                    proveedores_mostrar = [p for p in proveedores_unicos if p == prov_filtro_lp]
                else:
                    df_pedidos_vista = df_pedidos.copy()
                    proveedores_mostrar = proveedores_unicos

                renderizar_kpis_nogal(
                    [
                        {"label": "Proveedores con Pedido", "value": f"{len(proveedores_mostrar)}", "tone": "copper"},
                        {"label": "Total Ítems a Comprar", "value": f"{len(df_pedidos_vista)}", "tone": "copper"},
                        {"label": "Inversión Estimada (Costo)", "value": fmt_soles(df_pedidos_vista["costo_estimado"].sum()), "tone": "sage"},
                    ]
                )

                col_act_lp1, col_act_lp2 = st.columns(2)
                with col_act_lp1:
                    csv_todos = (
                        df_pedidos_vista.sort_values(by=["proveedor", "prioridad", "producto"], ascending=[True, False, True])
                        .to_csv(index=False)
                        .encode("utf-8")
                    )
                    st.download_button(
                        label="📥 Descargar Todas las Listas (CSV)",
                        data=csv_todos,
                        file_name=f"listas_compra_por_proveedor_{obtener_hora_peru().strftime('%Y-%m-%d')}.csv",
                        mime="text/csv",
                    )
                with col_act_lp2:
                    if st.button(f"🛒 Trasladar toda la vista a Mi Lista Final ({len(df_pedidos_vista)} ítems)", type="primary", key="btn_trasladar_todo_lp"):
                        ins, act = guardar_items_en_lista_final(conn, _filas_df_a_lista_final(df_pedidos_vista), sumar_si_existe=False)
                        st.session_state["consulta_success_msg"] = f"✅ Se trasladaron a **🛒 Mi Lista Final**: {ins} nuevos y {act} actualizados."
                        st.rerun()

                st.divider()
                for idx_p, prov_nom in enumerate(proveedores_mostrar):
                    df_p = (
                        df_pedidos_vista[df_pedidos_vista["proveedor"] == prov_nom]
                        .sort_values(by=["prioridad", "unidades_vendidas", "producto"], ascending=[False, False, True])
                        .reset_index(drop=True)
                    )
                    tel_p = next((t for t in df_p["telefono"].tolist() if t), "")
                    cont_p = next((c for c in df_p["contacto"].tolist() if c), "")
                    costo_p = float(df_p["costo_estimado"].sum())

                    titulo_exp = f"🤝 {prov_nom}  —  {len(df_p)} ítems  |  Est.: {fmt_soles(costo_p)}"
                    if tel_p:
                        titulo_exp += f"  |  📞 {tel_p}"

                    with st.expander(titulo_exp, expanded=(len(proveedores_mostrar) == 1 or idx_p < 2)):
                        info_prov = []
                        if cont_p:
                            info_prov.append(f"**Contacto:** {cont_p}")
                        if tel_p:
                            info_prov.append(f"**Teléfono:** {tel_p}")
                        if info_prov:
                            st.markdown("  |  ".join(info_prov))

                        df_tabla = pd.DataFrame(
                            {
                                "Producto": df_p["producto"],
                                "Código": df_p["codigo"],
                                "Stock Actual": df_p["stock_actual"].apply(fmt_cant),
                                "Stock Ideal": df_p["stock_ideal"].apply(fmt_cant),
                                "Ventas Período": df_p["unidades_vendidas"].apply(fmt_cant),
                                "Cobertura Est.": df_p["cobertura_txt"],
                                "Cant. a Pedir": df_p["cantidad_texto"],
                                "Costo Unit.": df_p["costo_unitario"].apply(fmt_soles),
                                "Subtotal Est.": df_p["costo_estimado"].apply(fmt_soles),
                                "Origen": df_p["origen"],
                            }
                        )
                        mostrar_tabla(df_tabla)

                        opciones_traslado = [f"{r['producto']} ({r['cantidad_texto']})" for _, r in df_p.iterrows()]
                        elegidos_prov = st.multiselect(
                            "Selecciona productos específicos para trasladar (opcional):",
                            opciones_traslado,
                            key=f"ms_tras_prov_{idx_p}",
                        )
                        col_tr1, col_tr2 = st.columns(2)
                        with col_tr1:
                            if st.button("➡️ Trasladar elegidos a Mi Lista Final", key=f"btn_tras_sel_{idx_p}", disabled=len(elegidos_prov) == 0):
                                indices_sel = [opciones_traslado.index(o) for o in elegidos_prov]
                                df_sel = df_p.iloc[indices_sel]
                                ins, act = guardar_items_en_lista_final(conn, _filas_df_a_lista_final(df_sel), sumar_si_existe=False)
                                st.session_state["consulta_success_msg"] = f"✅ Se trasladaron {len(df_sel)} ítem(s) de **{prov_nom}** a **🛒 Mi Lista Final** ({ins} nuevos, {act} actualizados)."
                                st.rerun()
                        with col_tr2:
                            if st.button(f"🛒 Trasladar todo {prov_nom} ({len(df_p)}) a Mi Lista Final", type="primary", key=f"btn_tras_all_{idx_p}"):
                                ins, act = guardar_items_en_lista_final(conn, _filas_df_a_lista_final(df_p), sumar_si_existe=False)
                                st.session_state["consulta_success_msg"] = f"✅ Todo **{prov_nom}** ({len(df_p)} ítems) pasó a **🛒 Mi Lista Final** ({ins} nuevos, {act} actualizados)."
                                st.rerun()

                        lineas_wsp = [f"Hola{(' ' + cont_p) if cont_p else ''}, te envío el pedido para {prov_nom}:"]
                        for num_i, (_, r_item) in enumerate(df_p.iterrows(), start=1):
                            lineas_wsp.append(f"{num_i}. {r_item['producto']} — Cant: {r_item['cantidad_texto']}")
                        st.caption("📱 Lista lista para copiar y enviar por WhatsApp:")
                        st.code("\n".join(lineas_wsp), language=None)

                        st.download_button(
                            label=f"📥 Descargar lista de {prov_nom} (CSV)",
                            data=df_tabla.to_csv(index=False).encode("utf-8"),
                            file_name=f"pedido_{normalizar_texto(prov_nom).replace(' ', '_')}_{obtener_hora_peru().strftime('%Y-%m-%d')}.csv",
                            mime="text/csv",
                            key=f"dl_prov_{idx_p}",
                        )

    # TAB 4: RECOMENDACIONES POR COYUNTURA (CLIMA / TEMPORADA)
    with tab_coyuntura:
        st.subheader("¿Qué comprar según la Coyuntura, Clima o Temporada?")
        st.caption("Sugiere qué stock reforzar y qué productos nuevos traer según eventos o temporadas en Perú (El Niño, lluvias, calor/plagas, cortes de agua o luz), **siempre ligados a los rubros y productos que realmente vendes**.")

        api_key_guardada = obtener_gemini_api_key()
        if api_key_guardada:
            st.success("🔑 Gemini API Key cargada correctamente desde `secrets.toml`.")
            api_key_coy = api_key_guardada
        else:
            api_key_coy = st.text_input("🔑 Ingresa tu Gemini API Key:", type="password", key="api_key_coyuntura_ia").strip()

        opciones_coyuntura = [
            "🌦️ Fenómeno de El Niño / Lluvias, humedad y goteras",
            "🦟 Ola de calor, zancudos, dengue y plagas (Insecticidas / Raticidas)",
            "🚰 Cortes de agua / Almacenamiento y reparaciones de gasfitería",
            "⚡ Cortes de luz / Apagones e iluminación de emergencia",
            "🎨 Campaña de Fiestas / Pintado, limpieza y arreglo de casa",
            "🏗️ Temporada de autoconstrucción y techado",
        ]
        escenarios_coy = st.multiselect(
            "📌 Selecciona uno o más escenarios de coyuntura (si lo dejas vacío, analiza la temporada actual):",
            opciones_coyuntura,
            default=[],
            key="escenarios_coyuntura_ia",
        )

        col_coy1, col_coy2 = st.columns([2.2, 1.3])
        with col_coy1:
            zona_detalle_coy = st.text_input(
                "📍 Zona o detalle adicional (Opcional):",
                placeholder="Ej: Lima, lluvias de verano, clientes pidiendo insecticidas y plásticos",
                key="zona_coyuntura_ia",
            )
        with col_coy2:
            modelo_coy = st.selectbox(
                "Modelo Gemini:",
                ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
                index=0,
                key="modelo_coyuntura_ia",
            )

        usar_web_coy = st.checkbox(
            "🌐 Consultar noticias y clima actual en Perú (Google Search si está disponible)",
            value=True,
            key="web_coyuntura_ia",
        )

        if st.button("🚀 Analizar Coyuntura y Recomendar Compras", type="primary", disabled=not bool(api_key_coy), key="btn_coyuntura_ia"):
            with st.spinner("Cruzando la coyuntura en Perú con tus productos y ventas reales..."):
                try:
                    df_cat_coy = conn.query(
                        """
                        SELECT nombre, COALESCE(categoria, 'Otros') AS categoria, unidad_medida,
                               COALESCE(stock, 0) AS stock, COALESCE(precio_venta, 0) AS precio_venta,
                               COALESCE(precio_compra, 0) AS precio_compra
                        FROM productos
                        WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%'
                        ORDER BY categoria ASC, nombre ASC
                        """,
                        ttl=0,
                    )
                    df_ventas_cat_coy = conn.query(
                        """
                        SELECT COALESCE(p.categoria, 'Otros') AS categoria,
                               COUNT(dv.id) AS num_ventas,
                               SUM(dv.subtotal) AS ingresos
                        FROM detalle_ventas dv
                        JOIN ventas v ON dv.venta_id = v.id
                        JOIN productos p ON dv.producto_id = p.id
                        WHERE (v.anulada IS NULL OR v.anulada = FALSE)
                        GROUP BY COALESCE(p.categoria, 'Otros')
                        ORDER BY ingresos DESC
                        """,
                        ttl=0,
                    )
                    inf_coy, fuentes_coy, uso_web_real = generar_recomendaciones_coyuntura_ia(
                        df_cat_coy, df_ventas_cat_coy, escenarios_coy, zona_detalle_coy, usar_web_coy, api_key_coy, modelo=modelo_coy
                    )
                    st.session_state["coyuntura_resultado"] = {
                        "markdown": inf_coy,
                        "fuentes": fuentes_coy,
                        "uso_web": uso_web_real,
                        "fecha": obtener_hora_peru().strftime("%Y-%m-%d %H:%M"),
                    }
                except Exception as e:
                    st.error(f"❌ Error al generar recomendaciones por coyuntura: {e}")

        res_coy = st.session_state.get("coyuntura_resultado")
        if res_coy:
            st.divider()
            modo_txt = "🌐 Con búsqueda web en vivo + tu catálogo" if res_coy.get("uso_web") else "📦 Análisis estacional + tu catálogo y ventas"
            st.caption(f"🕒 Generado el {res_coy.get('fecha', '')}  |  {modo_txt}")

            with st.container(border=True):
                st.markdown(res_coy.get("markdown", ""))

            if res_coy.get("fuentes"):
                with st.expander("🔗 Fuentes web consultadas", expanded=False):
                    for fweb in res_coy["fuentes"]:
                        st.markdown(f"- [{fweb['titulo']}]({fweb['uri']})")

            st.download_button(
                label="📥 Descargar Recomendaciones por Coyuntura (.md)",
                data=res_coy.get("markdown", "").encode("utf-8"),
                file_name=f"recomendaciones_coyuntura_{obtener_hora_peru().strftime('%Y-%m-%d')}.md",
                mime="text/markdown",
                key="dl_coyuntura_md",
            )

            with st.expander("📌 Pasar un producto recomendado directo a tu Lista de Productos Faltantes", expanded=False):
                with st.form("form_atajo_coyuntura_faltante"):
                    col_ac1, col_ac2 = st.columns(2)
                    with col_ac1:
                        nom_falt_coy = st.text_input("Nombre del producto:", placeholder="Ej: Malla mosquitera o Cinta tapagoteras")
                        cat_falt_coy = st.selectbox("Categoría:", CATEGORIAS_DISPONIBLES)
                    with col_ac2:
                        cant_falt_coy = st.text_input("Cantidad sugerida:", placeholder="Ej: 12 unidades / 1 rollo")
                        apuntado_coy = st.text_input("Apuntado por:", value="Luis")
                    prio_falt_coy = st.slider("Prioridad (1 = Baja, 5 = Urgente):", 1, 5, 4)

                    if st.form_submit_button("📌 Agregar a Productos Faltantes", type="primary"):
                        if nom_falt_coy.strip():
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
                                            nom=nom_falt_coy.strip(),
                                            cant=cant_falt_coy.strip(),
                                            mot="Recomendación por coyuntura",
                                            per=apuntado_coy.strip() or "Coyuntura IA",
                                            f_h=fecha_ahora,
                                            cat=cat_falt_coy,
                                            prio=int(prio_falt_coy),
                                        ),
                                    )
                                    s.commit()
                                st.session_state["consulta_success_msg"] = f"✅ '{nom_falt_coy.strip()}' agregado a Productos Faltantes (ya aparecerá en Listas de Compra por Proveedor)."
                                st.rerun()
                            except Exception as e:
                                st.error(f"❌ Error al guardar el faltante: {e}")
                        else:
                            st.warning("⚠️ Ingresa el nombre del producto antes de guardar.")

    # TAB 5: MI LISTA FINAL DE COMPRAS (TRASLADO + DICTADO IA)
    with tab_lista_final:
        st.subheader("Mi Lista de Compras Final")
        st.caption("Reúne los productos trasladados desde **📦 Sugerencias x Proveedor** más los que **dictes por voz o escribas**. Si el producto está registrado y tiene proveedor, se agrupa automáticamente con su proveedor; si no tiene proveedor o es nuevo, se agrupa aparte en **📦 Productos sin proveedor asignado**.")

        api_key_guardada = obtener_gemini_api_key()
        if api_key_guardada:
            st.success("🔑 Gemini API Key lista desde `secrets.toml` para dictado por voz o texto.")
            api_key_lf = api_key_guardada
        else:
            api_key_lf = st.text_input("🔑 Ingresa tu Gemini API Key:", type="password", key="api_key_lista_final_ia").strip()

        with st.expander("⚙️ Modelo Gemini para dictado", expanded=False):
            modelo_lf = st.selectbox(
                "Modelo Gemini:",
                ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
                index=0,
                key="modelo_lista_final_ia",
            )

        df_prods_prov_lf = conn.query(
            """
            SELECT p.id, p.codigo_interno, p.nombre, p.unidad_medida,
                   COALESCE(p.precio_compra, 0) AS precio_compra, p.proveedor_id,
                   pr.nombre AS proveedor_nombre, pr.telefono AS proveedor_telefono, pr.contacto AS proveedor_contacto
            FROM productos p
            LEFT JOIN proveedores pr ON p.proveedor_id = pr.id
            WHERE UPPER(p.nombre) NOT LIKE '%[INACTIVO]%'
            ORDER BY p.nombre ASC
            """,
            ttl=0,
        )
        mapa_provs_lf = obtener_mapa_proveedores_producto(conn)
        df_all_provs_lf = conn.query("SELECT id, nombre, telefono, contacto FROM proveedores ORDER BY nombre ASC", ttl=0)

        col_lf1, col_lf2 = st.columns(2)
        with col_lf1:
            with st.container(border=True):
                st.markdown("#### 🎤 Dictar productos para la lista")
                audio_lf = st.audio_input(
                    "Dicta producto(s) y cantidades (ej: '10 Klerat y 2 rollos de malla mosquitera'):",
                    key="audio_lista_final_ia",
                )
                if audio_lf is not None:
                    if st.button("🤖 Agregar Dictado a Mi Lista Final", type="primary", disabled=not bool(api_key_lf), key="btn_lf_audio"):
                        with st.spinner("Escuchando dictado y agrupando por proveedor..."):
                            try:
                                transc, items_res = interpretar_dictado_lista_final(
                                    audio_lf.getvalue(),
                                    audio_lf.type or "audio/wav",
                                    None,
                                    df_prods_prov_lf,
                                    api_key_lf,
                                    modelo=modelo_lf,
                                    mapa_provs=mapa_provs_lf,
                                    df_proveedores_todos=df_all_provs_lf,
                                )
                                if not items_res:
                                    st.warning("No se detectaron productos claros en el audio. Intenta repetirlo.")
                                else:
                                    ins, act = guardar_items_en_lista_final(conn, items_res, sumar_si_existe=True)
                                    resumen_grupos = ", ".join(
                                        f"{it['nombre_producto']} ({it['cantidad_texto']}) → {it['proveedor_nombre'] or 'Sin proveedor'}"
                                        for it in items_res
                                    )
                                    st.session_state["lista_final_msg"] = f"🗣️ Dictado: \"{transc}\" | Agregados ({ins} nuevos, {act} sumados): {resumen_grupos}"
                                    st.rerun()
                            except Exception as e:
                                st.error(f"❌ Error al procesar el dictado: {e}")

        with col_lf2:
            with st.container(border=True):
                st.markdown("#### ⌨️ Escribir productos para agregar")
                texto_lf = st.text_input(
                    "Escribe uno o varios productos con sus cantidades:",
                    placeholder="Ej: 5 Klerat y 2 rollos de malla mosquitera",
                    key="texto_lista_final_ia",
                )
                if st.button("➕ Agregar a Mi Lista Final", type="primary", disabled=not bool(api_key_lf) or not bool(texto_lf.strip()), key="btn_lf_texto"):
                    with st.spinner("Identificando productos y agrupando por proveedor..."):
                        try:
                            transc, items_res = interpretar_dictado_lista_final(
                                None,
                                None,
                                texto_lf.strip(),
                                df_prods_prov_lf,
                                api_key_lf,
                                modelo=modelo_lf,
                                mapa_provs=mapa_provs_lf,
                                df_proveedores_todos=df_all_provs_lf,
                            )
                            if not items_res:
                                st.warning("No se detectaron productos claros en el texto.")
                            else:
                                ins, act = guardar_items_en_lista_final(conn, items_res, sumar_si_existe=True)
                                resumen_grupos = ", ".join(
                                    f"{it['nombre_producto']} ({it['cantidad_texto']}) → {it['proveedor_nombre'] or 'Sin proveedor'}"
                                    for it in items_res
                                )
                                st.session_state["lista_final_msg"] = f"✅ Agregados ({ins} nuevos, {act} sumados): {resumen_grupos}"
                                st.rerun()
                        except Exception as e:
                            st.error(f"❌ Error al procesar los productos: {e}")

        st.divider()
        df_lf = conn.query(
            "SELECT * FROM lista_compras_final ORDER BY COALESCE(proveedor_nombre, 'ZZZZ') ASC, nombre_producto ASC",
            ttl=0,
        )

        if df_lf.empty:
            st.info("Tu lista de compras final está vacía. Traslada productos desde **📦 Sugerencias x Proveedor** o díctalos/escríbelos arriba.")
            return

        SIN_PROV_ETIQUETA = "📦 Productos sin proveedor asignado"
        df_lf["grupo_proveedor"] = df_lf["proveedor_nombre"].apply(
            lambda x: str(x).strip() if pd.notna(x) and str(x).strip() else SIN_PROV_ETIQUETA
        )
        df_lf["subtotal_est"] = df_lf["cantidad"].fillna(0).astype(float) * df_lf["costo_unitario"].fillna(0).astype(float)

        grupos_unicos = sorted(df_lf["grupo_proveedor"].unique().tolist(), key=lambda g: (g == SIN_PROV_ETIQUETA, g.lower()))
        num_prov_con_nombre = sum(1 for g in grupos_unicos if g != SIN_PROV_ETIQUETA)
        num_sin_prov = int((df_lf["grupo_proveedor"] == SIN_PROV_ETIQUETA).sum())
        costo_total_lf = float(df_lf["subtotal_est"].sum())

        col_lfm1, col_lfm2, col_lfm3 = st.columns(3)
        col_lfm1.metric("Proveedores con pedido", f"{num_prov_con_nombre}")
        col_lfm2.metric("Ítems sin proveedor", f"{num_sin_prov}")
        col_lfm3.metric("Total en Mi Lista Final", f"{len(df_lf)} ítems ({fmt_soles(costo_total_lf)})")

        col_lfa1, col_lfa2, col_lfa3 = st.columns([2, 1.5, 1.5])
        with col_lfa1:
            csv_lf = df_lf[
                ["grupo_proveedor", "nombre_producto", "codigo_interno", "cantidad_texto", "costo_unitario", "subtotal_est", "es_registrado"]
            ].to_csv(index=False).encode("utf-8")
            st.download_button(
                label="📥 Descargar Mi Lista Final Completa (CSV)",
                data=csv_lf,
                file_name=f"mi_lista_final_{obtener_hora_peru().strftime('%Y-%m-%d')}.csv",
                mime="text/csv",
                key="lf_dl_completa",
            )
        with col_lfa2:
            conf_vaciar_lf = st.checkbox("Confirmar vaciado total", value=False, key="lf_conf_vaciar")
        with col_lfa3:
            if st.button("🗑️ Vaciar toda Mi Lista Final", disabled=not conf_vaciar_lf, key="lf_btn_vaciar_todo"):
                with conn.session as s:
                    s.execute(text("DELETE FROM lista_compras_final"))
                    s.commit()
                st.session_state["lista_final_msg"] = "🧹 Se vació toda tu Lista Final de compras."
                st.rerun()

        st.divider()
        for idx_g, grupo in enumerate(grupos_unicos):
            df_g = df_lf[df_lf["grupo_proveedor"] == grupo].reset_index(drop=True)
            es_sin_prov = grupo == SIN_PROV_ETIQUETA
            sub_g = float(df_g["subtotal_est"].sum())
            tel_g = next((str(t).strip() for t in df_g["proveedor_telefono"].tolist() if pd.notna(t) and str(t).strip()), "")
            cont_g = next((str(c).strip() for c in df_g["proveedor_contacto"].tolist() if pd.notna(c) and str(c).strip()), "")

            if es_sin_prov:
                titulo_g = f"📦 Productos sin proveedor asignado  —  {len(df_g)} ítems"
            else:
                titulo_g = f"🤝 {grupo}  —  {len(df_g)} ítems  |  Est.: {fmt_soles(sub_g)}"
                if tel_g:
                    titulo_g += f"  |  📞 {tel_g}"

            with st.expander(titulo_g, expanded=True):
                if not es_sin_prov and (cont_g or tel_g):
                    info_g = []
                    if cont_g:
                        info_g.append(f"**Contacto:** {cont_g}")
                    if tel_g:
                        info_g.append(f"**Teléfono:** {tel_g}")
                    st.markdown("  |  ".join(info_g))

                df_g_tabla = pd.DataFrame(
                    {
                        "Producto": df_g["nombre_producto"],
                        "Código": df_g["codigo_interno"].fillna("-"),
                        "Cantidad": df_g["cantidad_texto"].fillna("1"),
                        "Costo Unit. Ref.": df_g["costo_unitario"].apply(fmt_soles),
                        "Subtotal Est.": df_g["subtotal_est"].apply(fmt_soles),
                        "Estado": df_g["es_registrado"].apply(lambda x: "✅ Registrado" if int(x or 0) == 1 else "🆕 No registrado"),
                    }
                )
                mostrar_tabla(df_g_tabla)

                if es_sin_prov:
                    lineas_wsp_g = ["Lista de compras (productos sin proveedor asignado):"]
                else:
                    lineas_wsp_g = [f"Hola{(' ' + cont_g) if cont_g else ''}, te envío mi pedido para {grupo}:"]
                for num_k, (_, rg) in enumerate(df_g.iterrows(), start=1):
                    lineas_wsp_g.append(f"{num_k}. {rg['nombre_producto']} — Cant: {rg['cantidad_texto']}")
                st.caption("📱 Listo para copiar y enviar por WhatsApp:")
                st.code("\n".join(lineas_wsp_g), language=None)

                col_gq1, col_gq2, col_gq3 = st.columns([2.5, 1.2, 1.3])
                with col_gq1:
                    opc_quitar = [f"{r['nombre_producto']} ({r['cantidad_texto']})" for _, r in df_g.iterrows()]
                    sel_item_g = st.selectbox("Selecciona un ítem:", opc_quitar, key=f"lf_sel_q_{idx_g}", label_visibility="collapsed")
                with col_gq2:
                    if st.button("❌ Quitar ítem", key=f"lf_btn_q_{idx_g}"):
                        idx_sel_q = opc_quitar.index(sel_item_g)
                        id_del_lf = int(df_g.loc[idx_sel_q, "id"])
                        with conn.session as s:
                            s.execute(text("DELETE FROM lista_compras_final WHERE id = :lid"), dict(lid=id_del_lf))
                            s.commit()
                        st.rerun()
                with col_gq3:
                    if st.button("🧹 Quitar grupo", key=f"lf_btn_qg_{idx_g}"):
                        with conn.session as s:
                            if es_sin_prov:
                                s.execute(text("DELETE FROM lista_compras_final WHERE proveedor_nombre IS NULL OR TRIM(proveedor_nombre) = ''"))
                            else:
                                s.execute(text("DELETE FROM lista_compras_final WHERE proveedor_nombre = :pnom"), dict(pnom=grupo))
                            s.commit()
                        st.rerun()

                idx_sel_cam = opc_quitar.index(sel_item_g)
                row_sel_cam = df_g.loc[idx_sel_cam]
                pid_cam = int(row_sel_cam["producto_id"]) if pd.notna(row_sel_cam["producto_id"]) else None
                provs_del_item = mapa_provs_lf.get(pid_cam, []) if pid_cam is not None else []
                ids_provs_reg = {pp["proveedor_id"]: pp for pp in provs_del_item}

                opciones_dest = []
                dest_meta = {}
                for i_pp, pp in enumerate(provs_del_item):
                    etiq = f"{'🏆' if i_pp == 0 else '🤝'} {pp['proveedor_nombre']} — {fmt_soles(pp['precio_compra'])} (Registrado)"
                    opciones_dest.append(etiq)
                    dest_meta[etiq] = {
                        "proveedor_id": pp["proveedor_id"],
                        "proveedor_nombre": pp["proveedor_nombre"],
                        "proveedor_telefono": pp["proveedor_telefono"],
                        "proveedor_contacto": pp["proveedor_contacto"],
                        "costo_unitario": pp["precio_compra"] if pp["precio_compra"] > 0 else float(row_sel_cam["costo_unitario"] or 0.0),
                    }

                if not df_all_provs_lf.empty:
                    for _, pr_row in df_all_provs_lf.iterrows():
                        pr_id = int(pr_row["id"])
                        if pr_id in ids_provs_reg:
                            continue
                        pr_nom = str(pr_row["nombre"]).strip()
                        etiq = f"➕ {pr_nom}"
                        opciones_dest.append(etiq)
                        dest_meta[etiq] = {
                            "proveedor_id": pr_id,
                            "proveedor_nombre": pr_nom,
                            "proveedor_telefono": str(pr_row["telefono"]).strip() if pd.notna(pr_row["telefono"]) else "",
                            "proveedor_contacto": str(pr_row["contacto"]).strip() if pd.notna(pr_row["contacto"]) else "",
                            "costo_unitario": float(row_sel_cam["costo_unitario"] or 0.0),
                        }

                etiq_sin = "📦 Sin proveedor asignado"
                opciones_dest.append(etiq_sin)
                dest_meta[etiq_sin] = {
                    "proveedor_id": None,
                    "proveedor_nombre": None,
                    "proveedor_telefono": "",
                    "proveedor_contacto": "",
                    "costo_unitario": float(row_sel_cam["costo_unitario"] or 0.0),
                }

                col_cp1, col_cp2 = st.columns([2.5, 1.5])
                with col_cp1:
                    sel_dest_prov = st.selectbox(
                        "Cambiar / asignar proveedor al ítem seleccionado:",
                        opciones_dest,
                        key=f"lf_sel_cp_{idx_g}_{int(row_sel_cam['id'])}",
                    )
                with col_cp2:
                    st.write("")
                    if st.button("🔄 Cambiar Proveedor", key=f"lf_btn_cp_{idx_g}_{int(row_sel_cam['id'])}"):
                        meta = dest_meta[sel_dest_prov]
                        with conn.session as s:
                            s.execute(
                                text(
                                    """
                                    UPDATE lista_compras_final
                                    SET proveedor_id = :pid_p,
                                        proveedor_nombre = :pnom,
                                        proveedor_telefono = :ptel,
                                        proveedor_contacto = :pcont,
                                        costo_unitario = :cu
                                    WHERE id = :lid
                                    """
                                ),
                                dict(
                                    pid_p=meta["proveedor_id"],
                                    pnom=meta["proveedor_nombre"],
                                    ptel=meta["proveedor_telefono"],
                                    pcont=meta["proveedor_contacto"],
                                    cu=float(meta["costo_unitario"]),
                                    lid=int(row_sel_cam["id"]),
                                ),
                            )
                            s.commit()
                        st.session_state["lista_final_msg"] = f"🔄 **{row_sel_cam['nombre_producto']}** movido a **{meta['proveedor_nombre'] or '📦 Productos sin proveedor asignado'}** ({fmt_soles(meta['costo_unitario'])})."
                        st.rerun()


_STOPWORDS_CODIGO = {
    "de", "del", "la", "las", "el", "los", "para", "por", "con", "sin", "en", "y", "x", "un", "una",
}


def _generar_codigo_unico_boleta(nombre: str, codigos_ocupados_lower: set, fallback_idx: int = 1) -> str:
    """Genera un código interno legible y garantiza que no exista en BD ni en la misma boleta."""
    palabras = [
        p for p in normalizar_texto(nombre).split() if p and p not in _STOPWORDS_CODIGO
    ]
    if not palabras:
        palabras = [p for p in normalizar_texto(nombre).split() if p]

    partes = []
    for p in palabras[:3]:
        partes.append(p[:4] if len(partes) == 0 else p[:3])

    base = "-".join(partes) if partes else f"prod-{fallback_idx}"
    base = base[:16].strip("-") or f"prod-{fallback_idx}"
    base = base[0].upper() + base[1:]

    cand = base
    suf = 2
    while cand.lower() in codigos_ocupados_lower:
        cand = f"{base[:12]}-{suf}"
        suf += 1
    codigos_ocupados_lower.add(cand.lower())
    return cand


def vista_asistente_ia(conn):
    st.header("Asistente IA (Voz, Consultas y Boletas de Compra)")
    st.caption("Habla por micrófono, escribe consultas o instrucciones, o sube/toma foto a tus boletas de compra. **Siempre verás qué cambiará para confirmar antes de guardar.**")
    asegurar_tabla_consultas(conn)

    if "voz_success_msg" in st.session_state:
        st.success(st.session_state.pop("voz_success_msg"))
    if "boleta_success_msg" in st.session_state:
        st.success(st.session_state.pop("boleta_success_msg"))

    api_key_guardada = obtener_gemini_api_key()
    if api_key_guardada:
        st.success("🔑 Gemini API Key lista desde `secrets.toml`.")
        api_key_voz = api_key_guardada
    else:
        api_key_voz = st.text_input("🔑 Ingresa tu Gemini API Key:", type="password", key="api_key_voz_ia").strip()

    with st.expander("⚙️ Configuración de Modelo Gemini", expanded=False):
        modelo_voz = st.selectbox(
            "🤖 Modelo Gemini:",
            ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
            index=0,
            key="modelo_voz_ia",
        )

    col_in1, col_in2 = st.columns(2)
    with col_in1:
        with st.container(border=True):
            st.markdown("#### 🎤 Hablar por micrófono")
            audio_grabado = st.audio_input("Pulsa el micrófono para dictar tu orden o pregunta:", key="audio_instruccion_ia")
            if audio_grabado is not None:
                if st.button("🤖 Procesar Audio con Gemini", type="primary", disabled=not bool(api_key_voz)):
                    with st.spinner("Escuchando tu instrucción y consultando tu base de datos..."):
                        try:
                            ctx_txt, _ = construir_contexto_asistente(conn)
                            resultado = procesar_instruccion_asistente(
                                audio_grabado.getvalue(),
                                audio_grabado.type or "audio/wav",
                                None,
                                ctx_txt,
                                api_key_voz,
                                modelo=modelo_voz,
                            )
                            st.session_state.pop("boleta_items_ia", None)
                            st.session_state.pop("boleta_preview_bytes", None)
                            st.session_state["voz_resultado"] = resultado
                            st.session_state["voz_run_id"] = st.session_state.get("voz_run_id", 0) + 1
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Error al procesar el audio: {e}")

    with col_in2:
        with st.container(border=True):
            st.markdown("#### ⌨️ Consulta o Instrucción Escrita")
            texto_instruccion = st.text_input(
                "Escribe lo que quieras consultar, calcular o registrar:",
                placeholder="Ej: ¿Cuánto gané en octubre sabiendo que el alquiler es 1150 soles?",
                key="texto_instruccion_ia",
            )
            if st.button("🚀 Procesar Consulta / Orden", type="primary", disabled=not bool(api_key_voz) or not bool(texto_instruccion.strip())):
                with st.spinner("Analizando tu instrucción con tus datos reales..."):
                    try:
                        ctx_txt, _ = construir_contexto_asistente(conn)
                        resultado = procesar_instruccion_asistente(
                            None, None, texto_instruccion.strip(), ctx_txt, api_key_voz, modelo=modelo_voz
                        )
                        st.session_state.pop("boleta_items_ia", None)
                        st.session_state.pop("boleta_preview_bytes", None)
                        st.session_state["voz_resultado"] = resultado
                        st.session_state["voz_run_id"] = st.session_state.get("voz_run_id", 0) + 1
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Error al procesar la instrucción: {e}")

    st.caption("💡 **Ejemplos rápidos (haz clic para consultar al instante):**")
    col_ej1, col_ej2, col_ej3 = st.columns(3)
    ejemplo_click = None
    with col_ej1:
        if st.button("📊 Octubre con alquiler S/ 1,150", disabled=not bool(api_key_voz)):
            ejemplo_click = "¿Cuánto gané en octubre sabiendo que el alquiler del local es 1150 soles?"
    with col_ej2:
        if st.button("📈 Ventas y gastos de este mes", disabled=not bool(api_key_voz)):
            ejemplo_click = "Dame el resumen de ventas, ganancia bruta y gastos de este mes."
    with col_ej3:
        if st.button("🏆 Top 5 más vendidos y stock", disabled=not bool(api_key_voz)):
            ejemplo_click = "¿Cuáles son mis 5 productos más vendidos y cuánto stock me queda de cada uno?"

    if ejemplo_click:
        with st.spinner("Calculando con tus datos reales..."):
            try:
                ctx_txt, _ = construir_contexto_asistente(conn)
                resultado = procesar_instruccion_asistente(
                    None, None, ejemplo_click, ctx_txt, api_key_voz, modelo=modelo_voz
                )
                st.session_state.pop("boleta_items_ia", None)
                st.session_state.pop("boleta_preview_bytes", None)
                st.session_state["voz_resultado"] = resultado
                st.session_state["voz_run_id"] = st.session_state.get("voz_run_id", 0) + 1
                st.rerun()
            except Exception as e:
                st.error(f"❌ Error al procesar el ejemplo: {e}")

    with st.container(border=True):
        st.markdown("#### 📸 Subir o Tomar Foto de Boleta de Compra")
        st.caption("Carga una imagen o PDF de tu boleta de compra, o tómale foto con la cámara. Gemini detectará los productos y te mostrará exactamente qué cambiará antes de confirmar.")

        modo_captura = st.radio(
            "¿Cómo deseas cargar la boleta?",
            ["📁 Subir archivo (JPG, PNG, WEBP, PDF)", "📷 Tomar foto con cámara"],
            horizontal=True,
            key="modo_captura_boleta_ia",
        )

        archivo_boleta = None
        if modo_captura.startswith("📁"):
            archivo_boleta = st.file_uploader(
                "Selecciona la imagen o PDF de tu boleta de compra:",
                type=["jpg", "jpeg", "png", "webp", "pdf"],
                key="uploader_boleta_ia",
            )
        else:
            archivo_boleta = st.camera_input("Toma una foto clara de la boleta:", key="camera_boleta_ia")

        if archivo_boleta is not None:
            file_bytes = archivo_boleta.getvalue()
            mime_type = archivo_boleta.type or "image/jpeg"
            col_prev, col_act = st.columns([1, 2])
            with col_prev:
                if mime_type.startswith("image/"):
                    st.image(file_bytes, caption=archivo_boleta.name, use_container_width=True)
                else:
                    st.info(f"📄 Archivo cargado: **{archivo_boleta.name}** ({len(file_bytes) / 1024:.1f} KB)")
            with col_act:
                if st.button("🤖 Leer Boleta de Compra con Gemini", type="primary", disabled=not bool(api_key_voz)):
                    with st.spinner("Analizando boleta con Gemini y buscando coincidencias en tu inventario..."):
                        try:
                            df_cat_scan = conn.query(
                                "SELECT id, codigo_interno, nombre, unidad_medida, stock, precio_compra, precio_venta FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' ORDER BY nombre",
                                ttl=0,
                            )
                            df_provs_scan = conn.query(
                                "SELECT id, nombre FROM proveedores ORDER BY nombre ASC",
                                ttl=0,
                            )
                            res_boleta = analizar_boleta_con_gemini(
                                file_bytes,
                                mime_type,
                                df_cat_scan,
                                api_key_voz,
                                modelo=modelo_voz,
                                df_proveedores=df_provs_scan,
                            )
                            items_extraidos = (
                                res_boleta.get("items", [])
                                if isinstance(res_boleta, dict)
                                else (res_boleta or [])
                            )
                            if not items_extraidos:
                                st.warning("Gemini no detectó líneas de productos en esta imagen. Prueba con una foto más nítida.")
                            else:
                                st.session_state.pop("voz_resultado", None)
                                st.session_state["boleta_items_ia"] = items_extraidos
                                st.session_state["boleta_proveedor_ia"] = {
                                    "id": res_boleta.get("proveedor_id") if isinstance(res_boleta, dict) else None,
                                    "nombre": res_boleta.get("proveedor_detectado", "") if isinstance(res_boleta, dict) else "",
                                    "telefono": res_boleta.get("proveedor_telefono", "") if isinstance(res_boleta, dict) else "",
                                    "direccion": res_boleta.get("proveedor_direccion", "") if isinstance(res_boleta, dict) else "",
                                }
                                st.session_state["boleta_scan_id"] = st.session_state.get("boleta_scan_id", 0) + 1
                                st.session_state["boleta_preview_bytes"] = file_bytes if mime_type.startswith("image/") else None
                                st.rerun()
                        except Exception as e:
                            st.error(f"❌ Error al analizar la boleta con Gemini: {e}")

    # PANEL DE REVISIÓN Y CONFIRMACIÓN DE BOLETA DE COMPRA
    items_ia = st.session_state.get("boleta_items_ia", [])
    if items_ia:
        st.divider()
        st.subheader(f"Revisión de Boleta Detectada ({len(items_ia)} ítems)")
        st.write("Revisa cada línea, cambia a **🆕 Crear producto nuevo** cuando haga falta y confirma abajo en **un solo clic**.")

        if st.session_state.get("boleta_preview_bytes"):
            with st.expander("🖼️ Ver imagen de la boleta mientras revisas", expanded=False):
                st.image(st.session_state["boleta_preview_bytes"], use_container_width=True)

        df_catalogo = conn.query(
            "SELECT id, codigo_interno, nombre, categoria, unidad_medida, stock, precio_compra, precio_venta FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' ORDER BY nombre",
            ttl=0,
        )
        df_todos_codigos = conn.query("SELECT codigo_interno FROM productos", ttl=0)
        codigos_existentes_lower = {
            str(c).strip().lower()
            for c in (df_todos_codigos["codigo_interno"].tolist() if not df_todos_codigos.empty else [])
            if str(c).strip()
        }
        codigos_reservados_lower = set(codigos_existentes_lower)

        df_provs = conn.query("SELECT id, nombre FROM proveedores ORDER BY nombre ASC", ttl=0)
        proveedores_dict = dict(zip(df_provs["nombre"], df_provs["id"])) if not df_provs.empty else {}
        prov_nombre_por_id = {int(pid): pnom for pnom, pid in proveedores_dict.items()}

        productos_by_id = {}
        opciones_existentes = []
        id_por_opcion = {}
        opcion_por_id = {}
        if not df_catalogo.empty:
            for _, row in df_catalogo.iterrows():
                pid = int(row["id"])
                productos_by_id[pid] = row
                etiqueta = f"{row['nombre']} [{row['unidad_medida']}] (Cod: {row['codigo_interno']} | Stock: {fmt_cant(row['stock'])})"
                opciones_existentes.append(etiqueta)
                id_por_opcion[etiqueta] = pid
                opcion_por_id[pid] = etiqueta

        scan_id = st.session_state.get("boleta_scan_id", 0)
        prov_ia_meta = st.session_state.get("boleta_proveedor_ia") or {}
        prov_id_ia = prov_ia_meta.get("id")
        prov_nom_ia = str(prov_ia_meta.get("nombre", "") or "").strip()
        prov_tel_ia = str(prov_ia_meta.get("telefono", "") or "").strip()
        prov_dir_ia = str(prov_ia_meta.get("direccion", "") or "").strip()

        lista_opts_prov = ["-- Sin proveedor --"] + list(proveedores_dict.keys())
        idx_prov_def = 0
        if prov_id_ia in prov_nombre_por_id:
            idx_prov_def = lista_opts_prov.index(prov_nombre_por_id[prov_id_ia])

        with st.container(border=True):
            st.markdown("#### 🤝 Proveedor de esta boleta")
            if prov_id_ia in prov_nombre_por_id:
                st.caption(f"🟢 Proveedor detectado y encontrado en tu lista: **{prov_nombre_por_id[prov_id_ia]}**")
                idx_modo_prov = 0
            elif prov_nom_ia:
                st.info(
                    f"🧾 Proveedor detectado en la boleta: **{prov_nom_ia}** (aún no figura en tu lista). "
                    "Puedes registrarlo aquí mismo o elegir uno existente."
                )
                idx_modo_prov = 1
            else:
                idx_modo_prov = 0

            modo_prov = st.radio(
                "Proveedor de la boleta",
                ["📋 Usar proveedor existente / Sin proveedor", "➕ Registrar proveedor nuevo"],
                index=idx_modo_prov,
                horizontal=True,
                label_visibility="collapsed",
                key=f"boleta_modo_prov_{scan_id}",
            )

            crear_prov_nuevo = False
            prov_boleta_id = None
            nuevo_prov_nombre = ""
            nuevo_prov_tel = ""
            nuevo_prov_contacto = ""
            nuevo_prov_dir = ""

            if modo_prov == "📋 Usar proveedor existente / Sin proveedor":
                prov_sel_nombre = st.selectbox(
                    "Selecciona proveedor (se vinculará a los productos de esta boleta):",
                    lista_opts_prov,
                    index=idx_prov_def,
                    key=f"boleta_prov_{scan_id}",
                )
                prov_boleta_id = int(proveedores_dict[prov_sel_nombre]) if prov_sel_nombre in proveedores_dict else None
            else:
                crear_prov_nuevo = True
                col_np_p1, col_np_p2 = st.columns([2, 1])
                with col_np_p1:
                    nuevo_prov_nombre = st.text_input(
                        "Nombre / Empresa del Proveedor *",
                        value=prov_nom_ia,
                        key=f"boleta_np_nom_{scan_id}",
                    )
                with col_np_p2:
                    nuevo_prov_tel = st.text_input(
                        "Teléfono / Celular (opcional)",
                        value=prov_tel_ia,
                        key=f"boleta_np_tel_{scan_id}",
                    )
                with st.expander("⚙️ Más datos del proveedor (Contacto, Dirección)", expanded=False):
                    col_np_p3, col_np_p4 = st.columns(2)
                    with col_np_p3:
                        nuevo_prov_contacto = st.text_input(
                            "Persona de Contacto (opcional)",
                            value="",
                            key=f"boleta_np_cont_{scan_id}",
                        )
                    with col_np_p4:
                        nuevo_prov_dir = st.text_input(
                            "Dirección (opcional)",
                            value=prov_dir_ia,
                            key=f"boleta_np_dir_{scan_id}",
                        )

        n_altos = sum(
            1 for it in items_ia if it.get("producto_id") in opcion_por_id and it.get("confianza") == "alta"
        )
        n_nuevos_o_rev = len(items_ia) - n_altos
        st.caption(
            f"📌 Resumen rápido: **{n_altos}** con coincidencia alta  |  **{n_nuevos_o_rev}** con poca coincidencia o nuevos"
        )

        unidades_disponibles = ["Unidad", "Docena", "Metro", "Kilo", "Litro", "Caja"]
        filas_confirmar = []
        resumen_cambios_boleta = []
        total_boleta_estimado = 0.0

        for i, item in enumerate(items_ia):
            conf = item.get("confianza", "media")
            badge = "🟢 Alta" if conf == "alta" else ("🟡 Media" if conf == "media" else "🔴 Nueva / Revisar")

            with st.container(border=True):
                col_h1, col_h2 = st.columns([4, 1])
                with col_h1:
                    incluir = st.checkbox(
                        f"**Ítem #{i + 1}:** {item['descripcion_boleta']}  —  Coincidencia: {badge}",
                        value=True,
                        key=f"ia_inc_{scan_id}_{i}",
                    )
                with col_h2:
                    st.caption(f"Cant. boleta: {fmt_cant(item['cantidad'])}")

                if item.get("nota"):
                    st.warning(f"⚠️ Nota IA: {item['nota']}")

                if not incluir:
                    continue

                pid_sugerido = item.get("producto_id")
                tiene_match_valido = pid_sugerido in opcion_por_id

                if not opciones_existentes:
                    modo_item = "🆕 Crear producto nuevo"
                    st.caption("ℹ️ Tu catálogo activo está vacío; se registrará como producto nuevo.")
                else:
                    if conf == "media" and tiene_match_valido:
                        st.info(
                            f"🟡 Poca coincidencia segura: se parece a **{productos_by_id[pid_sugerido]['nombre']}**. "
                            "Si es otro producto distinto, cambia a **🆕 Crear producto nuevo**."
                        )
                    elif conf == "baja" and tiene_match_valido:
                        st.caption(
                            f"🔴 Coincidencia baja (más parecido: **{productos_by_id[pid_sugerido]['nombre']}**). "
                            "Preseleccionado para crear como nuevo; cambia a **🔄 Asociar a existente** si es el mismo."
                        )

                    idx_modo_def = 1 if (not tiene_match_valido or conf == "baja") else 0
                    modo_item = st.radio(
                        "Acción para este ítem",
                        ["🔄 Asociar a existente", "🆕 Crear producto nuevo"],
                        index=idx_modo_def,
                        horizontal=True,
                        label_visibility="collapsed",
                        key=f"ia_modo_{scan_id}_{i}",
                    )

                if modo_item == "🔄 Asociar a existente":
                    idx_prod_def = opciones_existentes.index(opcion_por_id[pid_sugerido]) if tiene_match_valido else 0
                    opcion_sel = st.selectbox(
                        "Producto en tu inventario:",
                        opciones_existentes,
                        index=idx_prod_def,
                        key=f"ia_prod_{scan_id}_{i}",
                    )
                    pid_sel = id_por_opcion[opcion_sel]
                    p_row = productos_by_id[pid_sel]
                    u_med = p_row["unidad_medida"]
                    stock_act = float(p_row["stock"])
                    c_act = float(p_row["precio_compra"])
                    v_act = float(p_row["precio_venta"])

                    st.caption(
                        f"📏 Unidad: **{u_med}** | 📦 Stock actual: **{fmt_cant(stock_act)}** | 🏷️ Costo actual: **{fmt_soles(c_act)}** | 💰 Venta actual: **{fmt_soles(v_act)}**"
                    )

                    col_n1, col_n2, col_n3 = st.columns(3)
                    with col_n1:
                        cant_final = st.number_input(
                            f"Cantidad a sumar ({u_med})",
                            min_value=0.00001,
                            value=max(float(item["cantidad"]), 0.00001),
                            step=1.0,
                            format="%.5f",
                            key=f"ia_cant_{scan_id}_{i}",
                        )
                    with col_n2:
                        p_compra_final = st.number_input(
                            "Nuevo Precio Compra (S/)",
                            min_value=0.0,
                            value=max(float(item["precio_compra_unitario"]), 0.0),
                            step=0.10,
                            format="%.2f",
                            key=f"ia_pc_{scan_id}_{i}",
                        )
                    with col_n3:
                        p_venta_final = st.number_input(
                            "Nuevo Precio Venta (S/)",
                            min_value=0.0,
                            value=max(v_act, 0.0),
                            step=0.10,
                            format="%.2f",
                            key=f"ia_pv_{scan_id}_{i}_{pid_sel}",
                        )

                    subtotal_item = cant_final * p_compra_final
                    total_boleta_estimado += subtotal_item
                    stock_nuevo = stock_act + cant_final
                    st.caption(f"💵 Subtotal ítem: **{fmt_soles(subtotal_item)}**  |  📦 Stock quedará en: **{fmt_cant(stock_nuevo)} {u_med}**")

                    filas_confirmar.append(
                        {
                            "es_nuevo": False,
                            "producto_id": pid_sel,
                            "nombre": p_row["nombre"],
                            "cantidad": float(cant_final),
                            "precio_compra": float(p_compra_final),
                            "precio_venta": float(p_venta_final),
                        }
                    )
                    resumen_cambios_boleta.append(
                        {
                            "Acción": "🔄 Actualizar",
                            "Producto": p_row["nombre"],
                            "Cambio en Stock": f"{fmt_cant(stock_act)} → {fmt_cant(stock_nuevo)} (+{fmt_cant(cant_final)} {u_med})",
                            "Precio Compra": f"{fmt_soles(c_act)} → {fmt_soles(p_compra_final)}",
                            "Precio Venta": f"{fmt_soles(v_act)} → {fmt_soles(p_venta_final)}" + (" (cambia)" if abs(p_venta_final - v_act) > 1e-6 else ""),
                            "Subtotal Compra": fmt_soles(subtotal_item),
                        }
                    )
                else:
                    nom_sug = str(item.get("nombre_sugerido") or item["descripcion_boleta"]).strip()
                    cat_sug = (
                        item.get("categoria_sugerida")
                        if item.get("categoria_sugerida") in CATEGORIAS_DISPONIBLES
                        else "Otros"
                    )
                    uni_sug = (
                        item.get("unidad_sugerida")
                        if item.get("unidad_sugerida") in unidades_disponibles
                        else "Unidad"
                    )
                    cod_sug = _generar_codigo_unico_boleta(nom_sug, codigos_reservados_lower, i + 1)
                    sideal_sug = float(max(math.ceil(float(item["cantidad"])), 10))

                    col_np1, col_np2, col_np3, col_np4 = st.columns([2.5, 1, 1, 1])
                    with col_np1:
                        nuevo_nom = st.text_input(
                            "Nombre del producto",
                            value=nom_sug,
                            key=f"ia_nnom_{scan_id}_{i}",
                        )
                    with col_np2:
                        cant_final = st.number_input(
                            "Cantidad",
                            min_value=0.00001,
                            value=max(float(item["cantidad"]), 0.00001),
                            step=1.0,
                            format="%.5f",
                            key=f"ia_ncant_{scan_id}_{i}",
                        )
                    with col_np3:
                        p_compra_final = st.number_input(
                            "Costo (S/)",
                            min_value=0.0,
                            value=max(float(item["precio_compra_unitario"]), 0.0),
                            step=0.10,
                            format="%.2f",
                            key=f"ia_npc_{scan_id}_{i}",
                        )
                    with col_np4:
                        p_venta_final = st.number_input(
                            "Venta (S/)",
                            min_value=0.0,
                            value=0.0,
                            step=0.10,
                            format="%.2f",
                            key=f"ia_npv_{scan_id}_{i}",
                        )

                    with st.expander("⚙️ Detalles (Código, Categoría, Unidad, Stock Ideal)", expanded=False):
                        col_det1, col_det2, col_det3, col_det4 = st.columns(4)
                        with col_det1:
                            nuevo_cod = st.text_input(
                                "Código Interno",
                                value=cod_sug,
                                key=f"ia_ncod_{scan_id}_{i}",
                            )
                        with col_det2:
                            nueva_cat = st.selectbox(
                                "Categoría",
                                CATEGORIAS_DISPONIBLES,
                                index=CATEGORIAS_DISPONIBLES.index(cat_sug),
                                key=f"ia_ncat_{scan_id}_{i}",
                            )
                        with col_det3:
                            nueva_uni = st.selectbox(
                                "Unidad",
                                unidades_disponibles,
                                index=unidades_disponibles.index(uni_sug),
                                key=f"ia_nuni_{scan_id}_{i}",
                            )
                        with col_det4:
                            nuevo_sideal = st.number_input(
                                "Stock Ideal",
                                min_value=0.0,
                                value=sideal_sug,
                                step=1.0,
                                format="%.2f",
                                key=f"ia_nsi_{scan_id}_{i}",
                            )

                    subtotal_item = cant_final * p_compra_final
                    total_boleta_estimado += subtotal_item
                    st.caption(
                        f"🏷️ Cód: **{nuevo_cod.strip()}** | 📂 **{nueva_cat}** | 📏 **{nueva_uni}** | 🎯 Ideal: **{fmt_cant(nuevo_sideal)}** | 💵 Subtotal: **{fmt_soles(subtotal_item)}**"
                    )

                    filas_confirmar.append(
                        {
                            "es_nuevo": True,
                            "codigo_interno": nuevo_cod.strip(),
                            "nombre": nuevo_nom.strip(),
                            "categoria": nueva_cat,
                            "unidad_medida": nueva_uni,
                            "stock_ideal": float(nuevo_sideal),
                            "cantidad": float(cant_final),
                            "precio_compra": float(p_compra_final),
                            "precio_venta": float(p_venta_final),
                        }
                    )
                    resumen_cambios_boleta.append(
                        {
                            "Acción": "🆕 Crear nuevo",
                            "Producto": nuevo_nom.strip() or "(Sin nombre)",
                            "Cambio en Stock": f"0 → {fmt_cant(cant_final)} (+{fmt_cant(cant_final)} {nueva_uni})",
                            "Precio Compra": fmt_soles(p_compra_final),
                            "Precio Venta": fmt_soles(p_venta_final),
                            "Subtotal Compra": fmt_soles(subtotal_item),
                        }
                    )

        st.divider()
        st.subheader("Resumen de cambios que se aplicarán al confirmar")
        if resumen_cambios_boleta:
            mostrar_tabla(pd.DataFrame(resumen_cambios_boleta))
        else:
            st.warning("No hay ítems seleccionados para aplicar.")

        col_m1, col_m2 = st.columns(2)
        col_m1.metric("Ítems a aplicar", f"{len(filas_confirmar)}")
        col_m2.metric("Costo Total de la Boleta", fmt_soles(total_boleta_estimado))

        col_b1, col_b2 = st.columns(2)
        with col_b1:
            if st.button("✅ Confirmar Cambios y Actualizar Inventario", type="primary", disabled=len(filas_confirmar) == 0):
                errores_validacion = []
                if crear_prov_nuevo:
                    nom_p_nuevo = nuevo_prov_nombre.strip()
                    if not nom_p_nuevo:
                        errores_validacion.append("Ingresa el nombre del nuevo proveedor o cambia a '📋 Usar proveedor existente / Sin proveedor'.")
                    elif nom_p_nuevo.lower() in {k.strip().lower() for k in proveedores_dict.keys()}:
                        errores_validacion.append(
                            f"El proveedor '{nom_p_nuevo}' ya está registrado. Selecciónalo en '📋 Usar proveedor existente / Sin proveedor' o usa otro nombre."
                        )

                codigos_lote_vistos = set()
                for f in filas_confirmar:
                    if not f["es_nuevo"]:
                        continue
                    nom_lbl = f["nombre"] or "(sin nombre)"
                    cod_val = f["codigo_interno"]
                    if not cod_val or not f["nombre"]:
                        errores_validacion.append(f"El ítem nuevo '{nom_lbl}' necesita código y nombre.")
                    if float(f["precio_venta"]) <= 0:
                        errores_validacion.append(f"El producto nuevo '{nom_lbl}' necesita un Precio de Venta mayor a S/ 0.00.")
                    if cod_val:
                        cod_l = cod_val.lower()
                        if cod_l in codigos_existentes_lower:
                            errores_validacion.append(f"El código '{cod_val}' de '{nom_lbl}' ya existe en el inventario. Cámbialo en ⚙️ Detalles.")
                        elif cod_l in codigos_lote_vistos:
                            errores_validacion.append(f"El código '{cod_val}' está repetido entre dos productos nuevos de esta boleta.")
                        codigos_lote_vistos.add(cod_l)

                if errores_validacion:
                    for err in errores_validacion:
                        st.warning(f"⚠️ {err}")
                else:
                    try:
                        asegurar_tabla_producto_proveedores(conn)
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        creados = 0
                        actualizados = 0
                        prov_creado_nombre = ""
                        with conn.session as s:
                            prov_id_final = prov_boleta_id
                            if crear_prov_nuevo:
                                res_prov = s.execute(
                                    text(
                                        """
                                        INSERT INTO proveedores (nombre, contacto, telefono, direccion)
                                        VALUES (:nombre, :contacto, :telefono, :direccion)
                                        RETURNING id
                                        """
                                    ),
                                    dict(
                                        nombre=nuevo_prov_nombre.strip(),
                                        contacto=nuevo_prov_contacto.strip(),
                                        telefono=nuevo_prov_tel.strip(),
                                        direccion=nuevo_prov_dir.strip(),
                                    ),
                                )
                                prov_id_final = int(res_prov.fetchone()[0])
                                prov_creado_nombre = nuevo_prov_nombre.strip()

                            for fila in filas_confirmar:
                                costo_total_fila = fila["cantidad"] * fila["precio_compra"]
                                if fila["es_nuevo"]:
                                    res_np = s.execute(
                                        text(
                                            """
                                            INSERT INTO productos (codigo_interno, nombre, categoria, unidad_medida, stock, stock_ideal, precio_venta, precio_compra, proveedor_id)
                                            VALUES (:codigo, :nombre, :categoria, :unidad, :stock, :stock_ideal, :precio_venta, :precio_compra, :prov_id)
                                            RETURNING id
                                            """
                                        ),
                                        dict(
                                            codigo=fila["codigo_interno"],
                                            nombre=fila["nombre"],
                                            categoria=fila["categoria"],
                                            unidad=fila["unidad_medida"],
                                            stock=fila["cantidad"],
                                            stock_ideal=fila["stock_ideal"],
                                            precio_venta=fila["precio_venta"],
                                            precio_compra=fila["precio_compra"],
                                            prov_id=prov_id_final,
                                        ),
                                    )
                                    nuevo_pid = int(res_np.fetchone()[0])
                                    if prov_id_final is not None:
                                        s.execute(
                                            text(
                                                """
                                                INSERT INTO producto_proveedores (producto_id, proveedor_id, precio_compra, es_principal)
                                                VALUES (:p_id, :prov_id, :p_c, 1)
                                                """
                                            ),
                                            dict(
                                                p_id=nuevo_pid,
                                                prov_id=prov_id_final,
                                                p_c=fila["precio_compra"],
                                            ),
                                        )
                                    s.execute(
                                        text(
                                            """
                                            INSERT INTO compras (producto_id, cantidad, precio_compra_anterior, precio_compra_nuevo, precio_venta_anterior, precio_venta_nuevo, costo_total, fecha_hora)
                                            VALUES (:p_id, :cant, 0.0, :p_c_nue, 0.0, :p_v_nue, :c_tot, :f_h)
                                            """
                                        ),
                                        dict(
                                            p_id=nuevo_pid,
                                            cant=fila["cantidad"],
                                            p_c_nue=fila["precio_compra"],
                                            p_v_nue=fila["precio_venta"],
                                            c_tot=costo_total_fila,
                                            f_h=fecha_ahora,
                                        ),
                                    )
                                    creados += 1
                                else:
                                    pid_int = int(fila["producto_id"])
                                    row_actual = s.execute(
                                        text("SELECT stock, precio_compra, precio_venta, proveedor_id FROM productos WHERE id = :p_id"),
                                        dict(p_id=pid_int),
                                    ).fetchone()
                                    s_act = float(row_actual[0]) if row_actual and row_actual[0] is not None else 0.0
                                    c_act = float(row_actual[1]) if row_actual and row_actual[1] is not None else 0.0
                                    v_act = float(row_actual[2]) if row_actual and row_actual[2] is not None else 0.0
                                    prov_act_prod = row_actual[3] if row_actual and len(row_actual) > 3 else None
                                    nuevo_stock = s_act + fila["cantidad"]

                                    s.execute(
                                        text(
                                            """
                                            INSERT INTO compras (producto_id, cantidad, precio_compra_anterior, precio_compra_nuevo, precio_venta_anterior, precio_venta_nuevo, costo_total, fecha_hora)
                                            VALUES (:p_id, :cant, :p_c_ant, :p_c_nue, :p_v_ant, :p_v_nue, :c_tot, :f_h)
                                            """
                                        ),
                                        dict(
                                            p_id=pid_int,
                                            cant=fila["cantidad"],
                                            p_c_ant=c_act,
                                            p_c_nue=fila["precio_compra"],
                                            p_v_ant=v_act,
                                            p_v_nue=fila["precio_venta"],
                                            c_tot=costo_total_fila,
                                            f_h=fecha_ahora,
                                        ),
                                    )
                                    s.execute(
                                        text(
                                            """
                                            UPDATE productos
                                            SET stock = :n_stock, precio_compra = :n_p_compra, precio_venta = :n_p_venta
                                            WHERE id = :p_id
                                            """
                                        ),
                                        dict(
                                            n_stock=nuevo_stock,
                                            n_p_compra=fila["precio_compra"],
                                            n_p_venta=fila["precio_venta"],
                                            p_id=pid_int,
                                        ),
                                    )
                                    if prov_id_final is not None:
                                        row_pp = s.execute(
                                            text("SELECT id FROM producto_proveedores WHERE producto_id = :p_id AND proveedor_id = :prov_id"),
                                            dict(p_id=pid_int, prov_id=prov_id_final),
                                        ).fetchone()
                                        if row_pp:
                                            s.execute(
                                                text("UPDATE producto_proveedores SET precio_compra = :p_c WHERE id = :pp_id"),
                                                dict(p_c=fila["precio_compra"], pp_id=int(row_pp[0])),
                                            )
                                        else:
                                            es_princ = 1 if prov_act_prod is None else 0
                                            if prov_act_prod is None:
                                                s.execute(
                                                    text("UPDATE productos SET proveedor_id = :prov_id WHERE id = :p_id"),
                                                    dict(prov_id=prov_id_final, p_id=pid_int),
                                                )
                                            s.execute(
                                                text(
                                                    """
                                                    INSERT INTO producto_proveedores (producto_id, proveedor_id, precio_compra, es_principal)
                                                    VALUES (:p_id, :prov_id, :p_c, :es_p)
                                                    """
                                                ),
                                                dict(
                                                    p_id=pid_int,
                                                    prov_id=prov_id_final,
                                                    p_c=fila["precio_compra"],
                                                    es_p=es_princ,
                                                ),
                                            )
                                    if fila["precio_venta"] != v_act:
                                        s.execute(
                                            text(
                                                """
                                                INSERT INTO historial_precios (producto_id, precio_anterior, precio_nuevo, fecha_cambio)
                                                VALUES (:p_id, :v_ant, :v_nue, :f_h)
                                                """
                                            ),
                                            dict(
                                                p_id=pid_int,
                                                v_ant=v_act,
                                                v_nue=fila["precio_venta"],
                                                f_h=fecha_ahora,
                                            ),
                                        )
                                    actualizados += 1
                            s.commit()

                        st.session_state.pop("boleta_items_ia", None)
                        st.session_state.pop("boleta_proveedor_ia", None)
                        st.session_state.pop("boleta_preview_bytes", None)
                        msg_ok = (
                            f"🎉 ¡Boleta procesada con éxito! Productos actualizados: {actualizados} | Productos nuevos creados: {creados} | Costo total: {fmt_soles(total_boleta_estimado)}"
                        )
                        if prov_creado_nombre:
                            msg_ok += f" | Proveedor nuevo creado: {prov_creado_nombre}"
                        st.session_state["boleta_success_msg"] = msg_ok
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Error al guardar la boleta: {e}")
        with col_b2:
            if st.button("❌ Cancelar y Descartar Boleta", key=f"boleta_cancel_{scan_id}"):
                st.session_state.pop("boleta_items_ia", None)
                st.session_state.pop("boleta_proveedor_ia", None)
                st.session_state.pop("boleta_preview_bytes", None)
                st.rerun()

    # PANEL DE RESULTADO Y CONFIRMACIÓN (VOZ / CONSULTA ESCRITA)
    res_voz = st.session_state.get("voz_resultado")
    if res_voz:
        st.divider()
        run_id = st.session_state.get("voz_run_id", 0)
        tipo_acc = str(res_voz.get("tipo_accion", "no_entendido")).strip().lower()
        transcripcion = str(res_voz.get("transcripcion", "")).strip()
        resumen_corto = str(res_voz.get("resumen_corto", "")).strip()
        respuesta_md = str(res_voz.get("respuesta_markdown", "")).strip()
        metricas_clave = res_voz.get("metricas_clave") or []
        datos_acc = res_voz.get("datos") or {}

        etiquetas_tipo = {
            "calculo_o_consulta": "Cálculo / Consulta Financiera",
            "venta": "Borrador de Venta (Pendiente de Confirmación)",
            "consulta_no_hay": "Producto que Preguntan y No Hay (Pendiente de Confirmación)",
            "faltante": "Producto Faltante (Pendiente de Confirmación)",
            "gasto": "Registro de Gasto (Pendiente de Confirmación)",
            "compra": "Compra / Reposición (Pendiente de Confirmación)",
            "no_entendido": "Instrucción no reconocida",
        }
        st.subheader(etiquetas_tipo.get(tipo_acc, "Resultado del Asistente"))
        if transcripcion:
            st.info(f"🗣️ **Instrucción entendida:** \"{transcripcion}\"")

        if tipo_acc == "calculo_o_consulta":
            if isinstance(metricas_clave, list) and metricas_clave:
                renderizar_kpis_nogal(
                    [
                        {
                            "label": str(mk.get("label", "Dato")),
                            "value": str(mk.get("valor", "-")),
                            "tone": "copper",
                        }
                        for mk in metricas_clave[:4]
                        if isinstance(mk, dict)
                    ]
                )
            if respuesta_md:
                with st.container(border=True):
                    st.markdown(respuesta_md)
            if st.button("🧹 Limpiar resultado", key=f"voz_clear_{run_id}"):
                st.session_state.pop("voz_resultado", None)
                st.rerun()

        elif tipo_acc == "venta":
            df_cat_v = conn.query(
                "SELECT id, codigo_interno, nombre, unidad_medida, stock, precio_venta, precio_compra FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' ORDER BY nombre",
                ttl=0,
            )
            prods_map = {int(r["id"]): r for _, r in df_cat_v.iterrows()} if not df_cat_v.empty else {}
            opc_prods = [f"{r['nombre']} [{r['unidad_medida']}] — {fmt_soles(r['precio_venta'])} (Stock: {fmt_cant(r['stock'])})" for _, r in df_cat_v.iterrows()]
            id_por_opc = {opc_prods[i]: int(df_cat_v.iloc[i]["id"]) for i in range(len(opc_prods))}
            opc_por_id = {v: k for k, v in id_por_opc.items()}

            raw_items = datos_acc.get("items") or []
            if not raw_items or not opc_prods:
                st.warning("No se identificaron productos claros para la venta. Prueba mencionando el nombre del producto y cantidad.")
            else:
                st.write("⚠️ **Cambios que se aplicarán al confirmar la venta:**")
                items_confirmados = []
                total_calc = 0.0
                for idx_i, it in enumerate(raw_items):
                    pid_raw = it.get("producto_id")
                    try:
                        pid_raw = int(pid_raw) if pid_raw is not None else None
                    except (ValueError, TypeError):
                        pid_raw = None
                    idx_def = opc_prods.index(opc_por_id[pid_raw]) if pid_raw in opc_por_id else 0
                    with st.container(border=True):
                        c1, c2 = st.columns([3, 1])
                        with c1:
                            sel_opc = st.selectbox(
                                f"Producto #{idx_i + 1} (dicho: '{it.get('nombre_dicho', '')}'):",
                                opc_prods,
                                index=idx_def,
                                key=f"vv_prod_{run_id}_{idx_i}",
                            )
                        pid_sel = id_por_opc[sel_opc]
                        prow = prods_map[pid_sel]
                        with c2:
                            cant_v = st.number_input(
                                f"Cantidad ({prow['unidad_medida']})",
                                min_value=0.00001,
                                value=max(float(it.get("cantidad", 1.0) or 1.0), 0.00001),
                                step=0.5,
                                format="%.5f",
                                key=f"vv_cant_{run_id}_{idx_i}",
                            )
                        sub_i = cant_v * float(prow["precio_venta"])
                        total_calc += sub_i
                        stock_act_v = float(prow["stock"])
                        stock_desp_v = max(stock_act_v - cant_v, 0.0)
                        st.caption(
                            f"P. Unit: {fmt_soles(prow['precio_venta'])} | Subtotal: **{fmt_soles(sub_i)}** | "
                            f"📦 Stock: **{fmt_cant(stock_act_v)} → {fmt_cant(stock_desp_v)}** (-{fmt_cant(cant_v)} {prow['unidad_medida']})"
                        )
                        items_confirmados.append(
                            {
                                "id": pid_sel,
                                "nombre": prow["nombre"],
                                "unidad": prow["unidad_medida"],
                                "cantidad": float(cant_v),
                                "precio": float(prow["precio_venta"]),
                                "costo": float(prow["precio_compra"]),
                                "subtotal": float(sub_i),
                            }
                        )

                tot_sug = float(datos_acc.get("total_final")) if datos_acc.get("total_final") is not None else total_calc
                metodos_v = ["Efectivo", "Yape / Plin", "Mixto (Yape/Plin + Efectivo)"]
                met_raw = str(datos_acc.get("metodo_pago", "Efectivo"))
                met_idx = metodos_v.index(met_raw) if met_raw in metodos_v else 0

                col_vt1, col_vt2 = st.columns(2)
                with col_vt1:
                    total_final_v = st.number_input("Total Final a Cobrar (S/):", min_value=0.0, value=round(tot_sug, 2), step=0.10, format="%.2f", key=f"vv_tot_{run_id}")
                with col_vt2:
                    metodo_v = st.selectbox("Método de pago:", metodos_v, index=met_idx, key=f"vv_met_{run_id}")

                m_yape_v, m_efec_v = 0.0, 0.0
                if metodo_v == "Yape / Plin":
                    m_yape_v = total_final_v
                elif metodo_v == "Efectivo":
                    m_efec_v = total_final_v
                elif metodo_v == "Mixto (Yape/Plin + Efectivo)":
                    m_yape_v = st.number_input("Monto Yape/Plin (S/):", min_value=0.0, max_value=float(total_final_v), value=min(float(datos_acc.get("monto_yape") or total_final_v / 2), float(total_final_v)), step=0.5, format="%.2f", key=f"vv_yape_{run_id}")
                    m_efec_v = max(total_final_v - m_yape_v, 0.0)

                st.info(f"🧾 Se registrará 1 boleta por **{fmt_soles(total_final_v)}** ({metodo_v}) y se descontará el stock mostrado arriba.")

                col_vb1, col_vb2, col_vb3 = st.columns(3)
                with col_vb1:
                    if st.button("✅ Confirmar y Registrar Venta", type="primary", key=f"vv_ok_{run_id}"):
                        try:
                            fecha_v = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                            with conn.session as s:
                                res_v = s.execute(
                                    text("INSERT INTO ventas (fecha_hora, total, metodo_pago, monto_yape, monto_efectivo, anulada) VALUES (:f_h, :tot, :m_p, :m_y, :m_e, FALSE) RETURNING id"),
                                    dict(f_h=fecha_v, tot=float(total_final_v), m_p=metodo_v, m_y=float(m_yape_v), m_e=float(m_efec_v)),
                                )
                                vid = int(res_v.fetchone()[0])
                                factor = total_final_v / total_calc if total_calc > 0 else 1.0
                                for it_c in items_confirmados:
                                    sub_p = it_c["subtotal"] * factor
                                    pu_p = sub_p / it_c["cantidad"]
                                    s.execute(
                                        text("INSERT INTO detalle_ventas (venta_id, producto_id, cantidad, precio_unitario, precio_compra, subtotal) VALUES (:v_id, :p_id, :cant, :p_u, :p_c, :sub)"),
                                        dict(v_id=vid, p_id=int(it_c["id"]), cant=float(it_c["cantidad"]), p_u=float(pu_p), p_c=float(it_c["costo"]), sub=float(sub_p)),
                                    )
                                    s.execute(
                                        text("UPDATE productos SET stock = CASE WHEN stock >= :cant THEN stock - :cant ELSE 0 END WHERE id = :p_id"),
                                        dict(cant=float(it_c["cantidad"]), p_id=int(it_c["id"])),
                                    )
                                s.commit()
                            st.session_state.pop("voz_resultado", None)
                            st.session_state["voz_success_msg"] = f"🎉 ¡Venta registrada por voz! Boleta **#{vid:04d}** — Total: **{fmt_soles(total_final_v)}** ({metodo_v})."
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Error al registrar la venta: {e}")
                with col_vb2:
                    if st.button("🛒 Enviar al Carrito del POS", key=f"vv_pos_{run_id}"):
                        if "carrito" not in st.session_state:
                            st.session_state.carrito = []
                        st.session_state.carrito.extend(items_confirmados)
                        st.session_state["carrito_version"] = st.session_state.get("carrito_version", 0) + 1
                        st.session_state.pop("voz_resultado", None)
                        st.session_state["menu_actual"] = "Registrar Venta (POS)"
                        st.session_state["radio_diarias"] = "Registrar Venta (POS)"
                        st.session_state["radio_gestion"] = None
                        st.rerun()
                with col_vb3:
                    if st.button("❌ Cancelar", key=f"vv_cancel_{run_id}"):
                        st.session_state.pop("voz_resultado", None)
                        st.rerun()

        elif tipo_acc == "consulta_no_hay":
            prod_c = st.text_input("Producto consultado:", value=str(datos_acc.get("producto_consultado", "")), key=f"vc_prod_{run_id}")
            cat_raw = str(datos_acc.get("categoria", "Otros"))
            cat_idx = CATEGORIAS_DISPONIBLES.index(cat_raw) if cat_raw in CATEGORIAS_DISPONIBLES else len(CATEGORIAS_DISPONIBLES) - 1
            col_c1, col_c2 = st.columns(2)
            with col_c1:
                cat_c = st.selectbox("Categoría:", CATEGORIAS_DISPONIBLES, index=cat_idx, key=f"vc_cat_{run_id}")
                cant_c = st.text_input("Cantidad preguntada:", value=str(datos_acc.get("cantidad_preguntada", "")), key=f"vc_cant_{run_id}")
            with col_c2:
                pref_c = st.text_input("Marca / Precio ref.:", value=str(datos_acc.get("precio_referencia", "")), key=f"vc_pref_{run_id}")
                obs_c = st.text_input("Observación:", value=str(datos_acc.get("observacion", "")), key=f"vc_obs_{run_id}")
            reg_c = st.text_input("Registrado por:", value=str(datos_acc.get("registrado_por", "")), key=f"vc_reg_{run_id}")

            df_exist = conn.query("SELECT id, producto_consultado, veces_preguntado FROM consultas_clientes WHERE (atendido IS NULL OR atendido = FALSE)", ttl=0)
            similar_row = None
            if not df_exist.empty and prod_c.strip():
                norm_list = [{"norm": normalizar_texto(r["producto_consultado"]), "row": r} for _, r in df_exist.iterrows()]
                similar_row = buscar_producto_similar(prod_c.strip(), norm_list)

            col_cb1, col_cb2, col_cb3 = st.columns(3)
            with col_cb1:
                if st.button("💾 Guardar en 'Lo que Preguntan'", type="primary", key=f"vc_ok_{run_id}"):
                    if prod_c.strip():
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        with conn.session as s:
                            s.execute(
                                text(
                                    """
                                    INSERT INTO consultas_clientes (producto_consultado, categoria, cantidad_preguntada, precio_referencia, observacion, registrado_por, veces_preguntado, atendido, fecha_hora)
                                    VALUES (:prod, :cat, :cant, :pref, :obs, :reg, 1, FALSE, :f_h)
                                    """
                                ),
                                dict(prod=prod_c.strip(), cat=cat_c, cant=cant_c.strip(), pref=pref_c.strip(), obs=obs_c.strip(), reg=reg_c.strip(), f_h=fecha_ahora),
                            )
                            s.commit()
                        st.session_state.pop("voz_resultado", None)
                        st.session_state["voz_success_msg"] = f"✅ Guardado en **Lo que Preguntan y No Hay**: **{prod_c.strip()}**."
                        st.rerun()
            with col_cb2:
                if similar_row is not None:
                    if st.button(f"➕ Sumar +1 a '{similar_row['producto_consultado']}'", key=f"vc_plus_{run_id}"):
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        with conn.session as s:
                            s.execute(
                                text("UPDATE consultas_clientes SET veces_preguntado = COALESCE(veces_preguntado, 1) + 1, fecha_hora = :f_h WHERE id = :cid"),
                                dict(f_h=fecha_ahora, cid=int(similar_row["id"])),
                            )
                            s.commit()
                        st.session_state.pop("voz_resultado", None)
                        st.session_state["voz_success_msg"] = f"🔥 Se sumó **+1 consulta** a **{similar_row['producto_consultado']}**."
                        st.rerun()
            with col_cb3:
                if st.button("❌ Cancelar", key=f"vc_cancel_{run_id}"):
                    st.session_state.pop("voz_resultado", None)
                    st.rerun()

        elif tipo_acc == "faltante":
            nom_f = st.text_input("Producto faltante:", value=str(datos_acc.get("nombre_producto", "")), key=f"vf_nom_{run_id}")
            cat_raw = str(datos_acc.get("categoria", "Otros"))
            cat_idx = CATEGORIAS_DISPONIBLES.index(cat_raw) if cat_raw in CATEGORIAS_DISPONIBLES else len(CATEGORIAS_DISPONIBLES) - 1
            col_f1, col_f2 = st.columns(2)
            with col_f1:
                cat_f = st.selectbox("Categoría:", CATEGORIAS_DISPONIBLES, index=cat_idx, key=f"vf_cat_{run_id}")
                cant_f = st.text_input("Cantidad sugerida:", value=str(datos_acc.get("cantidad_sugerida", "")), key=f"vf_cant_{run_id}")
            with col_f2:
                mot_f = st.text_input("Motivo:", value=str(datos_acc.get("motivo", "")), key=f"vf_mot_{run_id}")
                ap_f = st.text_input("Apuntado por:", value=str(datos_acc.get("apuntado_por", "") or "Voz"), key=f"vf_ap_{run_id}")
            prio_raw = int(datos_acc.get("prioridad") or 3)
            prio_f = st.slider("Prioridad (1-5):", 1, 5, min(max(prio_raw, 1), 5), key=f"vf_prio_{run_id}")

            col_fb1, col_fb2 = st.columns(2)
            with col_fb1:
                if st.button("📌 Guardar en Productos Faltantes", type="primary", key=f"vf_ok_{run_id}"):
                    if nom_f.strip():
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        with conn.session as s:
                            s.execute(
                                text("INSERT INTO productos_faltantes (nombre_producto, cantidad_sugerida, motivo, apuntado_por, fecha_hora, categoria, prioridad) VALUES (:nom, :cant, :mot, :per, :f_h, :cat, :prio)"),
                                dict(nom=nom_f.strip(), cant=cant_f.strip(), mot=mot_f.strip(), per=ap_f.strip() or "Voz", f_h=fecha_ahora, cat=cat_f, prio=int(prio_f)),
                            )
                            s.commit()
                        st.session_state.pop("voz_resultado", None)
                        st.session_state["voz_success_msg"] = f"✅ Agregado a **Productos Faltantes**: **{nom_f.strip()}** (Prio {prio_f})."
                        st.rerun()
            with col_fb2:
                if st.button("❌ Cancelar", key=f"vf_cancel_{run_id}"):
                    st.session_state.pop("voz_resultado", None)
                    st.rerun()

        elif tipo_acc == "gasto":
            cat_g_raw = str(datos_acc.get("categoria", CATEGORIAS_GASTOS[0]))
            cat_g_idx = CATEGORIAS_GASTOS.index(cat_g_raw) if cat_g_raw in CATEGORIAS_GASTOS else 0
            met_g_raw = str(datos_acc.get("metodo_pago", "Efectivo"))
            met_g_idx = 1 if "yape" in met_g_raw.lower() or "plin" in met_g_raw.lower() else 0

            col_g1, col_g2 = st.columns(2)
            with col_g1:
                cat_g = st.selectbox("Categoría de gasto:", CATEGORIAS_GASTOS, index=cat_g_idx, key=f"vg_cat_{run_id}")
                monto_g = st.number_input("Monto (S/):", min_value=0.01, value=max(float(datos_acc.get("monto") or 1.0), 0.01), step=0.50, format="%.2f", key=f"vg_mon_{run_id}")
                met_g = st.selectbox("Método de pago:", ["Efectivo", "Yape / Plin"], index=met_g_idx, key=f"vg_met_{run_id}")
            with col_g2:
                reg_g = st.text_input("Registrado por:", value=str(datos_acc.get("registrado_por", "") or "Voz"), key=f"vg_reg_{run_id}")
                anot_g = st.text_area("Anotación:", value=str(datos_acc.get("anotacion", "")), key=f"vg_anot_{run_id}")

            st.info(f"💸 Se registrará un gasto de **{fmt_soles(monto_g)}** en **{cat_g}** ({met_g}).")

            col_gb1, col_gb2 = st.columns(2)
            with col_gb1:
                if st.button("💾 Guardar Gasto", type="primary", key=f"vg_ok_{run_id}"):
                    fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                    with conn.session as s:
                        s.execute(
                            text("INSERT INTO gastos (fecha_hora, categoria, monto, anotacion, registrado_por, metodo_pago) VALUES (:f_h, :cat, :monto, :anot, :reg, :m_p)"),
                            dict(f_h=fecha_ahora, cat=cat_g, monto=float(monto_g), anot=anot_g.strip(), reg=reg_g.strip() or "Voz", m_p=met_g),
                        )
                        s.commit()
                    st.session_state.pop("voz_resultado", None)
                    st.session_state["voz_success_msg"] = f"✅ Gasto registrado: **{fmt_soles(monto_g)}** en **{cat_g}** ({met_g})."
                    st.rerun()
            with col_gb2:
                if st.button("❌ Cancelar", key=f"vg_cancel_{run_id}"):
                    st.session_state.pop("voz_resultado", None)
                    st.rerun()

        elif tipo_acc == "compra":
            df_cat_c = conn.query(
                "SELECT id, codigo_interno, nombre, unidad_medida, stock, precio_compra, precio_venta FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' ORDER BY nombre",
                ttl=0,
            )
            if df_cat_c.empty:
                st.warning("No hay productos registrados.")
            else:
                opc_c = [f"{r['nombre']} [{r['unidad_medida']}] (Stock: {fmt_cant(r['stock'])})" for _, r in df_cat_c.iterrows()]
                id_por_opc_c = {opc_c[i]: int(df_cat_c.iloc[i]["id"]) for i in range(len(opc_c))}
                opc_por_id_c = {v: k for k, v in id_por_opc_c.items()}
                prods_c_map = {int(r["id"]): r for _, r in df_cat_c.iterrows()}

                pid_c_raw = datos_acc.get("producto_id")
                try:
                    pid_c_raw = int(pid_c_raw) if pid_c_raw is not None else None
                except (ValueError, TypeError):
                    pid_c_raw = None
                idx_c = opc_c.index(opc_por_id_c[pid_c_raw]) if pid_c_raw in opc_por_id_c else 0

                sel_c = st.selectbox("Producto comprado:", opc_c, index=idx_c, key=f"vco_prod_{run_id}")
                pid_c = id_por_opc_c[sel_c]
                prow_c = prods_c_map[pid_c]

                col_co1, col_co2, col_co3 = st.columns(3)
                with col_co1:
                    cant_co = st.number_input(f"Cantidad ({prow_c['unidad_medida']}):", min_value=0.00001, value=max(float(datos_acc.get("cantidad") or 1.0), 0.00001), step=1.0, format="%.5f", key=f"vco_cant_{run_id}")
                with col_co2:
                    pc_sug = float(datos_acc.get("precio_compra_nuevo")) if datos_acc.get("precio_compra_nuevo") is not None else float(prow_c["precio_compra"])
                    pc_co = st.number_input("Nuevo Precio Compra (S/):", min_value=0.0, value=max(pc_sug, 0.0), step=0.10, format="%.2f", key=f"vco_pc_{run_id}")
                with col_co3:
                    pv_sug = float(datos_acc.get("precio_venta_nuevo")) if datos_acc.get("precio_venta_nuevo") is not None else float(prow_c["precio_venta"])
                    pv_co = st.number_input("Nuevo Precio Venta (S/):", min_value=0.0, value=max(pv_sug, 0.0), step=0.10, format="%.2f", key=f"vco_pv_{run_id}_{pid_c}")

                s_act_prev = float(prow_c["stock"])
                c_act_prev = float(prow_c["precio_compra"])
                v_act_prev = float(prow_c["precio_venta"])
                st.warning(
                    f"⚠️ **Cambios que se aplicarán en `{prow_c['nombre']}`:**\n"
                    f"- 📦 **Stock:** {fmt_cant(s_act_prev)} → **{fmt_cant(s_act_prev + cant_co)}** (+{fmt_cant(cant_co)} {prow_c['unidad_medida']})\n"
                    f"- 🏷️ **Precio Compra:** {fmt_soles(c_act_prev)} → **{fmt_soles(pc_co)}**\n"
                    f"- 💰 **Precio Venta:** {fmt_soles(v_act_prev)} → **{fmt_soles(pv_co)}**\n"
                    f"- 💵 **Costo total compra:** {fmt_soles(cant_co * pc_co)}"
                )

                col_cob1, col_cob2 = st.columns(2)
                with col_cob1:
                    if st.button("📥 Confirmar Compra y Sumar Stock", type="primary", key=f"vco_ok_{run_id}"):
                        fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
                        with conn.session as s:
                            s.execute(
                                text("INSERT INTO compras (producto_id, cantidad, precio_compra_anterior, precio_compra_nuevo, precio_venta_anterior, precio_venta_nuevo, costo_total, fecha_hora) VALUES (:p_id, :cant, :p_c_ant, :p_c_nue, :p_v_ant, :p_v_nue, :c_tot, :f_h)"),
                                dict(p_id=pid_c, cant=float(cant_co), p_c_ant=c_act_prev, p_c_nue=float(pc_co), p_v_ant=v_act_prev, p_v_nue=float(pv_co), c_tot=float(cant_co * pc_co), f_h=fecha_ahora),
                            )
                            s.execute(
                                text("UPDATE productos SET stock = :n_stock, precio_compra = :n_p_compra, precio_venta = :n_p_venta WHERE id = :p_id"),
                                dict(n_stock=float(s_act_prev + cant_co), n_p_compra=float(pc_co), n_p_venta=float(pv_co), p_id=pid_c),
                            )
                            if float(pv_co) != v_act_prev:
                                s.execute(
                                    text("INSERT INTO historial_precios (producto_id, precio_anterior, precio_nuevo, fecha_cambio) VALUES (:p_id, :v_ant, :v_nue, :f_h)"),
                                    dict(p_id=pid_c, v_ant=v_act_prev, v_nue=float(pv_co), f_h=fecha_ahora),
                                )
                            s.commit()
                        st.session_state.pop("voz_resultado", None)
                        st.session_state["voz_success_msg"] = f"🎉 Compra registrada: +{fmt_cant(cant_co)} de **{prow_c['nombre']}**."
                        st.rerun()
                with col_cob2:
                    if st.button("❌ Cancelar", key=f"vco_cancel_{run_id}"):
                        st.session_state.pop("voz_resultado", None)
                        st.rerun()

        else:
            st.warning(respuesta_md or resumen_corto or "No pude entender con claridad la instrucción. Intenta decirla un poco más específica.")
            if st.button("🧹 Limpiar", key=f"vne_clear_{run_id}"):
                st.session_state.pop("voz_resultado", None)
                st.rerun()
