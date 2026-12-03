"""Evita reintroducir el DDL geográfico descartado en una instalación nueva."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[2]


def test_migraciones_geograficas_tienen_una_cabeza_y_un_solo_ddl() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    scripts = ScriptDirectory.from_config(cfg)
    assert scripts.get_heads() == ["0017"]
    reserva = scripts.get_revision("0015")
    publicacion = scripts.get_revision("0015p")
    conciliacion = scripts.get_revision("0016")
    assert reserva.down_revision == "0014"
    assert publicacion.down_revision == "0014"
    assert set(conciliacion.down_revision) == {"0015", "0015p"}
    assert scripts.get_revision("0017").down_revision == "0016"
    instalador = (ROOT / "bd/sql/00_instalar_todo.sql").read_text(encoding="utf-8")
    assert "\\ir 25_publicacion_mapa_segura.sql" in instalador
    assert "\\ir 24_geografia_web.sql" not in instalador
    assert not (ROOT / "bd/sql/24_geografia_web.sql").exists()
