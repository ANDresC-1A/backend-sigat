"""Casos de uso de auditoría."""

from datetime import datetime
from typing import Any

from sigat_api.compartido.errores import Prohibido, ReglaNegocio
from sigat_api.compartido.esquemas import Pagina
from sigat_api.compartido.tipos import Actor
from sigat_api.modules.auditoria import esquemas as e
from sigat_api.modules.auditoria.repositorio import RepositorioAuditoria

# bita_tabla -> categoría que muestra la web
CATEGORIAS: dict[str, e.CategoriaAuditoria] = {
    "usuario": "Usuarios",
    "persona": "Usuarios",
    "usuario_predio": "Usuarios",
    "predio": "Predio",
    "lote": "Predio",
    "lote_geometria": "Predio",
    "reticula": "Predio",
    "trampa": "Trampas",
    "ubicacion_trampa": "Trampas",
    "programa_inspeccion": "Configuración",
    "paquete_campo": "Configuración",
    "lectura_trampa": "Registros",
    "visita": "Registros",
    "aplicacion_fitosanitaria": "Registros",
    "cosecha": "Registros",
    "planificacion": "Registros",
    "concepto_aptitud": "Registros",
}


class ServicioAuditoria:
    def __init__(self, repo: RepositorioAuditoria) -> None:
        self._repo = repo

    async def listar(
        self,
        actor: Actor,
        desde: datetime | None,
        hasta: datetime | None,
        categoria: e.CategoriaAuditoria | None,
        usua_id: int | None,
        con_detalle: bool,
        cursor: str | None,
    ) -> Pagina[e.EntradaAuditoria]:
        """Solo ADMINISTRADOR. Ver el detalle de una fila con datos personales registra ACCESO."""
        if actor.rol.value != "ADMINISTRADOR":
            raise Prohibido("La auditoría solo está disponible para administración.")
        if cursor is not None and (not cursor.isdigit() or len(cursor) > 18):
            raise ReglaNegocio("Cursor de auditoría inválido.")
        tablas = [k for k, v in CATEGORIAS.items() if v == categoria] if categoria else None
        rows = await self._repo.listar(desde, hasta, tablas, usua_id, cursor)

        def entry(row: Any) -> e.EntradaAuditoria:
            # El resumen evita exponer datos personales, contraseñas o tokens de la bitácora.
            return e.EntradaAuditoria(
                bita_id=row["bita_id"],
                bita_t_registro=row["bita_t_registro"],
                usua_id=row["usua_id"],
                usuario=row["usuario"],
                bita_tabla=row["bita_tabla"],
                bita_registro=row["bita_registro"],
                bita_accion=row["bita_accion"],
                categoria=CATEGORIAS.get(row["bita_tabla"], "Sistema"),
                resumen=f"{row['bita_accion']} · {row['bita_tabla']} · {row['bita_registro']}",
                detalle={"tabla": row["bita_tabla"], "registro": row["bita_registro"]}
                if con_detalle
                else None,
            )

        items = [entry(row) for row in rows[:200]]
        if con_detalle:
            await self._repo.registrar_acceso(
                actor.usua_id, "bitacora_auditoria", "consulta", {"filas": len(items)}
            )
        return Pagina(items=items, siguiente=str(items[-1].bita_id) if len(rows) > 200 else None)

    async def recientes(self, actor: Actor, limite: int) -> list[e.EntradaAuditoria]:
        page = await self.listar(actor, None, None, None, None, False, None)
        return page.items[:limite]
