-- Conversión controlada de una instalación que ejecutó la 0015 geográfica antigua.
-- SOLO se invoca desde Alembic 0015p. Se ejecuta en la misma transacción que SQL 25.
-- No utiliza CASCADE y se detiene si las estructuras antiguas contienen información.
SET LOCAL search_path = sigat, public;

LOCK TABLE sigat.predio, sigat.usuario_predio, sigat.elemento_geografico,
  sigat.publicacion_geografica, sigat.lote, sigat.lote_geometria,
  sigat.ubicacion_trampa, sigat.planificacion_lote IN ACCESS EXCLUSIVE MODE;

DO $$
DECLARE
  old_function text;
BEGIN
  IF to_regclass('sigat.entrada_predio') IS NOT NULL
      OR to_regclass('sigat.publicacion_mapa') IS NOT NULL
      OR to_regclass('sigat.elemento_geografico') IS NULL
      OR to_regclass('sigat.publicacion_geografica') IS NULL
      OR (SELECT count(*) FROM information_schema.columns
          WHERE table_schema='sigat' AND table_name='predio'
            AND column_name IN ('pred_activo','pred_cartografia','pred_estado_motivo','pred_estado_version')) <> 4
      OR (SELECT count(*) FROM pg_trigger
          WHERE tgname IN ('exigir_predio_activo_lote','exigir_predio_activo_geometria',
                           'exigir_predio_activo_ubicacion','exigir_predio_activo_plan_lote',
                           'trg_aud_elemento_geografico') AND NOT tgisinternal) <> 5
      OR NOT EXISTS (SELECT 1 FROM pg_constraint
          WHERE conrelid='sigat.usuario_predio'::regclass
            AND conname='usuario_predio_vigencia_valida'
            AND pg_get_constraintdef(oid) LIKE '%usup_hasta >= usup_desde%')
  THEN
    RAISE EXCEPTION 'La 0015 antigua no coincide con el borrador conocido; requiere revisión manual.';
  END IF;

  old_function := pg_get_functiondef('sigat.fn_lotes_visibles(integer)'::regprocedure);
  -- pg_get_functiondef depende de search_path; este hash se calculó con el
  -- SET LOCAL anterior sobre la 0015 conocida de PostgreSQL 16.
  IF md5(old_function) <> 'fb617b8b9999741714d363ea3bc51e37'
      OR md5(pg_get_functiondef('sigat.fn_exigir_predio_activo()'::regprocedure))
         <> '154da9e80f7a6d5184089d3e472b219e' THEN
    RAISE EXCEPTION 'Una función de la 0015 cambió después de instalarse; requiere revisión manual.';
  END IF;

  IF (SELECT count(*) FROM sigat.elemento_geografico) <> 0
      OR (SELECT count(*) FROM sigat.publicacion_geografica) <> 0
      OR (SELECT count(*) FROM sigat.predio
          WHERE NOT pred_activo OR pred_cartografia<>'{}'::jsonb
             OR pred_estado_version<>1 OR pred_estado_motivo IS NOT NULL) <> 0
      OR (SELECT count(*) FROM sigat.usuario_predio WHERE usup_hasta=usup_desde) <> 0
  THEN
    RAISE EXCEPTION 'La 0015 antigua contiene datos o estado; no se puede convertir automáticamente.';
  END IF;
END $$;

-- Restablecer la función institucional de bd/sql/04_funciones.sql.
CREATE OR REPLACE FUNCTION sigat.fn_lotes_visibles(p_usua integer DEFAULT sigat.fn_usuario_actual())
RETURNS TABLE (lote_id integer) LANGUAGE sql STABLE SET search_path = sigat, public AS $$
  SELECT l.lote_id FROM lote l
   WHERE EXISTS (SELECT 1 FROM usuario u JOIN rol r USING (rol_id) WHERE u.usua_id = p_usua AND r.rol_codigo = 'ADMINISTRADOR')
  UNION
  SELECT l.lote_id FROM lote l
   JOIN v_acceso_predio a ON a.pred_id = l.pred_id AND a.usua_id = p_usua
   JOIN usuario u ON u.usua_id = p_usua JOIN rol r ON r.rol_id = u.rol_id
   WHERE r.rol_codigo IN ('PRODUCTOR', 'AGRONOMO_SUPERVISOR')
  UNION
  SELECT a.lote_id FROM v_asignacion_lote_tecnico a
   WHERE a.usua_id = p_usua AND a.vigente
$$;

DROP TRIGGER exigir_predio_activo_plan_lote ON sigat.planificacion_lote;
DROP TRIGGER exigir_predio_activo_ubicacion ON sigat.ubicacion_trampa;
DROP TRIGGER exigir_predio_activo_geometria ON sigat.lote_geometria;
DROP TRIGGER exigir_predio_activo_lote ON sigat.lote;
DROP FUNCTION sigat.fn_exigir_predio_activo();
DROP TABLE sigat.publicacion_geografica;
DROP TABLE sigat.elemento_geografico;
ALTER TABLE sigat.predio DROP COLUMN pred_activo, DROP COLUMN pred_cartografia,
  DROP COLUMN pred_estado_motivo, DROP COLUMN pred_estado_version;
ALTER TABLE sigat.usuario_predio DROP CONSTRAINT usuario_predio_vigencia_valida;
ALTER TABLE sigat.usuario_predio ADD CONSTRAINT usuario_predio_vigencia_valida
  CHECK (usup_hasta IS NULL OR usup_hasta > usup_desde);
