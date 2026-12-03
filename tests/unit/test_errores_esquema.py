"""A missing schema object is a server fault, not a user validation error."""

from types import SimpleNamespace

from sqlalchemy.exc import DBAPIError

from sigat_api.infra.db.errores_pg import traducir


def test_columna_ausente_no_se_informa_como_422() -> None:
    pg = SimpleNamespace(sqlstate="42703", constraint_name=None, message="pred_activo no existe")
    err = traducir(DBAPIError("SELECT ...", None, pg))  # type: ignore[arg-type]
    assert (err.estado_http, err.codigo) == (500, "ERROR_BD_INTERNO")
    assert "pred_activo" not in err.detalle


def test_restriccion_de_negocio_conserva_422() -> None:
    pg = SimpleNamespace(sqlstate="23514", constraint_name=None, message="valor inválido")
    err = traducir(DBAPIError("INSERT ...", None, pg))  # type: ignore[arg-type]
    assert (err.estado_http, err.codigo) == (422, "RESTRICCION_INCUMPLIDA")
