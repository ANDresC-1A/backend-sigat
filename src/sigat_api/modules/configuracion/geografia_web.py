"""Publicación atómica del editor web. Reutiliza las reglas de lotes y trampas."""

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, DecimalException
from typing import Any
from uuid import UUID

from pydantic import Field, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from sigat_api.compartido.errores import Conflicto, NoEncontrado, ReglaNegocio
from sigat_api.compartido.esquemas import Esquema
from sigat_api.compartido.tipos import Actor
from sigat_api.modules.configuracion import esquemas as e
from sigat_api.modules.configuracion.repositorio import RepositorioConfiguracion
from sigat_api.modules.configuracion.servicio import (
    ServicioLotes,
    ServicioPredios,
    ServicioReticula,
    ServicioTrampas,
)


class Publicacion(Esquema):
    operacion_id: UUID
    pred_id: int | None = None
    version_contrato: int = Field(1, ge=1, le=1)
    titulo: str = Field(min_length=1, max_length=150)
    mapa_base_revision: str = Field(max_length=5000000)
    geojson: dict[str, Any]
    recorrido_gps: list[dict[str, Any]] = Field(default_factory=list, max_length=20000)


class PublicacionResultado(Esquema):
    pred_id: int
    revision: str
    mensaje: str


class VistaPreviaEstado(Esquema):
    pred_id: int
    activo: bool
    actividades_pendientes: int
    revision: str


class EstadoPredio(Esquema):
    activo: bool
    motivo: str = Field(min_length=10, max_length=500)
    revision: str


class ProductorPredio(Esquema):
    usua_id: int
    motivo: str = Field(min_length=10, max_length=500)


def contar_vertices(value: Any) -> int:
    if not isinstance(value, list):
        raise ReglaNegocio("Las coordenadas deben ser arreglos GeoJSON.")
    if len(value) >= 2 and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in value[:2]):
        return 1
    return sum(contar_vertices(v) for v in value)


def contenido_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


class GeografiaWeb:
    def __init__(self, con: AsyncConnection, cola: Any = None) -> None:
        self.con = con
        self.repo = RepositorioConfiguracion(con)
        self.predios = ServicioPredios(self.repo, cola)
        self.lotes = ServicioLotes(self.repo, cola)
        self.trampas = ServicioTrampas(self.repo, cola)

    async def fila_predio(self, pid: int) -> RowMapping:
        row = (
            (
                await self.con.execute(
                    text("SELECT * FROM sigat.predio WHERE pred_id=:p FOR UPDATE"), {"p": pid}
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise NoEncontrado("La finca no existe.")
        return row

    async def usuario_rol(self, uid: int, rol: str) -> int:
        row = (
            (
                await self.con.execute(
                    text("""SELECT u.pers_cc FROM sigat.usuario u JOIN sigat.rol r USING(rol_id)
         JOIN sigat.estado_registro er USING(esta_id) WHERE u.usua_id=:u AND r.rol_codigo=:r
         AND u.usua_eliminado_en IS NULL AND er.esta_descripcion='activo' """),
                    {"u": uid, "r": rol},
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise ReglaNegocio(f"Seleccione un usuario activo con rol {rol}.")
        return int(row["pers_cc"])

    async def tecnico(self, uid: int) -> int:
        cc = await self.usuario_rol(uid, "TECNICO")
        tid = await self.con.scalar(text("SELECT tecn_id FROM sigat.tecnico WHERE pers_cc=:cc"), {"cc": cc})
        if not tid:
            raise ReglaNegocio("El técnico no tiene su registro de instalación.")
        return int(tid)

    async def pendientes(self, pid: int) -> int:
        return int(
            await self.con.scalar(
                text("""SELECT count(DISTINCT p.plan_id) FROM sigat.planificacion p
          JOIN sigat.planificacion_lote pl USING(plan_id) JOIN sigat.lote l USING(lote_id)
          WHERE l.pred_id=:p AND (p.plan_estado='pendiente' OR (p.plan_estado='aceptada' AND (
            NOT EXISTS(SELECT 1 FROM sigat.planificacion h WHERE h.plan_id_origen=p.plan_id)
            OR EXISTS(SELECT 1 FROM sigat.planificacion h WHERE h.plan_id_origen=p.plan_id AND h.plan_estado='pendiente'))))"""),
                {"p": pid},
            )
            or 0
        )

    async def preview(self, pid: int) -> dict[str, Any]:
        row = await self.fila_predio(pid)
        return {
            "pred_id": pid,
            "activo": row["pred_activo"],
            "actividades_pendientes": await self.pendientes(pid),
            "revision": str(row["pred_estado_version"]),
        }

    async def estado(self, actor: Actor, pid: int, s: EstadoPredio) -> e.Predio:
        row = await self.fila_predio(pid)
        if str(row["pred_estado_version"]) != s.revision:
            raise Conflicto("El estado cambió. Actualice la finca antes de continuar.")
        if not s.activo and await self.pendientes(pid):
            raise Conflicto("La finca tiene actividades pendientes; resuélvalas antes de desactivarla.")
        await self.con.execute(
            text("""UPDATE sigat.predio SET pred_activo=:a,pred_estado_motivo=:m,
           pred_estado_version=pred_estado_version+1 WHERE pred_id=:p"""),
            {"p": pid, "a": s.activo, "m": s.motivo.strip()},
        )
        await self.repo.invalidar_paquetes(pid, "Cambio de estado de finca")
        return await self.predios.obtener(actor, pid)

    async def productor(self, actor: Actor, pid: int, s: ProductorPredio) -> e.Predio:
        await self.fila_predio(pid)
        cc = await self.usuario_rol(s.usua_id, "PRODUCTOR")
        await self.con.execute(
            text("UPDATE sigat.predio SET pers_cc=:cc,pred_estado_motivo=:m WHERE pred_id=:p"),
            {"cc": cc, "m": s.motivo, "p": pid},
        )
        await self.repo.invalidar_paquetes(pid, "Cambio de propietario")
        return await self.predios.obtener(actor, pid)

    async def publicar(self, actor: Actor, s: Publicacion) -> dict[str, Any]:
        try:
            return await self._publicar(actor, s)
        except (ValidationError, ValueError, TypeError, KeyError, DecimalException) as exc:
            raise ReglaNegocio("Revise los datos del levantamiento: " + str(exc)[:300]) from exc

    async def _publicar(self, actor: Actor, s: Publicacion) -> dict[str, Any]:
        payload = s.model_dump(mode="json")
        digest = contenido_hash(payload)
        # Serializa los reintentos antes de consultar la clave de idempotencia.
        await self.con.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k": str(s.operacion_id)}
        )
        previous = (
            (
                await self.con.execute(
                    text("SELECT * FROM sigat.publicacion_mapa WHERE operacion_id=:o"),
                    {"o": s.operacion_id},
                )
            )
            .mappings()
            .first()
        )
        if previous:
            if previous["usua_id"] != actor.usua_id or previous["contenido_hash"] != digest:
                raise Conflicto("El identificador de publicación ya se utilizó con otro contenido.")
            return dict(previous["respuesta"])
        features = s.geojson.get("features", [])
        if (
            not isinstance(features, list)
            or s.geojson.get("type") != "FeatureCollection"
            or not 1 <= len(features) <= 500
        ):
            raise ReglaNegocio("Envíe una colección GeoJSON de entre 1 y 500 elementos.")
        if any(
            not isinstance(f, dict)
            or not isinstance(f.get("properties"), dict)
            or not isinstance(f.get("geometry"), dict)
            for f in features
        ):
            raise ReglaNegocio("Cada elemento debe contener propiedades y geometría.")
        if len(json.dumps(payload)) > 5_000_000:
            raise ReglaNegocio("El levantamiento supera el límite de 5 MB.")
        if sum(contar_vertices(f["geometry"].get("coordinates")) for f in features) > 20000:
            raise ReglaNegocio("El levantamiento supera los 20.000 vértices.")
        ids = [str(f.get("id", "")) for f in features]
        if "" in ids or len(set(ids)) != len(ids):
            raise ReglaNegocio("Los elementos deben tener identificadores únicos.")
        kinds = {
            "predio": ("Polygon", "MultiPolygon"),
            "lote": ("Polygon", "MultiPolygon"),
            "trampa": ("Point",),
            "entrada": ("Point",),
            "celda": ("Polygon", "MultiPolygon"),
        }
        for f in features:
            p = f.get("properties", {})
            g = f.get("geometry", {})
            if not isinstance(p.get("name"), str) or not 1 <= len(p["name"].strip()) <= 150:
                raise ReglaNegocio("Cada elemento requiere un nombre de hasta 150 caracteres.")
            if (
                f.get("type") != "Feature"
                or p.get("kind") not in kinds
                or g.get("type") not in kinds[p["kind"]]
            ):
                raise ReglaNegocio("Hay un tipo de elemento o geometría no permitido.")
            valid = await self.con.scalar(
                text("""SELECT ST_IsValid(g) AND NOT ST_IsEmpty(g)
              AND ST_XMin(Box3D(g))>=-180 AND ST_XMax(Box3D(g))<=180
              AND ST_YMin(Box3D(g))>=-90 AND ST_YMax(Box3D(g))<=90
              FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:g),4326) g) x"""),
                {"g": json.dumps(g)},
            )
            if not valid:
                raise ReglaNegocio("Geometría inválida o coordenadas fuera de WGS84.")
        farms = [f for f in features if f["properties"]["kind"] == "predio"]
        if len(farms) != 1:
            raise ReglaNegocio("El levantamiento debe contener exactamente una finca.")
        farm = farms[0]
        p = farm["properties"]
        pid = s.pred_id
        for f in features:
            if f is farm:
                continue
            if f["properties"]["kind"] in ("lote", "celda", "entrada"):
                inside = await self.con.scalar(
                    text("""SELECT ST_Covers(ST_SetSRID(ST_GeomFromGeoJSON(:p),4326),
                   ST_SetSRID(ST_GeomFromGeoJSON(:g),4326))"""),
                    {"p": json.dumps(farm["geometry"]), "g": json.dumps(f["geometry"])},
                )
                if not inside:
                    raise ReglaNegocio("Los lotes y elementos auxiliares deben quedar dentro de la finca.")
        lotes = [f for f in features if f["properties"]["kind"] == "lote"]
        for i, a in enumerate(lotes):
            for b in lotes[i + 1 :]:
                # Un lindero compartido no es solape: exige que la intersección tenga área.
                solapan = await self.con.scalar(
                    text("""SELECT ST_Intersects(ga, gb) AND ST_Area(ST_Intersection(ga, gb)) > 0
                   FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:a),4326) ga,
                                ST_SetSRID(ST_GeomFromGeoJSON(:b),4326) gb) x"""),
                    {"a": json.dumps(a["geometry"]), "b": json.dumps(b["geometry"])},
                )
                if solapan:
                    raise ReglaNegocio(
                        f"Los lotes «{a['properties']['name']}» y «{b['properties']['name']}» se sobreponen."
                    )
        now = datetime.now(UTC)
        today = now.date()
        if pid:
            row = await self.fila_predio(pid)
            live = await self.repo.mapa_predio(pid, now, actor.usua_id)
            if s.mapa_base_revision != live["revision"]:
                raise Conflicto("El mapa cambió en el servidor. Recargue antes de publicar.")
            if p.get("serverId") != pid:
                raise ReglaNegocio("El identificador de la finca no coincide.")
        else:
            cc = await self.usuario_rol(int(p.get("producerUserId") or 0), "PRODUCTOR")
            tid = await self.tecnico(int(p.get("registrationTechnicianUserId") or 0))
            if not p.get("municipalityId"):
                raise ReglaNegocio("Seleccione el municipio de la finca.")
            area = Decimal(str(p.get("declaredAreaHa") or 0))
            if area <= 0:
                raise ReglaNegocio("El área declarada debe ser mayor que cero.")
            pid = await self.con.scalar(
                text("""INSERT INTO sigat.predio(pred_nombre,pred_codigo,muni_id,pred_area,pers_cc,
             pred_fecha_registro,pred_tecnico_registro_id) VALUES(:n,:c,:m,:a,:cc,:d,:t) RETURNING pred_id"""),
                {
                    "n": p["name"],
                    "c": p.get("code") or None,
                    "m": int(p["municipalityId"]),
                    "a": area,
                    "cc": cc,
                    "d": today,
                    "t": tid,
                },
            )
        # Los elementos existentes omitidos no se borran silenciosamente.
        supplied = {
            (f["properties"]["kind"], int(f["properties"]["serverId"]))
            for f in features
            if f["properties"].get("serverId")
        }
        if s.pred_id:
            required = {("lote", int(f["id"])) for f in live["lotes"]["features"]} | {
                ("trampa", int(f["id"])) for f in live["trampas"]["features"]
            } | {
                ("entrada", int(f["id"])) for f in live["elementos"]["features"]
            }
            if not required.issubset(supplied):
                raise ReglaNegocio(
                    "No quite elementos ya publicados sin una operación de baja auditada."
                )
        for f in features:
            if f["properties"]["kind"] == "celda" and f["properties"].get("serverId"):
                old = (
                    next(
                        (v for v in live["celdas"]["features"] if v["id"] == f["properties"]["serverId"]),
                        None,
                    )
                    if s.pred_id
                    else None
                )
                if old is None or old["geometry"] != f["geometry"]:
                    raise ReglaNegocio(
                        "Las celdas registradas son inmutables y deben pertenecer a esta finca."
                    )
        if not s.pred_id or live["predio"]["geometry"] != farm["geometry"]:
            await self.predios.poner_geometria(
                actor,
                pid,
                e.EntradaGeometria(
                    geometria=farm["geometry"], vigente_desde=now, motivo="Publicación de levantamiento"
                ),
            )
        if s.pred_id:
            await self.predios.actualizar(
                actor,
                pid,
                e.ActualizacionPredio(
                    pred_nombre=p["name"],
                    pred_codigo=p.get("code") or None,
                    pred_area=Decimal(str(p.get("declaredAreaHa") or row["pred_area"])),
                ),
            )
        mapped: dict[str, int] = {}
        for f in features:
            a = f["properties"]
            k = a["kind"]
            sid = a.get("serverId")
            if k == "predio":
                sid = pid
            elif k == "lote":
                if sid:
                    if not await self.con.scalar(
                        text("SELECT EXISTS(SELECT 1 FROM sigat.lote WHERE lote_id=:l AND pred_id=:p)"),
                        {"l": sid, "p": pid},
                    ):
                        raise ReglaNegocio("El lote indicado no pertenece a la finca.")
                    previous_geometry = next(
                        (v["geometry"] for v in live["lotes"]["features"] if v["id"] == sid), None
                    )
                    if previous_geometry != f["geometry"]:
                        await self.lotes.nueva_geometria(
                            actor,
                            sid,
                            e.EntradaGeometria(
                                geometria=f["geometry"], vigente_desde=now, motivo="Publicación de levantamiento"
                            ),
                        )
                    await self.lotes.actualizar(actor, sid, e.ActualizacionLote(lote_descripcion=a["name"]))
                else:
                    area = await self.con.scalar(
                        text("SELECT ST_Area(ST_SetSRID(ST_GeomFromGeoJSON(:g),4326)::geography)/10000"),
                        {"g": json.dumps(f["geometry"])},
                    )
                    created_lot = await self.lotes.crear(
                        actor,
                        pid,
                        e.NuevoLote(
                            lote_codigo=a.get("code") or "",
                            lote_descripcion=a["name"],
                            lote_area=area,
                            lote_fecha_registro=today,
                            geometria=e.EntradaGeometria(
                                geometria=f["geometry"], vigente_desde=now, motivo="Alta por levantamiento"
                            ),
                        ),
                    )
                    sid = created_lot.lote_id
            else:
                continue
            mapped[str(f["id"])] = sid
        # Las copias publicadas de auxiliares tienen columnas tipadas, separadas de QGIS staging.
        for f in features:
            a = f["properties"]
            k = a["kind"]
            if k in ("predio", "lote", "celda"):
                continue
            lot = mapped.get(str(a.get("lotId", "")))
            if a.get("lotId") and lot is None:
                raise ReglaNegocio("El elemento apunta a un lote que no está en el levantamiento.")
            sid = a.get("serverId")
            if k == "trampa":
                if not lot:
                    raise ReglaNegocio("Asocie cada trampa a un lote.")
                tid = await self.tecnico(int(a.get("technicianUserId") or 0))
                xy = f["geometry"]["coordinates"]
                location = e.NuevaUbicacion(
                    lote_id=lot,
                    ubic_fecha=date.fromisoformat(a.get("installedAt") or today.isoformat()),
                    tecn_id=tid,
                    vigi_id=int(a.get("vigilanceId") or 0),
                    ubic_long=Decimal(str(xy[0])).quantize(Decimal(".00001"), ROUND_HALF_UP),
                    ubic_lat=Decimal(str(xy[1])).quantize(Decimal(".00001"), ROUND_HALF_UP),
                )
                if sid:
                    old = await self.trampas.obtener(actor, sid)
                    if old.pred_id != pid:
                        raise ReglaNegocio("La trampa no pertenece a la finca.")
                    if str(a.get("code", "")) != old.tram_codigo or a.get("trapType") != old.tipo:
                        raise ReglaNegocio("El código y tipo de una trampa registrada no se pueden cambiar.")
                    if (
                        old.lote_id != lot
                        or abs(Decimal(str(old.longitud)) - location.ubic_long) > Decimal(".000005")
                        or abs(Decimal(str(old.latitud)) - location.ubic_lat) > Decimal(".000005")
                    ):
                        location.ubic_fecha = today
                        await self.trampas.reubicar(actor, sid, location)
                else:
                    typeid = await self.con.scalar(
                        text("SELECT tipt_id FROM sigat.tipo_trampa WHERE tipt_descripcion=:t"),
                        {"t": a.get("trapType")},
                    )
                    if not typeid:
                        raise ReglaNegocio("Seleccione un tipo de trampa válido.")
                    trap = await self.trampas.crear(
                        actor,
                        e.NuevaTrampa(
                            tram_codigo=a.get("code", ""),
                            tipt_id=typeid,
                            atra_id=int(a.get("attractantId") or 0),
                            ubicacion=location,
                        ),
                    )
                    sid = trap.tram_id
                state = await self.con.scalar(
                    text("SELECT esta_id FROM sigat.estado_registro WHERE esta_descripcion=:s"),
                    {"s": a.get("status") or "activo"},
                )
                if not state and a.get("status") in ("activa", "inactiva"):
                    state = await self.con.scalar(
                        text("SELECT esta_id FROM sigat.estado_registro WHERE esta_descripcion=:s"),
                        {"s": a["status"][:-1] + "o"},
                    )
                if not state:
                    raise ReglaNegocio("Seleccione un estado de trampa válido.")
                await self.trampas.actualizar(
                    actor,
                    sid,
                    e.ActualizacionTrampa(
                        atra_id=int(a.get("attractantId") or 0), esta_id=state, tecn_id_estado=tid
                    ),
                )
            elif k == "entrada":
                if sid:
                    row = await self.con.scalar(
                        text("""UPDATE sigat.entrada_predio SET lote_id=:l,entr_nombre=:n,
                    entr_codigo=:c,entr_observacion=:o,entr_tipo_acceso=:ta,
                    entr_geom=ST_SetSRID(ST_GeomFromGeoJSON(:g),4326)
                    WHERE entr_id=:i AND pred_id=:p RETURNING entr_id"""),
                        {
                            "i": sid,
                            "p": pid,
                            "l": lot,
                            "n": a["name"], "c": a.get("code") or None,
                            "o": a.get("notes") or None,
                            "ta": a.get("accessType") or None,
                            "g": json.dumps(f["geometry"]),
                        },
                    )
                    if not row:
                        raise ReglaNegocio("La entrada no pertenece a esta finca.")
                else:
                    sid = await self.con.scalar(
                        text("""INSERT INTO sigat.entrada_predio
                    (pred_id,lote_id,entr_nombre,entr_codigo,entr_observacion,entr_tipo_acceso,entr_geom)
                    VALUES(:p,:l,:n,:c,:o,:ta,ST_SetSRID(ST_GeomFromGeoJSON(:g),4326))
                    RETURNING entr_id"""),
                        {"p": pid, "l": lot, "n": a["name"], "c": a.get("code") or None,
                         "o": a.get("notes") or None, "ta": a.get("accessType") or None,
                         "g": json.dumps(f["geometry"])},
                    )
        new_cells = [
            f for f in features if f["properties"]["kind"] == "celda" and not f["properties"].get("serverId")
        ]
        if new_cells:
            if not p.get("gridResolutionM"):
                raise ReglaNegocio("Indique la resolución de la retícula en metros para guardar sus celdas.")
            if s.pred_id and live["celdas"]["features"]:
                raise ReglaNegocio(
                    "La retícula existente es inmutable; cree una nueva versión desde su módulo."
                )
            await ServicioReticula(self.repo).crear(
                actor,
                pid,
                e.NuevaReticula(
                    resolucion_m=int(p["gridResolutionM"]),
                    celdas={
                        "type": "FeatureCollection",
                        "features": [
                            {
                                **f,
                                "properties": {
                                    **f["properties"],
                                    "retc_codigo": f["properties"].get("code") or f["properties"]["name"],
                                },
                            }
                            for f in new_cells
                        ],
                    },
                ),
            )
        await self.repo.invalidar_paquetes(pid, "Publicación geográfica")
        mapa = await self.repo.mapa_predio(pid, now, actor.usua_id)
        result = {
            "pred_id": pid,
            "revision": mapa["revision"],
            "mensaje": "Levantamiento guardado en la base de datos.",
        }
        await self.con.execute(
            text("""INSERT INTO sigat.publicacion_mapa(operacion_id,usua_id,pred_id,contenido_hash,respuesta)
          VALUES(:o,:u,:p,:h,CAST(:r AS jsonb))"""),
            {"o": s.operacion_id, "u": actor.usua_id, "p": pid, "h": digest, "r": json.dumps(result)},
        )
        return result
