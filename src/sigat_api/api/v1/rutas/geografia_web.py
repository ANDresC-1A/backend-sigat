"""Extensiones compatibles para el editor administrativo."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import text

from sigat_api.api.dependencias import ConexionDep, requiere
from sigat_api.api.v1.comunes import ERRORES
from sigat_api.compartido.errores import NoEncontrado, NoImplementado
from sigat_api.compartido.tipos import Actor
from sigat_api.modules.configuracion.esquemas import Predio
from sigat_api.modules.configuracion.geografia_web import (
    EstadoPredio,
    GeografiaWeb,
    ProductorPredio,
    Publicacion,
    PublicacionResultado,
    VistaPreviaEstado,
)

router = APIRouter(tags=["Geografía web"], responses=ERRORES)
Admin = Annotated[Actor, Depends(requiere("predios.editar"))]


async def publicacion_disponible(con: ConexionDep) -> bool:
    return bool(await con.scalar(
        text("""SELECT to_regclass('sigat.publicacion_mapa') IS NOT NULL
                  AND to_regclass('sigat.entrada_predio') IS NOT NULL""")
    ))


@router.get("/levantamientos/capacidad")
async def capacidad_publicacion(actor: Admin, con: ConexionDep) -> dict[str, bool]:
    return {"publicacion_disponible": await publicacion_disponible(con)}


@router.get("/lotes/{lote_id}/opciones-trampa")
async def opciones_trampa(
    lote_id: int, actor: Annotated[Actor, Depends(requiere("trampas.editar"))], con: ConexionDep
) -> dict[str, Any]:
    service = GeografiaWeb(con)
    if not await service.repo.lote_visible(actor.usua_id, lote_id):
        raise NoEncontrado("El lote no existe o no es visible.")
    rows = (
        (
            await con.execute(
                text("""SELECT DISTINCT t.tecn_id AS id,pe.pers_nombre||' '||pe.pers_apellido AS label
      FROM sigat.tecnico t JOIN sigat.persona pe USING(pers_cc) JOIN sigat.usuario u USING(pers_cc)
      JOIN sigat.estado_registro e ON e.esta_id=u.esta_id
      WHERE e.esta_descripcion='activo' AND u.usua_eliminado_en IS NULL AND (
        t.tecn_id IN(SELECT p.pred_tecnico_registro_id FROM sigat.predio p JOIN sigat.lote l USING(pred_id) WHERE l.lote_id=:l)
        OR u.usua_id IN(SELECT a.usua_id FROM sigat.v_asignacion_lote_tecnico a WHERE a.lote_id=:l AND a.vigente))
      ORDER BY label"""),
                {"l": lote_id},
            )
        )
        .mappings()
        .all()
    )
    return {"tecnicos": [dict(r) for r in rows]}


@router.post("/levantamientos/confirmacion", response_model=PublicacionResultado)
async def publicar(s: Publicacion, actor: Admin, con: ConexionDep) -> dict[str, Any]:
    if not await publicacion_disponible(con):
        raise NoImplementado("Publicación de mapas; falta la migración 0015p en esta base")
    return await GeografiaWeb(con).publicar(actor, s)


@router.get("/predios/{pred_id}/estado/previsualizacion", response_model=VistaPreviaEstado)
async def preview(pred_id: int, actor: Admin, con: ConexionDep) -> dict[str, Any]:
    raise NoImplementado("Estado de finca; el esquema oficial no define baja de predios")


@router.post("/predios/{pred_id}/estado", response_model=Predio)
async def estado(pred_id: int, s: EstadoPredio, actor: Admin, con: ConexionDep) -> Predio:
    raise NoImplementado("Estado de finca; el esquema oficial no define baja de predios")


@router.post("/predios/{pred_id}/productor", response_model=Predio)
async def productor(pred_id: int, s: ProductorPredio, actor: Admin, con: ConexionDep) -> Predio:
    raise NoImplementado("Cambio de propietario; falta definir cómo conservar el motivo y la auditoría")
