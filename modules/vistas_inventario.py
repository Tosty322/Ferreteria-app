import pandas as pd
from sqlalchemy import text
import streamlit as st

from modules.db_helpers import (
    asegurar_tabla_producto_proveedores,
    obtener_mapa_proveedores_producto,
    resumen_proveedores_texto,
)
from modules.estilos import renderizar_kpis_nogal
from modules.utils import (
    CATEGORIAS_DISPONIBLES,
    flash_success,
    fmt_cant,
    fmt_soles,
    mostrar_tabla,
    normalizar_texto,
    obtener_hora_peru,
)


def vista_inventario(conn):
    st.header("Inventario Actual y Stock Total")
    mapa_provs_inv = obtener_mapa_proveedores_producto(conn)

    df_prov_inv = conn.query("SELECT id, nombre FROM proveedores ORDER BY nombre ASC", ttl=0)
    proveedores_filtro_dict = dict(zip(df_prov_inv["nombre"], df_prov_inv["id"])) if not df_prov_inv.empty else {}

    ocultar_inactivos_inv = st.checkbox("🙈 Ocultar productos marcados como [INACTIVO]", value=True, key="ocultar_inactivos_inv")

    query_inv_total = "SELECT p.stock, p.precio_compra, p.precio_venta FROM productos p"
    if ocultar_inactivos_inv:
        query_inv_total += " WHERE UPPER(p.nombre) NOT LIKE '%[INACTIVO]%'"
    df_todos = conn.query(query_inv_total, ttl=0)

    if not df_todos.empty:
        total_items = len(df_todos)
        stock_total_unidades = df_todos["stock"].sum()
        valor_inventario_compra = (df_todos["stock"] * df_todos["precio_compra"]).sum()
        agotados_cnt = int((df_todos["stock"].fillna(0) <= 0).sum())
        renderizar_kpis_nogal(
            [
                {"label": "Variedad Activa", "value": f"{total_items} ítems", "sub": "productos en catálogo", "tone": "neutral"},
                {"label": "Stock Total", "value": fmt_cant(round(float(stock_total_unidades), 2)), "sub": "unidades en almacén", "tone": "copper"},
                {"label": "Valor Inventario (Costo)", "value": fmt_soles(valor_inventario_compra), "sub": "capital invertido en stock", "tone": "sage"},
                {
                    "label": "Agotados (Stock 0)",
                    "value": f"{agotados_cnt} ítems",
                    "sub": "requieren reposición" if agotados_cnt > 0 else "sin quiebres de stock",
                    "tone": "crimson" if agotados_cnt > 0 else "sage",
                },
            ]
        )

    st.divider()

    estado_inv = st.radio(
        "Estado de stock:",
        ["Todos", "Agotados (0)", "Stock bajo", "Stock saludable"],
        horizontal=True,
        key="inv_estado_rapido",
    )

    col_f1, col_f2 = st.columns(2)
    with col_f1:
        cat_filtro_inv = st.selectbox("Filtrar por categoría:", ["Todas las Categorías"] + CATEGORIAS_DISPONIBLES, key="filtro_inv")
    with col_f2:
        lista_prov_nombres = ["Todos los Proveedores"] + list(proveedores_filtro_dict.keys())
        prov_filtro_inv = st.selectbox("Filtrar por proveedor:", lista_prov_nombres, key="filtro_prov_inv")

    busqueda_inv = st.text_input(
        "Buscar producto por nombre, código o proveedor (sin tildes):",
        placeholder="Ej: tubo 4, cemento, a&a...",
        key="inv_busq_libre",
    )

    with st.expander("Filtro avanzado por % de Stock Ideal", expanded=False):
        usar_filtro_pct = st.checkbox("Activar límite máximo por % de Stock Ideal", value=False, key="inv_usar_pct")
        porcentaje_filtro = st.slider(
            "Mostrar productos cuyo stock actual sea igual o menor a este % de su Stock Ideal:",
            min_value=0,
            max_value=200,
            value=100,
            step=5,
            disabled=not usar_filtro_pct,
            help="100% significa productos en o por debajo de su stock ideal.",
        )

    query = """
        SELECT p.id, p.codigo_interno, p.nombre, p.categoria, p.unidad_medida,
               p.stock, p.stock_ideal, p.precio_venta, p.precio_compra, pr.nombre AS proveedor
        FROM productos p
        LEFT JOIN proveedores pr ON p.proveedor_id = pr.id
        WHERE 1=1
    """
    params = {}
    if ocultar_inactivos_inv:
        query += " AND UPPER(p.nombre) NOT LIKE '%[INACTIVO]%'"
    if cat_filtro_inv != "Todas las Categorías":
        query += " AND p.categoria = :cat"
        params["cat"] = cat_filtro_inv
    if prov_filtro_inv != "Todos los Proveedores":
        prov_id_sel = proveedores_filtro_dict.get(prov_filtro_inv)
        if prov_id_sel:
            query += """ AND (p.proveedor_id = :prov_id OR EXISTS (
                SELECT 1 FROM producto_proveedores pp WHERE pp.producto_id = p.id AND pp.proveedor_id = :prov_id
            ))"""
            params["prov_id"] = int(prov_id_sel)
    query += " ORDER BY p.nombre ASC"

    df_productos = conn.query(query, params=params, ttl=0)

    if not df_productos.empty:
        df_productos["stock_ideal"] = df_productos["stock_ideal"].fillna(0)
        df_productos["% del Stock Ideal"] = df_productos.apply(
            lambda row: (row["stock"] / row["stock_ideal"] * 100) if row["stock_ideal"] > 0 else 999.0,
            axis=1,
        )
        df_productos["proveedor"] = df_productos.apply(
            lambda row: resumen_proveedores_texto(mapa_provs_inv.get(int(row["id"]), [])) if mapa_provs_inv.get(int(row["id"])) else (row["proveedor"] or "Sin proveedor"),
            axis=1,
        )

        def _estado_stock(row) -> str:
            stk = float(row["stock"] or 0)
            ideal = float(row["stock_ideal"] or 0)
            if stk <= 0:
                return "Agotado"
            if ideal > 0 and stk <= ideal:
                return "Bajo"
            return "OK"

        df_productos["Estado"] = df_productos.apply(_estado_stock, axis=1)

        if estado_inv == "Agotados (0)":
            df_productos = df_productos[df_productos["Estado"] == "Agotado"]
        elif estado_inv == "Stock bajo":
            df_productos = df_productos[df_productos["Estado"] == "Bajo"]
        elif estado_inv == "Stock saludable":
            df_productos = df_productos[df_productos["Estado"] == "OK"]

        if busqueda_inv and busqueda_inv.strip():
            tokens_inv = [t for t in normalizar_texto(busqueda_inv).split() if t]
            if tokens_inv:
                def _match_inv(row) -> bool:
                    txt = normalizar_texto(f"{row['nombre']} {row['codigo_interno']} {row['categoria']} {row['proveedor']}")
                    return all(tok in txt for tok in tokens_inv)
                df_productos = df_productos[df_productos.apply(_match_inv, axis=1)]

        if usar_filtro_pct:
            df_productos = df_productos[
                (df_productos["stock_ideal"] == 0) | (df_productos["% del Stock Ideal"] <= porcentaje_filtro)
            ]

    if df_productos.empty:
        st.info("No se encontraron productos con ese criterio o filtro de stock ideal.")
    else:
        mostrar_tabla(df_productos)


def vista_proveedores(conn):
    st.header("Gestión y Registro de Proveedores")
    asegurar_tabla_producto_proveedores(conn)

    tab_reg, tab_edit = st.tabs(["Registrar Nuevo Proveedor", "Editar o Eliminar Proveedor Existente"])

    with tab_reg:
        with st.form("form_proveedor"):
            st.subheader("Registrar Nuevo Proveedor")
            col_p1, col_p2 = st.columns(2)
            with col_p1:
                nombre_prov = st.text_input("Nombre / Empresa del Proveedor")
                contacto_prov = st.text_input("Persona de Contacto (Opcional)")
            with col_p2:
                telefono_prov = st.text_input("Teléfono / Celular")
                direccion_prov = st.text_input("Dirección (Opcional)")

            submit_prov = st.form_submit_button("Guardar Proveedor", type="primary")
            if submit_prov:
                nom_l = nombre_prov.strip()
                cont_l = contacto_prov.strip()
                tel_l = telefono_prov.strip()
                dir_l = direccion_prov.strip()
                if not nom_l:
                    st.warning("⚠️ El nombre del proveedor es obligatorio.")
                else:
                    try:
                        df_dup = conn.query(
                            "SELECT id FROM proveedores WHERE LOWER(TRIM(nombre)) = LOWER(:nom)",
                            params=dict(nom=nom_l),
                            ttl=0,
                        )
                        if not df_dup.empty:
                            st.warning(f"⚠️ Ya existe un proveedor registrado con el nombre '{nom_l}'. Puedes editarlo en la pestaña 'Editar o Eliminar'.")
                        else:
                            with conn.session as s:
                                s.execute(
                                    text(
                                        """
                                        INSERT INTO proveedores (nombre, contacto, telefono, direccion)
                                        VALUES (:nombre, :contacto, :telefono, :direccion)
                                        """
                                    ),
                                    dict(nombre=nom_l, contacto=cont_l, telefono=tel_l, direccion=dir_l),
                                )
                                s.commit()
                            flash_success(f"✅ ¡Proveedor '{nom_l}' registrado con éxito!")
                            st.rerun()
                    except Exception as e:
                        st.error(f"❌ Error al registrar el proveedor: {e}")

    with tab_edit:
        df_prov_edit = conn.query("SELECT id, nombre, contacto, telefono, direccion FROM proveedores ORDER BY nombre ASC", ttl=0)
        if df_prov_edit.empty:
            st.info("No hay proveedores registrados para editar.")
        else:
            df_prov_edit["opcion"] = df_prov_edit["nombre"].astype(str).str.strip() + " (ID #" + df_prov_edit["id"].astype(str) + ")"
            sel_prov_edit = st.selectbox("Selecciona el proveedor a editar o eliminar:", df_prov_edit["opcion"], key="sel_edit_prov")
            idx_p = df_prov_edit[df_prov_edit["opcion"] == sel_prov_edit].index[0]
            p_id_ed = int(df_prov_edit.loc[idx_p, "id"])
            p_nom_act = str(df_prov_edit.loc[idx_p, "nombre"] or "").strip()
            p_con_act = str(df_prov_edit.loc[idx_p, "contacto"] or "").strip() if pd.notna(df_prov_edit.loc[idx_p, "contacto"]) else ""
            p_tel_act = str(df_prov_edit.loc[idx_p, "telefono"] or "").strip() if pd.notna(df_prov_edit.loc[idx_p, "telefono"]) else ""
            p_dir_act = str(df_prov_edit.loc[idx_p, "direccion"] or "").strip() if pd.notna(df_prov_edit.loc[idx_p, "direccion"]) else ""

            with st.form(f"form_editar_proveedor_{p_id_ed}"):
                st.subheader(f"Editando Proveedor: {p_nom_act}")
                col_ep1, col_ep2 = st.columns(2)
                with col_ep1:
                    ed_nom = st.text_input("Nombre / Empresa del Proveedor", value=p_nom_act)
                    ed_con = st.text_input("Persona de Contacto", value=p_con_act)
                with col_ep2:
                    ed_tel = st.text_input("Teléfono / Celular", value=p_tel_act)
                    ed_dir = st.text_input("Dirección", value=p_dir_act)

                if st.form_submit_button("💾 Guardar Cambios del Proveedor", type="primary"):
                    ed_nom_l = ed_nom.strip()
                    ed_con_l = ed_con.strip()
                    ed_tel_l = ed_tel.strip()
                    ed_dir_l = ed_dir.strip()
                    if not ed_nom_l:
                        st.warning("⚠️ El nombre del proveedor no puede estar vacío.")
                    else:
                        try:
                            with conn.session as s:
                                s.execute(
                                    text(
                                        """
                                        UPDATE proveedores
                                        SET nombre = :nom, contacto = :con, telefono = :tel, direccion = :dir
                                        WHERE id = :pid
                                        """
                                    ),
                                    dict(nom=ed_nom_l, con=ed_con_l, tel=ed_tel_l, dir=ed_dir_l, pid=p_id_ed),
                                )
                                try:
                                    s.execute(
                                        text(
                                            """
                                            UPDATE lista_compras_final
                                            SET proveedor_nombre = :nom, proveedor_telefono = :tel, proveedor_contacto = :con
                                            WHERE proveedor_id = :pid
                                            """
                                        ),
                                        dict(nom=ed_nom_l, tel=ed_tel_l, con=ed_con_l, pid=p_id_ed),
                                    )
                                except Exception:
                                    pass
                                s.commit()
                            flash_success(f"✅ Proveedor '{ed_nom_l}' actualizado correctamente.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Error al actualizar el proveedor: {e}")

            st.markdown("---")
            df_asoc = conn.query(
                """
                SELECT COUNT(DISTINCT id) AS cnt
                FROM productos
                WHERE proveedor_id = :pid
                   OR id IN (SELECT producto_id FROM producto_proveedores WHERE proveedor_id = :pid)
                """,
                params=dict(pid=p_id_ed),
                ttl=0,
            )
            n_asoc = int(df_asoc.iloc[0]["cnt"]) if not df_asoc.empty else 0
            st.caption(f"Este proveedor está asociado actualmente a **{n_asoc} producto(s)**. Al eliminarlo se desvinculará de esos productos sin borrar ningún producto ni venta.")
            conf_del_prov = st.checkbox(
                f"Confirmo que deseo eliminar permanentemente al proveedor '{p_nom_act}'",
                key=f"chk_del_prov_{p_id_ed}",
            )
            if st.button("🗑️ Eliminar Proveedor", key=f"btn_del_prov_{p_id_ed}"):
                if not conf_del_prov:
                    st.warning("⚠️ Marca la casilla de confirmación antes de eliminar.")
                else:
                    try:
                        with conn.session as s:
                            df_prods_afectados = conn.query(
                                "SELECT id FROM productos WHERE proveedor_id = :pid",
                                params=dict(pid=p_id_ed),
                                ttl=0,
                            )
                            s.execute(text("DELETE FROM producto_proveedores WHERE proveedor_id = :pid"), dict(pid=p_id_ed))
                            s.execute(text("UPDATE productos SET proveedor_id = NULL WHERE proveedor_id = :pid"), dict(pid=p_id_ed))
                            if not df_prods_afectados.empty:
                                for _, rpa in df_prods_afectados.iterrows():
                                    prod_af_id = int(rpa["id"])
                                    alt = s.execute(
                                        text(
                                            """
                                            SELECT proveedor_id FROM producto_proveedores
                                            WHERE producto_id = :p_id
                                            ORDER BY es_principal DESC,
                                                     CASE WHEN COALESCE(precio_compra, 0) > 0 THEN 0 ELSE 1 END ASC,
                                                     precio_compra ASC
                                            LIMIT 1
                                            """
                                        ),
                                        dict(p_id=prod_af_id),
                                    ).fetchone()
                                    if alt:
                                        alt_prov_id = int(alt[0])
                                        s.execute(
                                            text("UPDATE productos SET proveedor_id = :np WHERE id = :p_id"),
                                            dict(np=alt_prov_id, p_id=prod_af_id),
                                        )
                                        s.execute(
                                            text("UPDATE producto_proveedores SET es_principal = 1 WHERE producto_id = :p_id AND proveedor_id = :np"),
                                            dict(p_id=prod_af_id, np=alt_prov_id),
                                        )
                            try:
                                s.execute(
                                    text(
                                        """
                                        UPDATE lista_compras_final
                                        SET proveedor_id = NULL, proveedor_nombre = NULL, proveedor_telefono = '', proveedor_contacto = ''
                                        WHERE proveedor_id = :pid
                                        """
                                    ),
                                    dict(pid=p_id_ed),
                                )
                            except Exception:
                                pass
                            s.execute(text("DELETE FROM proveedores WHERE id = :pid"), dict(pid=p_id_ed))
                            s.commit()
                        flash_success(f"🗑️ Proveedor '{p_nom_act}' eliminado correctamente.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Error al eliminar el proveedor: {e}")

    st.divider()
    st.subheader("Lista de Proveedores Registrados")
    df_proveedores = conn.query(
        """
        SELECT pr.id, TRIM(pr.nombre) AS nombre, pr.contacto, pr.telefono, pr.direccion,
               COUNT(DISTINCT pp.producto_id) AS productos_asociados
        FROM proveedores pr
        LEFT JOIN producto_proveedores pp ON pr.id = pp.proveedor_id
        GROUP BY pr.id, pr.nombre, pr.contacto, pr.telefono, pr.direccion
        ORDER BY TRIM(pr.nombre) ASC
        """,
        ttl=0,
    )
    if df_proveedores.empty:
        st.info("No hay proveedores registrados todavía.")
    else:
        mostrar_tabla(df_proveedores)


def vista_registrar_producto(conn):
    st.header("Registrar Nuevo Producto")
    asegurar_tabla_producto_proveedores(conn)

    df_prov = conn.query("SELECT id, nombre FROM proveedores ORDER BY nombre ASC", ttl=0)
    proveedores_dict = dict(zip(df_prov["nombre"], df_prov["id"])) if not df_prov.empty else {}

    with st.form("form_producto"):
        col1, col2 = st.columns(2)
        with col1:
            codigo = st.text_input("Código Interno (Ej: TUB-001)")
            nombre = st.text_input('Nombre del Producto (Ej: Tubo PVC Desagüe 4")')
            categoria = st.selectbox("Categoría", CATEGORIAS_DISPONIBLES)
            if proveedores_dict:
                lista_nombres_prov = ["-- Sin proveedor --"] + list(proveedores_dict.keys())
                prov_seleccionado = st.selectbox("Proveedor Principal", lista_nombres_prov)
            else:
                st.warning("⚠️ No hay proveedores registrados.")
                prov_seleccionado = None
        with col2:
            unidad = st.selectbox("Unidad de Medida", ["Unidad", "Docena", "Metro", "Kilo", "Litro", "Caja"])
            stock = st.number_input("Stock Inicial", min_value=0.0, value=0.0, step=1.0, format="%.2f")
            stock_ideal = st.number_input("Stock Ideal (Cantidad óptima deseada en almacén)", min_value=0.0, value=10.0, step=1.0, format="%.2f")
            precio_venta = st.number_input("Precio de Venta (S/)", min_value=0.0, value=0.0, step=0.10, format="%.2f")
            precio_compra = st.number_input("Precio de Compra / Costo (S/)", min_value=0.0, value=0.0, step=0.10, format="%.2f")

        submit = st.form_submit_button("Guardar Producto", type="primary")
        if submit:
            cod_l = codigo.strip()
            nom_l = nombre.strip()
            if not cod_l or not nom_l:
                st.warning("⚠️ Completa al menos el código y el nombre del producto.")
            elif precio_venta <= 0:
                st.warning("⚠️ El Precio de Venta debe ser mayor a S/ 0.00.")
            else:
                try:
                    prov_id = proveedores_dict.get(prov_seleccionado) if prov_seleccionado and prov_seleccionado != "-- Sin proveedor --" else None
                    with conn.session as s:
                        res_ins_p = s.execute(
                            text(
                                """
                                INSERT INTO productos (codigo_interno, nombre, categoria, unidad_medida, stock, stock_ideal, precio_venta, precio_compra, proveedor_id)
                                VALUES (:codigo, :nombre, :categoria, :unidad, :stock, :stock_ideal, :precio_venta, :precio_compra, :prov_id)
                                RETURNING id
                                """
                            ),
                            dict(
                                codigo=cod_l,
                                nombre=nom_l,
                                categoria=categoria,
                                unidad=unidad,
                                stock=float(stock),
                                stock_ideal=float(stock_ideal),
                                precio_venta=float(precio_venta),
                                precio_compra=float(precio_compra),
                                prov_id=prov_id,
                            ),
                        )
                        nuevo_prod_id = int(res_ins_p.fetchone()[0])
                        if prov_id is not None:
                            s.execute(
                                text(
                                    """
                                    INSERT INTO producto_proveedores (producto_id, proveedor_id, precio_compra, es_principal)
                                    VALUES (:p_id, :prov_id, :p_c, 1)
                                    """
                                ),
                                dict(p_id=nuevo_prod_id, prov_id=int(prov_id), p_c=float(precio_compra)),
                            )
                        s.commit()
                    flash_success(f"✅ ¡Producto '{nom_l}' registrado con éxito! (Puedes asociar más proveedores en 'Modificar Datos del Producto').")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al registrar: {e}")


def vista_modificar_producto(conn):
    st.header("Modificar Datos, Categoría, Proveedores o Stock Ideal")
    asegurar_tabla_producto_proveedores(conn)

    if "prod_prov_msg" in st.session_state:
        st.success(st.session_state.pop("prod_prov_msg"))

    df_prov = conn.query("SELECT id, nombre FROM proveedores ORDER BY nombre ASC", ttl=0)
    proveedores_dict = dict(zip(df_prov["nombre"], df_prov["id"])) if not df_prov.empty else {}

    cat_filtro_mod = st.selectbox("📂 Filtrar productos por categoría:", ["Todas las Categorías"] + CATEGORIAS_DISPONIBLES)
    busqueda_edit = st.text_input("🔍 Escribe para buscar el producto (por nombre o código):")

    query_edit = "SELECT id, codigo_interno, nombre, categoria, unidad_medida, stock_ideal, precio_compra, proveedor_id FROM productos WHERE 1=1"
    params_edit = {}
    if cat_filtro_mod != "Todas las Categorías":
        query_edit += " AND categoria = :cat"
        params_edit["cat"] = cat_filtro_mod
    if busqueda_edit:
        query_edit += " AND (LOWER(nombre) LIKE LOWER(:busq) OR LOWER(codigo_interno) LIKE LOWER(:busq))"
        params_edit["busq"] = f"%{busqueda_edit}%"

    df_prod_edit = conn.query(query_edit, params=params_edit, ttl=0)
    if df_prod_edit.empty:
        st.info("No se encontró ningún producto con los filtros seleccionados.")
        return

    df_prod_edit["opcion_modificar"] = (
        df_prod_edit["nombre"] + " [" + df_prod_edit["categoria"] + "] (Código: " + df_prod_edit["codigo_interno"] + ")"
    )
    prod_seleccionado_edit = st.selectbox("Selecciona el producto a editar:", df_prod_edit["opcion_modificar"])
    if not prod_seleccionado_edit:
        return

    idx_e = df_prod_edit[df_prod_edit["opcion_modificar"] == prod_seleccionado_edit].index[0]
    id_prod = int(df_prod_edit.loc[idx_e, "id"])
    cod_actual = df_prod_edit.loc[idx_e, "codigo_interno"]
    nom_actual = df_prod_edit.loc[idx_e, "nombre"]
    cat_actual = df_prod_edit.loc[idx_e, "categoria"]
    uni_actual = df_prod_edit.loc[idx_e, "unidad_medida"]
    s_ideal_actual = float(df_prod_edit.loc[idx_e, "stock_ideal"]) if pd.notna(df_prod_edit.loc[idx_e, "stock_ideal"]) else 0.0
    costo_prod_actual = float(df_prod_edit.loc[idx_e, "precio_compra"]) if pd.notna(df_prod_edit.loc[idx_e, "precio_compra"]) else 0.0
    prov_actual_id = df_prod_edit.loc[idx_e, "proveedor_id"]

    try:
        cat_index = CATEGORIAS_DISPONIBLES.index(cat_actual)
    except ValueError:
        cat_index = 0

    unidades_disponibles = ["Unidad", "Docena", "Metro", "Kilo", "Litro", "Caja"]
    try:
        uni_index = unidades_disponibles.index(uni_actual)
    except ValueError:
        uni_index = 0

    prov_names = ["-- Sin proveedor --"] + list(proveedores_dict.keys())
    prov_current_name = "-- Sin proveedor --"
    for p_name, p_id in proveedores_dict.items():
        if p_id == prov_actual_id:
            prov_current_name = p_name
            break
    prov_index = prov_names.index(prov_current_name) if prov_current_name in prov_names else 0

    with st.form("form_editar_datos"):
        st.write("📝 **Modifica los campos necesarios y guarda los cambios:**")
        nuevo_codigo = st.text_input("Código Interno", value=cod_actual)
        nuevo_nombre = st.text_input("Nombre del Producto", value=nom_actual)
        nueva_categoria = st.selectbox("Categoría", CATEGORIAS_DISPONIBLES, index=cat_index)
        nueva_unidad = st.selectbox("Unidad de Medida", unidades_disponibles, index=uni_index)
        nuevo_stock_ideal = st.number_input("Stock Ideal", min_value=0.0, value=s_ideal_actual, step=1.0, format="%.2f")
        nuevo_proveedor = st.selectbox("Proveedor Principal", prov_names, index=prov_index)

        btn_actualizar_datos = st.form_submit_button("💾 Guardar Cambios", type="primary")
        if btn_actualizar_datos:
            if nuevo_codigo.strip() and nuevo_nombre.strip():
                try:
                    nuevo_prov_id = proveedores_dict.get(nuevo_proveedor) if nuevo_proveedor and nuevo_proveedor != "-- Sin proveedor --" else None
                    with conn.session as s:
                        s.execute(
                            text(
                                """
                                UPDATE productos
                                SET codigo_interno = :nc, nombre = :nn, categoria = :ncat, unidad_medida = :nu, stock_ideal = :ns_ideal, proveedor_id = :nprov
                                WHERE id = :p_id
                                """
                            ),
                            dict(
                                nc=nuevo_codigo.strip(),
                                nn=nuevo_nombre.strip(),
                                ncat=nueva_categoria,
                                nu=nueva_unidad,
                                ns_ideal=float(nuevo_stock_ideal),
                                nprov=nuevo_prov_id,
                                p_id=id_prod,
                            ),
                        )
                        if nuevo_prov_id is not None:
                            s.execute(
                                text("UPDATE producto_proveedores SET es_principal = 0 WHERE producto_id = :p_id"),
                                dict(p_id=id_prod),
                            )
                            existe_pp = s.execute(
                                text("SELECT id FROM producto_proveedores WHERE producto_id = :p_id AND proveedor_id = :prov_id"),
                                dict(p_id=id_prod, prov_id=int(nuevo_prov_id)),
                            ).fetchone()
                            if existe_pp:
                                s.execute(
                                    text("UPDATE producto_proveedores SET es_principal = 1 WHERE id = :pp_id"),
                                    dict(pp_id=int(existe_pp[0])),
                                )
                            else:
                                s.execute(
                                    text(
                                        """
                                        INSERT INTO producto_proveedores (producto_id, proveedor_id, precio_compra, es_principal)
                                        VALUES (:p_id, :prov_id, :p_c, 1)
                                        """
                                    ),
                                    dict(p_id=id_prod, prov_id=int(nuevo_prov_id), p_c=costo_prod_actual),
                                )
                        s.commit()
                    flash_success("✅ ¡Los datos del producto se actualizaron correctamente!")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al actualizar: {e}")
            else:
                st.warning("⚠️ El código y el nombre no pueden estar vacíos.")

    st.divider()
    st.subheader("Proveedores y Comparativa de Costos de este Producto")
    st.caption("Asocia 2 o más proveedores a este mismo producto sin duplicar el stock. Las listas de compra sugerirán automáticamente el más económico y te permitirán alternar entre ellos.")

    mapa_pp_edit = obtener_mapa_proveedores_producto(conn)
    lista_pp_prod = mapa_pp_edit.get(id_prod, [])
    if lista_pp_prod:
        costos_pos = [pp["precio_compra"] for pp in lista_pp_prod if pp["precio_compra"] > 0]
        min_costo_pp = min(costos_pos) if costos_pos else None
        df_pp_tabla = pd.DataFrame(
            [
                {
                    "Proveedor": pp["proveedor_nombre"],
                    "Costo Compra": fmt_soles(pp["precio_compra"]),
                    "Comparativa": "🏆 Más económico" if (min_costo_pp is not None and abs(pp["precio_compra"] - min_costo_pp) < 1e-6) else ("—" if pp["precio_compra"] <= 0 else f"+{fmt_soles(pp['precio_compra'] - min_costo_pp)}"),
                    "Principal": "⭐ Sí" if pp["es_principal"] == 1 else "No",
                    "Teléfono": pp["proveedor_telefono"] or "-",
                }
                for pp in lista_pp_prod
            ]
        )
        mostrar_tabla(df_pp_tabla)
    else:
        st.info("Este producto aún no tiene proveedores asociados.")

    if proveedores_dict:
        prov_solo_nombres = list(proveedores_dict.keys())
        with st.form(f"form_add_prod_prov_{id_prod}"):
            st.markdown("**➕ Asociar otro proveedor (o actualizar su costo)**")
            col_pp1, col_pp2 = st.columns(2)
            with col_pp1:
                pp_prov_sel = st.selectbox("Proveedor:", prov_solo_nombres, key=f"pp_sel_{id_prod}")
                pp_es_prin = st.checkbox("Marcar como proveedor principal", value=False, key=f"pp_prin_{id_prod}")
            with col_pp2:
                pp_costo = st.number_input(
                    "Costo de compra con este proveedor (S/):",
                    min_value=0.0,
                    value=float(costo_prod_actual),
                    step=0.10,
                    format="%.2f",
                    key=f"pp_costo_{id_prod}",
                )
            if st.form_submit_button("💾 Guardar Proveedor para este Producto", type="primary"):
                try:
                    pp_prov_id = int(proveedores_dict[pp_prov_sel])
                    with conn.session as s:
                        if pp_es_prin:
                            s.execute(
                                text("UPDATE producto_proveedores SET es_principal = 0 WHERE producto_id = :p_id"),
                                dict(p_id=id_prod),
                            )
                            s.execute(
                                text("UPDATE productos SET proveedor_id = :prov_id WHERE id = :p_id"),
                                dict(prov_id=pp_prov_id, p_id=id_prod),
                            )
                        row_ex_pp = s.execute(
                            text("SELECT id, es_principal FROM producto_proveedores WHERE producto_id = :p_id AND proveedor_id = :prov_id"),
                            dict(p_id=id_prod, prov_id=pp_prov_id),
                        ).fetchone()
                        if row_ex_pp:
                            prin_val = 1 if pp_es_prin else int(row_ex_pp[1] or 0)
                            s.execute(
                                text("UPDATE producto_proveedores SET precio_compra = :pc, es_principal = :prin WHERE id = :pp_id"),
                                dict(pc=float(pp_costo), prin=prin_val, pp_id=int(row_ex_pp[0])),
                            )
                        else:
                            prin_val = 1 if (pp_es_prin or not lista_pp_prod) else 0
                            s.execute(
                                text(
                                    """
                                    INSERT INTO producto_proveedores (producto_id, proveedor_id, precio_compra, es_principal)
                                    VALUES (:p_id, :prov_id, :pc, :prin)
                                    """
                                ),
                                dict(p_id=id_prod, prov_id=pp_prov_id, pc=float(pp_costo), prin=prin_val),
                            )
                            if prin_val == 1:
                                s.execute(
                                    text("UPDATE productos SET proveedor_id = :prov_id WHERE id = :p_id"),
                                    dict(prov_id=pp_prov_id, p_id=id_prod),
                                )
                        s.commit()
                    flash_success(f"✅ Proveedor **{pp_prov_sel}** guardado con costo **{fmt_soles(pp_costo)}** para **{nom_actual}**.")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Error al asociar proveedor: {e}")

    if lista_pp_prod:
        col_rm1, col_rm2 = st.columns([2.5, 1.5])
        with col_rm1:
            opc_rm_pp = [f"{pp['proveedor_nombre']} ({fmt_soles(pp['precio_compra'])})" for pp in lista_pp_prod]
            sel_rm_pp = st.selectbox("Quitar proveedor de este producto:", opc_rm_pp, key=f"pp_rm_sel_{id_prod}")
        with col_rm2:
            st.write("")
            if st.button("🗑️ Quitar proveedor de este producto", key=f"pp_rm_btn_{id_prod}"):
                idx_rm = opc_rm_pp.index(sel_rm_pp)
                pp_del = lista_pp_prod[idx_rm]
                with conn.session as s:
                    s.execute(text("DELETE FROM producto_proveedores WHERE id = :pp_id"), dict(pp_id=int(pp_del["pp_id"])))
                    if prov_actual_id == pp_del["proveedor_id"]:
                        sig = s.execute(
                            text("SELECT proveedor_id FROM producto_proveedores WHERE producto_id = :p_id ORDER BY es_principal DESC, precio_compra ASC LIMIT 1"),
                            dict(p_id=id_prod),
                        ).fetchone()
                        nuevo_sig_id = int(sig[0]) if sig else None
                        s.execute(
                            text("UPDATE productos SET proveedor_id = :np WHERE id = :p_id"),
                            dict(np=nuevo_sig_id, p_id=id_prod),
                        )
                    s.commit()
                flash_success(f"🗑️ Se quitó **{pp_del['proveedor_nombre']}** de **{nom_actual}**.")
                st.rerun()


def vista_registrar_compra(conn):
    st.header("Registrar Compra Manual (Aumentar Stock y Actualizar Costos)")
    st.caption("💡 ¿Tienes foto o PDF de una boleta de compra? Súbela o tómale foto en **🎙️ Asistente IA (Voz y Boletas)** en el menú lateral.")

    busqueda_compra = st.text_input("🔍 Escribe para filtrar producto (ej: 'tubo', 'cemento'):")
    query_compra = "SELECT id, codigo_interno, nombre, stock, precio_compra, precio_venta, unidad_medida FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%'"
    params_compra = {}
    if busqueda_compra:
        query_compra += " AND (LOWER(nombre) LIKE LOWER(:busq) OR LOWER(codigo_interno) LIKE LOWER(:busq))"
        params_compra["busq"] = f"%{busqueda_compra}%"
    df_prod_compra = conn.query(query_compra, params=params_compra, ttl=0)
    if df_prod_compra.empty:
        st.warning("No se encontró ningún producto con ese criterio.")
        return

    df_prod_compra["opcion_compra"] = (
        df_prod_compra["nombre"] + " [Unidad: " + df_prod_compra["unidad_medida"] + "] (Stock: " + df_prod_compra["stock"].apply(fmt_cant) + " - Cod: " + df_prod_compra["codigo_interno"] + ")"
    )
    prod_seleccionado = st.selectbox("Selecciona el producto filtrado:", df_prod_compra["opcion_compra"])
    if not prod_seleccionado:
        return

    idx = df_prod_compra[df_prod_compra["opcion_compra"] == prod_seleccionado].index[0]
    p_id = df_prod_compra.loc[idx, "id"]
    stock_actual = float(df_prod_compra.loc[idx, "stock"])
    c_actual = float(df_prod_compra.loc[idx, "precio_compra"])
    v_actual = float(df_prod_compra.loc[idx, "precio_venta"])
    u_medida = df_prod_compra.loc[idx, "unidad_medida"]
    st.info(f"📏 **Unidad de Medida:** {u_medida}  |  📦 **Stock actual:** {fmt_cant(stock_actual)} {u_medida}  |  🏷️ **Precio Compra:** {fmt_soles(c_actual)}  |  💰 **Precio Venta:** {fmt_soles(v_actual)}")
    with st.form("form_compra_stock"):
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            cantidad_a_comprar = st.number_input(f"Cantidad a sumar al stock ({u_medida})", min_value=0.00001, value=1.0, step=1.0, format="%.5f")
            nuevo_precio_compra = st.number_input("Nuevo Precio de Compra / Costo unitario (S/)", min_value=0.0, value=float(c_actual), step=0.10, format="%.2f")
        with col_c2:
            nuevo_precio_venta = st.number_input("Nuevo Precio de Venta (S/)", min_value=0.0, value=float(v_actual), step=0.10, format="%.2f")
            st.write("")
            st.write(f"**Costo Total de la Compra:** {fmt_soles(cantidad_a_comprar * nuevo_precio_compra)}")
        btn_guardar_compra = st.form_submit_button("➕ Registrar Compra y Actualizar Inventario", type="primary")
        if btn_guardar_compra:
            fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
            nuevo_stock_total = stock_actual + cantidad_a_comprar
            costo_total_compra = cantidad_a_comprar * nuevo_precio_compra
            with conn.session as s:
                s.execute(
                    text(
                        """
                        INSERT INTO compras (producto_id, cantidad, precio_compra_anterior, precio_compra_nuevo, precio_venta_anterior, precio_venta_nuevo, costo_total, fecha_hora)
                        VALUES (:p_id, :cant, :p_c_ant, :p_c_nue, :p_v_ant, :p_v_nue, :c_tot, :f_h)
                        """
                    ),
                    dict(
                        p_id=int(p_id),
                        cant=float(cantidad_a_comprar),
                        p_c_ant=float(c_actual),
                        p_c_nue=float(nuevo_precio_compra),
                        p_v_ant=float(v_actual),
                        p_v_nue=float(nuevo_precio_venta),
                        c_tot=float(costo_total_compra),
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
                        n_stock=float(nuevo_stock_total),
                        n_p_compra=float(nuevo_precio_compra),
                        n_p_venta=float(nuevo_precio_venta),
                        p_id=int(p_id),
                    ),
                )
                if nuevo_precio_venta != v_actual:
                    s.execute(
                        text(
                            """
                            INSERT INTO historial_precios (producto_id, precio_anterior, precio_nuevo, fecha_cambio)
                            VALUES (:p_id, :v_ant, :v_nue, :f_h)
                            """
                        ),
                        dict(p_id=int(p_id), v_ant=float(v_actual), v_nue=float(nuevo_precio_venta), f_h=fecha_ahora),
                    )
                s.commit()
            flash_success(f"🎉 ¡Compra registrada con éxito! Stock actualizado a {fmt_cant(nuevo_stock_total)} {u_medida}.")
            st.rerun()


def vista_historial_compras(conn):
    st.header("Historial de Compras y Reposiciones")
    query_compras = """
        SELECT c.id AS id_compra, c.fecha_hora, p.codigo_interno, p.nombre AS producto,
               c.cantidad, p.unidad_medida, c.precio_compra_anterior, c.precio_compra_nuevo,
               c.precio_venta_anterior, c.precio_venta_nuevo, c.costo_total
        FROM compras c
        JOIN productos p ON c.producto_id = p.id
        ORDER BY c.fecha_hora DESC
    """
    df_compras = conn.query(query_compras, ttl=0)
    if df_compras.empty:
        st.info("Aún no se han registrado compras de mercadería.")
    else:
        mostrar_tabla(df_compras)
        csv_compras = df_compras.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="📥 Descargar Historial de Compras en CSV",
            data=csv_compras,
            file_name=f"historial_compras_{obtener_hora_peru().strftime('%Y-%m-%d_%H-%M-%S')}.csv",
            mime="text/csv",
        )


def vista_actualizar_precios(conn):
    st.header("Actualizar Precios y Costos Independiente")
    df_productos = conn.query("SELECT id, codigo_interno, nombre, precio_venta, precio_compra FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%' ORDER BY nombre", ttl=0)
    if df_productos.empty:
        st.info("No hay productos para actualizar.")
        return

    df_productos["opcion_combo"] = df_productos["nombre"] + " (Cod: " + df_productos["codigo_interno"] + ")"
    producto_seleccionado = st.selectbox("Selecciona el producto a modificar:", df_productos["opcion_combo"])
    if not producto_seleccionado:
        return

    idx = df_productos[df_productos["opcion_combo"] == producto_seleccionado].index[0]
    prod_id = int(df_productos.loc[idx, "id"])
    precio_actual = float(df_productos.loc[idx, "precio_venta"])
    costo_actual = float(df_productos.loc[idx, "precio_compra"]) if pd.notna(df_productos.loc[idx, "precio_compra"]) else 0.0

    st.write(f"**Precio de compra (Costo) actual:** {fmt_soles(costo_actual)}")
    st.write(f"**Precio de venta actual:** {fmt_soles(precio_actual)}")

    with st.form("form_actualizar_precios_costos"):
        nuevo_costo = st.number_input("Nuevo Precio de Compra / Costo (S/)", min_value=0.0, value=costo_actual, step=0.10, format="%.2f")
        nuevo_precio = st.number_input("Nuevo Precio de Venta (S/)", min_value=0.0, value=precio_actual, step=0.10, format="%.2f")

        btn_guardar_precios = st.form_submit_button("💾 Guardar Nuevos Precios y Costos", type="primary")
        if btn_guardar_precios:
            fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
            with conn.session as s:
                s.execute(
                    text("UPDATE productos SET precio_compra = :n_c, precio_venta = :n_p WHERE id = :p_id"),
                    dict(n_c=float(nuevo_costo), n_p=float(nuevo_precio), p_id=prod_id),
                )
                if nuevo_precio != precio_actual:
                    s.execute(
                        text(
                            """
                            INSERT INTO historial_precios (producto_id, precio_anterior, precio_nuevo, fecha_cambio)
                            VALUES (:p_id, :p_ant, :p_nue, :f_h)
                            """
                        ),
                        dict(p_id=prod_id, p_ant=float(precio_actual), p_nue=float(nuevo_precio), f_h=fecha_ahora),
                    )
                s.commit()
            flash_success("✅ ¡Precios y costos actualizados correctamente sin alterar el stock!")
            st.rerun()


def vista_historial_precios(conn):
    st.header("Historial de Cambios de Precios")
    query = """
        SELECT hp.id, p.codigo_interno, p.nombre, hp.precio_anterior, hp.precio_nuevo, hp.fecha_cambio
        FROM historial_precios hp
        JOIN productos p ON hp.producto_id = p.id
        ORDER BY hp.fecha_cambio DESC
    """
    df_historial = conn.query(query, ttl=0)
    if df_historial.empty:
        st.info("Aún no se han registrado cambios de precios.")
    else:
        mostrar_tabla(df_historial)


def vista_eliminar_producto(conn):
    st.header("Eliminar Producto del Inventario")
    st.warning("⚠️ **Precaución:** Se recomienda pasar a stock 0 e inactivar en lugar de eliminar si tiene historial.")
    busqueda_del = st.text_input("🔍 Escribe para buscar el producto que deseas desactivar (por nombre o código):")
    query_del = "SELECT id, codigo_interno, nombre, stock, precio_venta, unidad_medida FROM productos WHERE UPPER(nombre) NOT LIKE '%[INACTIVO]%'"
    params_del = {}
    if busqueda_del:
        query_del += " AND (LOWER(nombre) LIKE LOWER(:busq) OR LOWER(codigo_interno) LIKE LOWER(:busq))"
        params_del["busq"] = f"%{busqueda_del}%"
    df_prod_del = conn.query(query_del, params=params_del, ttl=0)
    if df_prod_del.empty:
        st.info("No se encontró ningún producto.")
        return

    df_prod_del["opcion_eliminar"] = df_prod_del["nombre"] + " [Código: " + df_prod_del["codigo_interno"] + "] - Stock: " + df_prod_del["stock"].apply(fmt_cant)
    prod_a_eliminar = st.selectbox("Selecciona el producto a desactivar:", df_prod_del["opcion_eliminar"])
    if not prod_a_eliminar:
        return

    idx_d = df_prod_del[df_prod_del["opcion_eliminar"] == prod_a_eliminar].index[0]
    id_producto_borrar = int(df_prod_del.loc[idx_d, "id"])
    nombre_producto_borrar = str(df_prod_del.loc[idx_d, "nombre"])
    confirmar_check = st.checkbox(f"Confirmo que deseo marcar como inactivo y poner el stock a 0: '{nombre_producto_borrar}'")
    if st.button("❌ Marcar como Inactivo / Stock a 0", type="primary"):
        if confirmar_check:
            try:
                with conn.session as s:
                    s.execute(
                        text("UPDATE productos SET stock = 0, nombre = nombre || ' [INACTIVO]' WHERE id = :p_id"),
                        dict(p_id=id_producto_borrar),
                    )
                    s.commit()
                flash_success(f"✅ El producto '{nombre_producto_borrar}' ha sido desactivado y su stock se puso en 0.")
                st.rerun()
            except Exception as e:
                st.error(f"❌ Error al actualizar el producto: {e}")
        else:
            st.warning("⚠️ Por favor, marca la casilla de confirmación antes de proceder.")
