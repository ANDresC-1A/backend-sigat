"""Reserva de revisión 0015; el DDL original no fue aprobado.

El borrador previo alteraba ``predio``, ``usuario_predio`` y las reglas de
visibilidad. Ese borrador se descartó: esta revisión histórica no cambia el
esquema. La publicación aprobada vive en 0015p.
"""

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
