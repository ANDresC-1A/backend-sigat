"""Publicación del mapa por tablas oficiales y la entrada auxiliar aprobada.

La revisión 0016 une esta rama con la reserva 0015 sin aplicar su DDL antiguo.
Una instalación que sí lo aplicó se convierte solo si coincide y no contiene datos.
"""

from pathlib import Path

from alembic import op
from sqlalchemy import text
from sqlalchemy.util import await_only

revision = "0015p"
down_revision = "0014"
branch_labels = ("publicacion_mapa_segura",)
depends_on = None


def upgrade():
    con = op.get_bind()
    antiguo = con.scalar(text("""SELECT to_regclass('sigat.elemento_geografico') IS NOT NULL
        OR to_regclass('sigat.publicacion_geografica') IS NOT NULL
        OR EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema='sigat' AND table_name='predio'
                      AND column_name='pred_activo')"""))
    if antiguo:
        # Instalaciones antiguas pueden estar en 0015 con su DDL original.
        # La conversión solo admite estructuras conocidas y sin datos; cualquier
        # diferencia aborta toda la transacción antes de publicar el mapa nuevo.
        conversion = (Path(__file__).resolve().parents[2] / "bd/sql/26_conciliar_0015_legada.sql").read_text(
            encoding="utf-8"
        )
        await_only(op.get_bind().connection.driver_connection.execute(conversion))
    entrada = bool(con.scalar(text("SELECT to_regclass('sigat.entrada_predio') IS NOT NULL")))
    publicacion = bool(con.scalar(text("SELECT to_regclass('sigat.publicacion_mapa') IS NOT NULL")))
    if entrada or publicacion:
        if not (entrada and publicacion):
            raise RuntimeError("La publicación del mapa está instalada parcialmente; revise el esquema.")
        columnas = {
            (fila[0], fila[1])
            for fila in con.execute(text("""SELECT table_name, column_name
                FROM information_schema.columns WHERE table_schema='sigat'
                  AND table_name IN ('entrada_predio','publicacion_mapa')"""))
        }
        requeridas = {
            ("entrada_predio", nombre) for nombre in (
                "entr_id", "pred_id", "lote_id", "entr_nombre", "entr_codigo",
                "entr_observacion", "entr_tipo_acceso", "entr_geom", "entr_version",
                "entr_actualizado_en",
            )
        } | {
            ("publicacion_mapa", nombre) for nombre in (
                "operacion_id", "usua_id", "pred_id", "contenido_hash", "respuesta", "creada_en",
            )
        }
        geometria = con.execute(text("""SELECT postgis_typmod_type(a.atttypmod),
                   postgis_typmod_srid(a.atttypmod) FROM pg_attribute a
                   WHERE a.attrelid='sigat.entrada_predio'::regclass AND a.attname='entr_geom'""")).first()
        disparadores = {
            fila[0] for fila in con.execute(text("""SELECT tgname FROM pg_trigger
                WHERE tgrelid='sigat.entrada_predio'::regclass AND NOT tgisinternal"""))
        }
        if (not requeridas <= columnas or geometria is None or tuple(geometria) != ("Point", 4326)
                or not {"trg_validar_entrada_predio", "trg_aud_entrada_predio"} <= disparadores):
            raise RuntimeError("Las tablas del mapa no coinciden con la revisión 0015p.")
        return  # Instalación previa mediante 00_instalar_todo.sql; no recrear ni borrar datos.
    sql = (Path(__file__).resolve().parents[2] / "bd/sql/25_publicacion_mapa_segura.sql").read_text(
        encoding="utf-8"
    )
    await_only(op.get_bind().connection.driver_connection.execute(sql))


def downgrade():
    con = op.get_bind()
    used = con.scalar(
        text("""SELECT (SELECT count(*) FROM sigat.publicacion_mapa)
                          + (SELECT count(*) FROM sigat.entrada_predio)""")
    )
    if used:
        raise RuntimeError("Hay mapas publicados. Conserve la base y prepare una migración de datos.")
    con.execute(text("DROP TABLE sigat.publicacion_mapa"))
    con.execute(text("DROP TABLE sigat.entrada_predio"))
    con.execute(text("DROP FUNCTION sigat.fn_validar_entrada_predio()"))
