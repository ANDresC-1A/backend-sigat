-- DDL de publicación geográfica aprobado para la revisión 0015p.
-- Aplicar por la ruta de migraciones verificada; no ejecutar manualmente sobre producción.
-- No modifica las tablas oficiales de predio, lote, trampa ni retícula.
SET LOCAL search_path = sigat, public;

CREATE TABLE sigat.publicacion_mapa (
  operacion_id uuid PRIMARY KEY,
  usua_id integer NOT NULL REFERENCES sigat.usuario(usua_id),
  pred_id integer NOT NULL REFERENCES sigat.predio(pred_id),
  contenido_hash char(64) NOT NULL,
  respuesta jsonb NOT NULL,
  creada_en timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE sigat.publicacion_mapa IS
  'Control técnico de idempotencia de la publicación web; la geometría vive en las tablas de dominio.';

CREATE TABLE sigat.entrada_predio (
  entr_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  pred_id integer NOT NULL REFERENCES sigat.predio(pred_id),
  lote_id integer REFERENCES sigat.lote(lote_id),
  entr_nombre varchar(150) NOT NULL CHECK (length(btrim(entr_nombre)) > 0),
  entr_codigo varchar(50),
  entr_observacion varchar(300),
  entr_tipo_acceso varchar(12) CHECK (entr_tipo_acceso IN ('peatonal', 'vehicular', 'mixto')),
  entr_geom geometry(Point, 4326) NOT NULL,
  entr_version integer NOT NULL DEFAULT 1 CHECK (entr_version > 0),
  entr_actualizado_en timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT entrada_predio_geometria_valida CHECK (
    ST_IsValid(entr_geom) AND NOT ST_IsEmpty(entr_geom)
    AND ST_X(entr_geom) BETWEEN -180 AND 180
    AND ST_Y(entr_geom) BETWEEN -90 AND 90
  )
);
CREATE INDEX ix_entrada_predio ON sigat.entrada_predio(pred_id);
CREATE INDEX ix_entrada_geom_gist ON sigat.entrada_predio USING gist(entr_geom);

CREATE FUNCTION sigat.fn_validar_entrada_predio() RETURNS trigger
LANGUAGE plpgsql SET search_path = sigat, public AS $$
DECLARE limite geometry; lote_pred integer;
BEGIN
  SELECT pred_geom INTO limite FROM predio WHERE pred_id = NEW.pred_id FOR SHARE;
  IF limite IS NULL OR NOT ST_Covers(limite, NEW.entr_geom) THEN
    RAISE EXCEPTION 'La entrada debe quedar dentro del predio delimitado'
      USING ERRCODE = '23514', CONSTRAINT = 'entrada_dentro_predio';
  END IF;
  IF NEW.lote_id IS NOT NULL THEN
    SELECT pred_id INTO lote_pred FROM lote WHERE lote_id = NEW.lote_id;
    IF lote_pred IS DISTINCT FROM NEW.pred_id THEN
      RAISE EXCEPTION 'El lote de la entrada no pertenece al predio'
        USING ERRCODE = '23514', CONSTRAINT = 'entrada_lote_predio';
    END IF;
  END IF;
  IF TG_OP = 'UPDATE' THEN
    NEW.entr_version := OLD.entr_version + 1;
  END IF;
  NEW.entr_actualizado_en := now();
  RETURN NEW;
END $$;
CREATE TRIGGER trg_validar_entrada_predio BEFORE INSERT OR UPDATE
  ON sigat.entrada_predio FOR EACH ROW EXECUTE FUNCTION sigat.fn_validar_entrada_predio();
CREATE TRIGGER trg_aud_entrada_predio AFTER INSERT OR UPDATE OR DELETE
  ON sigat.entrada_predio FOR EACH ROW EXECUTE FUNCTION sigat.fn_auditar('entr_id');

COMMENT ON TABLE sigat.entrada_predio IS
  'Entradas publicadas para consulta autorizada web/móvil. entrada.geojson del flujo QGIS permanece como insumo auxiliar y no se importa automáticamente.';
