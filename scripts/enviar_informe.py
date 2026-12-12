import argparse
from datetime import date
import importlib.util
import os
from pathlib import Path
import sys

from sqlalchemy import create_engine

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from modules.informes_correo import (
    calcular_rango_periodo,
    enviar_correo_informe,
    fmt_soles,
    generar_analisis_ia_informe,
    generar_graficos_informe,
    generar_pdf_informe,
    recopilar_datos_informe,
    renderizar_html_informe,
)


def _normalizar_db_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        tiene_psycopg = importlib.util.find_spec("psycopg") is not None
        tiene_psycopg2 = importlib.util.find_spec("psycopg2") is not None
        if tiene_psycopg and not tiene_psycopg2:
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera y envía informes automáticos (diario, semanal o mensual) de la ferretería."
    )
    parser.add_argument(
        "--tipo",
        required=True,
        choices=["diario", "semanal", "mensual"],
        help="Tipo de informe a generar.",
    )
    parser.add_argument(
        "--fecha",
        default="",
        help="Fecha de referencia YYYY-MM-DD (opcional; por defecto hoy en Perú UTC-5).",
    )
    parser.add_argument(
        "--db-url",
        default="",
        help="URL SQLAlchemy de la base de datos (por defecto usa variable de entorno DATABASE_URL).",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Usa la base local ferreteria_local.db para pruebas.",
    )
    parser.add_argument(
        "--sin-ia",
        action="store_true",
        help="Omite el análisis con Gemini (útil para pruebas deterministas).",
    )
    parser.add_argument(
        "--solo-si-hay-movimiento",
        action="store_true",
        help="No envía correo si el período no registró ventas, gastos, compras ni alertas.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Genera el informe completo sin enviarlo por correo.",
    )
    parser.add_argument(
        "--salida-html",
        default="",
        help="Ruta opcional para guardar una vista previa HTML autocontenida del informe.",
    )
    parser.add_argument(
        "--salida-pdf",
        default="",
        help="Ruta opcional para guardar el PDF generado localmente.",
    )
    args = parser.parse_args()

    fecha_ref = None
    fecha_explicita = False
    if args.fecha and args.fecha.strip():
        fecha_ref = date.fromisoformat(args.fecha.strip())
        fecha_explicita = True

    if args.local:
        db_local = (REPO_ROOT / "ferreteria_local.db").resolve()
        if not db_local.exists():
            print(f"ERROR: No existe la base local esperada en {db_local}", file=sys.stderr)
            return 2
        db_url = f"sqlite:///{db_local.as_posix()}"
    else:
        db_url = _normalizar_db_url(args.db_url or os.environ.get("DATABASE_URL", ""))
        if not db_url:
            print(
                "ERROR: Falta DATABASE_URL (o pasa --db-url / --local para pruebas).",
                file=sys.stderr,
            )
            return 2

    periodo = calcular_rango_periodo(
        args.tipo,
        fecha_ref=fecha_ref,
        fecha_explicita=fecha_explicita,
    )

    engine = create_engine(db_url, pool_pre_ping=True)
    try:
        datos = recopilar_datos_informe(
            engine=engine,
            tipo=periodo["tipo"],
            fecha_ini=periodo["fecha_ini"],
            fecha_fin=periodo["fecha_fin"],
            prev_ini=periodo["prev_ini"],
            prev_fin=periodo["prev_fin"],
            etiqueta_periodo=periodo["etiqueta_periodo"],
            etiqueta_prev=periodo["etiqueta_prev"],
        )
    finally:
        engine.dispose()

    k = datos["kpis"]
    print(
        f"[{datos['tipo'].upper()}] {datos['etiqueta_periodo']} ({datos['fecha_ini']}..{datos['fecha_fin']}) | "
        f"Boletas: {k['n_boletas']} | Ventas Netas: {fmt_soles(k['ventas_netas'])} | "
        f"Gastos: {fmt_soles(k['gastos_totales'])} | Compras: {fmt_soles(k['compras_totales'])} | "
        f"Utilidad Neta: {fmt_soles(k['utilidad_neta'])}"
    )

    if args.solo_si_hay_movimiento and not datos["tiene_movimiento"]:
        print("Sin movimientos registrados en el período; envío omitido por --solo-si-hay-movimiento.")
        return 0

    graficos = generar_graficos_informe(datos)
    print(f"Gráficos generados: {len(graficos)} ({', '.join(graficos.keys()) if graficos else 'ninguno'})")

    if args.sin_ia:
        analisis_ia = {"ok": False, "titular": "", "puntos_clave": [], "acciones_sugeridas": [], "error": "Omitido (--sin-ia)"}
    else:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        modelo = os.environ.get("GEMINI_MODELO", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        analisis_ia = generar_analisis_ia_informe(datos, api_key=api_key, modelo=modelo)
    print(f"Análisis IA: {'OK' if analisis_ia.get('ok') else 'No aplicado (' + str(analisis_ia.get('error', '')) + ')'}")

    pdf_nombre, pdf_bytes = generar_pdf_informe(datos, analisis_ia, graficos)
    if pdf_bytes:
        print(f"PDF generado: {pdf_nombre} ({len(pdf_bytes) / 1024:.1f} KB)")
        if args.salida_pdf and args.salida_pdf.strip():
            pdf_out = Path(args.salida_pdf.strip())
            pdf_out.parent.mkdir(parents=True, exist_ok=True)
            pdf_out.write_bytes(pdf_bytes)
            print(f"PDF guardado en: {pdf_out}")
    else:
        print("PDF omitido: reportlab no instalado.")

    if args.salida_html and args.salida_html.strip():
        asunto_prev, html_prev, _ = renderizar_html_informe(
            datos, analisis_ia, graficos, modo_cid=False, tiene_pdf=bool(pdf_bytes)
        )
        out_path = Path(args.salida_html.strip())
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html_prev, encoding="utf-8")
        print(f"Vista previa HTML guardada en: {out_path} ({asunto_prev})")

    if args.dry_run:
        print("Modo --dry-run activo: correo NO enviado.")
        return 0

    asunto, html_body, texto_plano = renderizar_html_informe(
        datos, analisis_ia, graficos, modo_cid=True, tiene_pdf=bool(pdf_bytes)
    )
    config_correo = {
        "email_to": os.environ.get("EMAIL_TO", ""),
        "email_from": os.environ.get("EMAIL_FROM", ""),
        "smtp_host": os.environ.get("SMTP_HOST", ""),
        "smtp_port": os.environ.get("SMTP_PORT", ""),
        "smtp_user": os.environ.get("SMTP_USER", ""),
        "smtp_password": os.environ.get("SMTP_PASSWORD", ""),
        "resend_api_key": os.environ.get("RESEND_API_KEY", ""),
    }
    resultado_envio = enviar_correo_informe(
        asunto=asunto,
        html_body=html_body,
        texto_plano=texto_plano,
        graficos=graficos,
        config=config_correo,
        pdf_adjunto=(pdf_nombre, pdf_bytes) if pdf_bytes else None,
    )
    print(f"Correo enviado con éxito: {resultado_envio}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
