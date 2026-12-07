import pandas as pd
from sqlalchemy import text

from modules.utils import fmt_cant, fmt_soles, normalizar_texto, obtener_hora_peru


def asegurar_tabla_consultas(conn):
    is_sqlite = conn.engine.dialect.name == "sqlite"
    id_col = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
    bool_col = "INTEGER DEFAULT 0" if is_sqlite else "BOOLEAN DEFAULT FALSE"
    ts_col = "TEXT" if is_sqlite else "TIMESTAMP"
    with conn.session as s:
        s.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS consultas_clientes (
                    id {id_col},
                    producto_consultado TEXT NOT NULL,
                    categoria TEXT,
                    cantidad_preguntada TEXT,
                    precio_referencia TEXT,
                    observacion TEXT,
                    registrado_por TEXT,
                    veces_preguntado INTEGER DEFAULT 1,
                    atendido {bool_col},
                    fecha_hora {ts_col}
                )
                """
            )
        )
        if not is_sqlite:
            s.execute(text("ALTER TABLE consultas_clientes ENABLE ROW LEVEL SECURITY"))
        s.commit()


def asegurar_tabla_devoluciones(conn):
    is_sqlite = conn.engine.dialect.name == "sqlite"
    id_col = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
    ts_col = "TEXT" if is_sqlite else "TIMESTAMP"
    with conn.session as s:
        s.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS devoluciones (
                    id {id_col},
                    venta_id INTEGER,
                    producto_id INTEGER,
                    cantidad NUMERIC(15,5),
                    monto_reembolso NUMERIC(15,5),
                    motivo TEXT,
                    registrado_por TEXT,
                    fecha_hora {ts_col}
                )
                """
            )
        )
        if not is_sqlite:
            s.execute(text("ALTER TABLE devoluciones ENABLE ROW LEVEL SECURITY"))
        s.commit()


def asegurar_tabla_producto_proveedores(conn):
    is_sqlite = conn.engine.dialect.name == "sqlite"
    id_col = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
    with conn.session as s:
        s.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS producto_proveedores (
                    id {id_col},
                    producto_id INTEGER NOT NULL,
                    proveedor_id INTEGER NOT NULL,
                    precio_compra REAL DEFAULT 0,
                    es_principal INTEGER DEFAULT 0,
                    UNIQUE(producto_id, proveedor_id)
                )
                """
            )
        )
        if not is_sqlite:
            s.execute(text("ALTER TABLE producto_proveedores ENABLE ROW LEVEL SECURITY"))
        s.execute(
            text(
                """
                INSERT INTO producto_proveedores (producto_id, proveedor_id, precio_compra, es_principal)
                SELECT p.id, p.proveedor_id, COALESCE(p.precio_compra, 0), 1
                FROM productos p
                WHERE p.proveedor_id IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM producto_proveedores pp
                      WHERE pp.producto_id = p.id AND pp.proveedor_id = p.proveedor_id
                  )
                """
            )
        )
        s.commit()


def obtener_mapa_proveedores_producto(conn):
    asegurar_tabla_producto_proveedores(conn)
    df_pp = conn.query(
        """
        SELECT pp.id, pp.producto_id, pp.proveedor_id,
               COALESCE(pp.precio_compra, 0) AS precio_compra,
               COALESCE(pp.es_principal, 0) AS es_principal,
               pr.nombre AS proveedor_nombre,
               pr.telefono AS proveedor_telefono,
               pr.contacto AS proveedor_contacto
        FROM producto_proveedores pp
        JOIN proveedores pr ON pp.proveedor_id = pr.id
        ORDER BY
            CASE WHEN COALESCE(pp.precio_compra, 0) > 0 THEN 0 ELSE 1 END ASC,
            pp.precio_compra ASC,
            pp.es_principal DESC,
            pr.nombre ASC
        """,
        ttl=0,
    )
    mapa = {}
    if not df_pp.empty:
        for _, r in df_pp.iterrows():
            pid = int(r["producto_id"])
            mapa.setdefault(pid, []).append(
                {
                    "pp_id": int(r["id"]),
                    "producto_id": pid,
                    "proveedor_id": int(r["proveedor_id"]),
                    "precio_compra": float(r["precio_compra"] or 0.0),
                    "es_principal": int(r["es_principal"] or 0),
                    "proveedor_nombre": str(r["proveedor_nombre"]).strip(),
                    "proveedor_telefono": str(r["proveedor_telefono"]).strip() if pd.notna(r["proveedor_telefono"]) else "",
                    "proveedor_contacto": str(r["proveedor_contacto"]).strip() if pd.notna(r["proveedor_contacto"]) else "",
                }
            )
    return mapa


def resumen_proveedores_texto(lista_provs):
    if not lista_provs:
        return "Sin proveedor"
    if len(lista_provs) == 1:
        p = lista_provs[0]
        return f"{p['proveedor_nombre']} ({fmt_soles(p['precio_compra'])})"
    return " | ".join(
        f"{'⭐ ' if idx == 0 else ''}{p['proveedor_nombre']} ({fmt_soles(p['precio_compra'])})"
        for idx, p in enumerate(lista_provs)
    )


def asegurar_tabla_lista_final(conn):
    is_sqlite = conn.engine.dialect.name == "sqlite"
    id_col = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
    ts_col = "TEXT" if is_sqlite else "TIMESTAMP"
    with conn.session as s:
        s.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS lista_compras_final (
                    id {id_col},
                    producto_id INTEGER,
                    nombre_producto TEXT NOT NULL,
                    codigo_interno TEXT,
                    unidad_medida TEXT,
                    cantidad REAL DEFAULT 1,
                    cantidad_texto TEXT,
                    costo_unitario REAL DEFAULT 0,
                    proveedor_id INTEGER,
                    proveedor_nombre TEXT,
                    proveedor_telefono TEXT,
                    proveedor_contacto TEXT,
                    es_registrado INTEGER DEFAULT 0,
                    fecha_hora {ts_col}
                )
                """
            )
        )
        if not is_sqlite:
            s.execute(text("ALTER TABLE lista_compras_final ENABLE ROW LEVEL SECURITY"))
        s.commit()


def _limpiar_proveedor_nombre(prov_nom):
    if prov_nom is None or pd.isna(prov_nom):
        return None
    s = str(prov_nom).strip()
    if not s or s.startswith("⚠️"):
        return None
    return s


def guardar_items_en_lista_final(conn, items, sumar_si_existe=False):
    asegurar_tabla_lista_final(conn)
    if not items:
        return 0, 0
    fecha_ahora = obtener_hora_peru().strftime("%Y-%m-%d %H:%M:%S")
    df_exist = conn.query("SELECT id, producto_id, nombre_producto, cantidad, unidad_medida FROM lista_compras_final", ttl=0)
    by_pid = {}
    by_norm = {}
    if not df_exist.empty:
        for _, r in df_exist.iterrows():
            if pd.notna(r["producto_id"]):
                by_pid[int(r["producto_id"])] = r
            norm_n = normalizar_texto(r["nombre_producto"])
            if norm_n:
                by_norm[norm_n] = r

    insertados = 0
    actualizados = 0
    with conn.session as s:
        for it in items:
            pid = it.get("producto_id")
            pid = int(pid) if pid is not None and not pd.isna(pid) else None
            nombre_p = str(it.get("nombre_producto") or "").strip()
            if not nombre_p:
                continue
            cod = str(it.get("codigo_interno") or "-").strip() or "-"
            uni = str(it.get("unidad_medida") or "Unidad").strip() or "Unidad"
            try:
                cant = float(it.get("cantidad") or 1.0)
                if cant <= 0:
                    cant = 1.0
            except (TypeError, ValueError):
                cant = 1.0
            cant_txt = str(it.get("cantidad_texto") or f"{fmt_cant(cant)} {uni}").strip()
            try:
                costo_u = float(it.get("costo_unitario") or 0.0)
            except (TypeError, ValueError):
                costo_u = 0.0
            prov_id = it.get("proveedor_id")
            prov_id = int(prov_id) if prov_id is not None and not pd.isna(prov_id) else None
            prov_nom = _limpiar_proveedor_nombre(it.get("proveedor_nombre"))
            if prov_nom is None:
                prov_id = None
            prov_tel = str(it.get("proveedor_telefono") or "").strip() if prov_nom else ""
            prov_cont = str(it.get("proveedor_contacto") or "").strip() if prov_nom else ""
            es_reg = 1 if it.get("es_registrado") else 0

            norm_key = normalizar_texto(nombre_p)
            existente = by_pid.get(pid) if pid is not None and pid in by_pid else by_norm.get(norm_key)

            if existente is not None:
                id_ex = int(existente["id"])
                cant_act = float(existente["cantidad"] or 0.0)
                nueva_cant = (cant_act + cant) if sumar_si_existe else cant
                nuevo_txt = f"{fmt_cant(nueva_cant)} {uni}" if sumar_si_existe else cant_txt
                s.execute(
                    text(
                        """
                        UPDATE lista_compras_final
                        SET cantidad = :cant,
                            cantidad_texto = :ctxt,
                            costo_unitario = :cu,
                            proveedor_id = :pid_prov,
                            proveedor_nombre = :pnom,
                            proveedor_telefono = :ptel,
                            proveedor_contacto = :pcont,
                            es_registrado = :ereg,
                            fecha_hora = :f_h
                        WHERE id = :id_ex
                        """
                    ),
                    dict(
                        cant=nueva_cant,
                        ctxt=nuevo_txt,
                        cu=costo_u,
                        pid_prov=prov_id,
                        pnom=prov_nom,
                        ptel=prov_tel,
                        pcont=prov_cont,
                        ereg=es_reg,
                        f_h=fecha_ahora,
                        id_ex=id_ex,
                    ),
                )
                actualizados += 1
            else:
                s.execute(
                    text(
                        """
                        INSERT INTO lista_compras_final (
                            producto_id, nombre_producto, codigo_interno, unidad_medida,
                            cantidad, cantidad_texto, costo_unitario, proveedor_id,
                            proveedor_nombre, proveedor_telefono, proveedor_contacto,
                            es_registrado, fecha_hora
                        ) VALUES (
                            :p_id, :nom, :cod, :uni,
                            :cant, :ctxt, :cu, :prov_id,
                            :pnom, :ptel, :pcont,
                            :ereg, :f_h
                        )
                        """
                    ),
                    dict(
                        p_id=pid,
                        nom=nombre_p,
                        cod=cod,
                        uni=uni,
                        cant=cant,
                        ctxt=cant_txt,
                        cu=costo_u,
                        prov_id=prov_id,
                        pnom=prov_nom,
                        ptel=prov_tel,
                        pcont=prov_cont,
                        ereg=es_reg,
                        f_h=fecha_ahora,
                    ),
                )
                insertados += 1
        s.commit()
    return insertados, actualizados
