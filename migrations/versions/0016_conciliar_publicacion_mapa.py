"""Concilia las revisiones 0015 y 0015p sin tocar datos ni esquema.

Una base que ya está en 0015p conserva las entradas publicadas. Una base nueva
recibe únicamente el DDL de 0015p. La 0015 antigua queda como reserva sin DDL.
"""

revision = "0016"
down_revision = ("0015", "0015p")
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op
    from sqlalchemy import text

    con = op.get_bind()
    antiguo = con.scalar(text("""SELECT to_regclass('sigat.elemento_geografico') IS NOT NULL
        OR to_regclass('sigat.publicacion_geografica') IS NOT NULL
        OR EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema='sigat' AND table_name='predio'
                      AND column_name='pred_activo')"""))
    if antiguo:
        raise RuntimeError(
            "La 0015 geográfica antigua ya alteró el esquema. Detenga la migración y "
            "prepare una conversión de datos revisada por el equipo de BD."
        )


def downgrade() -> None:
    pass
