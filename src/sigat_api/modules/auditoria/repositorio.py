"""Consulta de bitácora."""

from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


class RepositorioAuditoria:
    def __init__(self, con: AsyncConnection) -> None:
        self._con = con

    async def listar(
        self,
        desde: datetime | None,
        hasta: datetime | None,
        tablas: list[str] | None,
        usua_id: int | None,
        cursor: str | None,
    ) -> Any:
        return (
            (
                await self._con.execute(
                    text(
                        """SELECT b.*,u.usua_usuario AS usuario FROM sigat.bitacora_auditoria b
          LEFT JOIN sigat.usuario u USING(usua_id)
          WHERE (CAST(:d AS timestamptz) IS NULL OR b.bita_t_registro>=:d)
          AND (CAST(:h AS timestamptz) IS NULL OR b.bita_t_registro<=:h)
          AND (CAST(:u AS integer) IS NULL OR b.usua_id=:u)
          AND (CAST(:tab AS text[]) IS NULL OR b.bita_tabla=ANY(CAST(:tab AS text[])))
          AND (CAST(:c AS bigint) IS NULL OR b.bita_id<CAST(:c AS bigint)) ORDER BY b.bita_id DESC LIMIT 201"""
                    ),
                    {"d": desde, "h": hasta, "u": usua_id, "tab": tablas, "c": cursor},
                )
            )
            .mappings()
            .all()
        )

    async def registrar_acceso(
        self, usua_id: int, tabla: str, registro: str, detalle: dict[str, Any]
    ) -> None:
        import json

        await self._con.execute(
            text("""INSERT INTO sigat.bitacora_auditoria(usua_id,bita_tabla,bita_registro,bita_accion,bita_detalle)
          VALUES(:u,:t,:r,'ACCESO',CAST(:d AS jsonb))"""),
            {"u": usua_id, "t": tabla, "r": registro, "d": json.dumps(detalle)},
        )
