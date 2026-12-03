"""Aísla la eliminación auditada de usuarios en un propietario sin LOGIN.

La revisión 0016 ya está aplicada en instalaciones existentes y no se modifica.
"""

from pathlib import Path

from alembic import op
from sqlalchemy import text
from sqlalchemy.util import await_only

from sigat_api.config import obtener_configuracion

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

ARCHIVO = Path(__file__).resolve().parents[2] / "bd/sql/27_eliminacion_usuario_privilegiada.sql"
REVERSA = Path(__file__).resolve().parents[2] / "bd/sql/28_revertir_eliminacion_privilegiada.sql"


def upgrade() -> None:
    cfg = obtener_configuracion()
    secreto = cfg.jwt_secreto.get_secret_value()
    if cfg.jwt_algoritmo != "HS256" or len(secreto.encode("utf-8")) < 32:
        raise RuntimeError("0017 requiere SIGAT_JWT_SECRETO de 32 bytes o más y HS256")
    await_only(op.get_bind().connection.driver_connection.execute(ARCHIVO.read_text(encoding="utf-8")))
    op.get_bind().execute(
        text("""INSERT INTO sigat.baja_token_config(id,secreto,emisor,audiencia)
                VALUES (true,CAST(:secreto AS bytea),:emisor,:audiencia)"""),
        {"secreto": secreto.encode("utf-8"), "emisor": cfg.jwt_emisor,
         "audiencia": cfg.jwt_audiencia},
    )


def downgrade() -> None:
    con = op.get_bind()
    await_only(con.connection.driver_connection.execute(REVERSA.read_text(encoding="utf-8")))
