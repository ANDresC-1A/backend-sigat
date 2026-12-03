-- 0017: acceso exclusivo a la baja v9. La clave JWT se inserta por Alembic con binding.
DO $roles$
DECLARE r record;
BEGIN
  FOR r IN SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls
             FROM pg_catalog.pg_roles WHERE rolname IN ('sigat_baja_owner','sigat_baja_executor') LOOP
    IF r.rolcanlogin OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls THEN
      RAISE EXCEPTION 'Rol de baja preexistente incompatible: %', r.rolname;
    END IF;
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='sigat_baja_owner') THEN
    CREATE ROLE sigat_baja_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='sigat_baja_executor') THEN
    CREATE ROLE sigat_baja_executor NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
END $roles$;

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA sigat;
GRANT USAGE ON SCHEMA sigat TO sigat_baja_owner,sigat_baja_executor;
GRANT USAGE ON SCHEMA api TO sigat_baja_owner,sigat_baja_executor;
CREATE TABLE sigat.baja_token_config (
  id boolean PRIMARY KEY DEFAULT true CHECK (id),
  secreto bytea NOT NULL CHECK (pg_catalog.octet_length(secreto)>=32),
  emisor text NOT NULL, audiencia text NOT NULL
);
ALTER TABLE sigat.baja_token_config OWNER TO sigat_baja_owner;
REVOKE ALL ON TABLE sigat.baja_token_config FROM PUBLIC,sigat_admin,sigat_baja_executor;

-- El detector de actividad recorre las FK a estas cinco entidades.
DO $lecturas$
DECLARE r record;
BEGIN
  FOR r IN SELECT DISTINCT n.nspname,c.relname FROM pg_catalog.pg_constraint fk
     JOIN pg_catalog.pg_class c ON c.oid=fk.conrelid
     JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
     WHERE fk.contype='f' AND fk.confrelid IN
       ('sigat.usuario'::regclass,'sigat.persona'::regclass,'sigat.tecnico'::regclass,
        'sigat.administrador'::regclass,'sigat.productor'::regclass)
       AND n.nspname IN ('sigat','api') LOOP
    EXECUTE pg_catalog.format('GRANT SELECT ON TABLE %I.%I TO sigat_baja_owner',r.nspname,r.relname);
  END LOOP;
END $lecturas$;
GRANT SELECT ON TABLE sigat.usuario,sigat.persona,sigat.tecnico,sigat.administrador,
  sigat.productor,sigat.rol,sigat.estado_registro,api.sesion_refresco TO sigat_baja_owner;
GRANT DELETE ON TABLE sigat.perfil_usuario,sigat.preferencia_notificacion,
  sigat.restablecimiento_clave,sigat.notificacion,sigat.usuario_predio,
  sigat.usuario,sigat.tecnico,sigat.administrador,sigat.productor,sigat.persona TO sigat_baja_owner;
GRANT UPDATE ON TABLE sigat.usuario,sigat.usuario_predio,sigat.tecnico,sigat.productor TO sigat_baja_owner;
GRANT UPDATE (sesr_revocado_en) ON TABLE api.sesion_refresco TO sigat_baja_owner;
GRANT SELECT ON TABLE sigat.usuario,sigat.rol,sigat.estado_registro,api.sesion_refresco TO sigat_baja_executor;

-- Los helpers heredados son invoker y reciben el rol limitado de la función nueva.
ALTER FUNCTION sigat.fn_eliminar_usuario(integer,text) SET search_path=pg_catalog,sigat,pg_temp;
ALTER FUNCTION sigat.fn_usuario_tiene_actividad(integer) SET search_path=pg_catalog,sigat,pg_temp;
ALTER FUNCTION sigat.fn_contar_referencias(regclass,text,text[]) SET search_path=pg_catalog,sigat,pg_temp;
ALTER FUNCTION sigat.fn_exigir_administrador(integer) SET search_path=pg_catalog,sigat,pg_temp;
REVOKE ALL ON FUNCTION sigat.fn_eliminar_usuario(integer,text) FROM PUBLIC,sigat_admin;
GRANT EXECUTE ON FUNCTION sigat.fn_eliminar_usuario(integer,text) TO sigat_baja_owner;

CREATE FUNCTION sigat.fn_eliminar_usuario_autorizado(p_usua integer,p_motivo text,p_jwt text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $baja$
DECLARE
  v_partes text[]; v_cabecera jsonb; v_carga jsonb;
  v_firma bytea; v_esperada bytea; v_secreto bytea;
  v_emisor text; v_audiencia text; v_actor integer;
  v_resultado text;
BEGIN
  IF NOT pg_catalog.pg_has_role(session_user,'sigat_baja_executor','member')
     OR EXISTS (SELECT 1 FROM pg_catalog.pg_roles
                 WHERE rolname=session_user AND (rolsuper OR rolbypassrls)) THEN
    RAISE EXCEPTION 'Cuenta de baja no autorizada' USING ERRCODE='insufficient_privilege';
  END IF;
  SELECT secreto,emisor,audiencia INTO v_secreto,v_emisor,v_audiencia
    FROM sigat.baja_token_config WHERE id;
  IF v_secreto IS NULL THEN
    RAISE EXCEPTION 'Verificación de baja no configurada' USING ERRCODE='insufficient_privilege';
  END IF;
  BEGIN
    v_partes := pg_catalog.string_to_array(p_jwt,'.');
    IF pg_catalog.array_length(v_partes,1) IS DISTINCT FROM 3 THEN RAISE EXCEPTION 'JWT incompleto'; END IF;
    v_cabecera := pg_catalog.convert_from(pg_catalog.decode(
      pg_catalog.translate(v_partes[1],'-_','+/') ||
      pg_catalog.repeat('=',(4-pg_catalog.length(v_partes[1])%4)%4),'base64'),'UTF8')::jsonb;
    v_carga := pg_catalog.convert_from(pg_catalog.decode(
      pg_catalog.translate(v_partes[2],'-_','+/') ||
      pg_catalog.repeat('=',(4-pg_catalog.length(v_partes[2])%4)%4),'base64'),'UTF8')::jsonb;
    v_firma := pg_catalog.decode(pg_catalog.translate(v_partes[3],'-_','+/') ||
      pg_catalog.repeat('=',(4-pg_catalog.length(v_partes[3])%4)%4),'base64');
    v_esperada := sigat.hmac(pg_catalog.convert_to(v_partes[1]||'.'||v_partes[2],'UTF8'),v_secreto,'sha256');
    v_actor := (v_carga->>'sub')::integer;
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION 'Token de baja inválido' USING ERRCODE='insufficient_privilege';
  END;
  IF v_firma IS DISTINCT FROM v_esperada OR pg_catalog.octet_length(v_firma)<>32
     OR v_cabecera->>'alg' IS DISTINCT FROM 'HS256'
     OR v_carga->>'rol' IS DISTINCT FROM 'ADMINISTRADOR'
     OR v_carga->>'iss' IS DISTINCT FROM v_emisor
     OR v_carga->>'aud' IS DISTINCT FROM v_audiencia
     OR v_carga->>'jti' IS NULL
     OR pg_catalog.jsonb_typeof(v_carga->'exp') IS DISTINCT FROM 'number'
     OR pg_catalog.jsonb_typeof(v_carga->'iat') IS DISTINCT FROM 'number'
     OR (v_carga->>'exp')::bigint <= EXTRACT(EPOCH FROM pg_catalog.clock_timestamp())
     OR (v_carga->>'iat')::bigint > EXTRACT(EPOCH FROM pg_catalog.clock_timestamp())+60
     OR v_actor IS DISTINCT FROM sigat.fn_usuario_actual()
     OR v_actor=p_usua THEN
    RAISE EXCEPTION 'Token o actor de baja no autorizado' USING ERRCODE='insufficient_privilege';
  END IF;
  -- Un token firmado pero revocado después de emitirse tampoco autoriza.
  IF EXISTS (SELECT 1 FROM api.sesion_refresco s
              WHERE s.usua_id=v_actor
                AND s.sesr_revocado_en >=
                    pg_catalog.to_timestamp((v_carga->>'iat')::bigint) + interval '1 second'
                AND (v_carga->>'disp' IS NULL OR s.disp_id=(v_carga->>'disp')::uuid)) THEN
    RAISE EXCEPTION 'Sesión de baja revocada' USING ERRCODE='insufficient_privilege';
  END IF;
  -- La función institucional vuelve a verificar estado, rol, autoeliminación
  -- e historial; todos sus cambios y disparadores participan en esta transacción.
  v_resultado := sigat.fn_eliminar_usuario(p_usua,p_motivo);
  UPDATE api.sesion_refresco SET sesr_revocado_en=pg_catalog.clock_timestamp()
   WHERE usua_id=p_usua AND sesr_revocado_en IS NULL AND sesr_usado_en IS NULL;
  RETURN v_resultado;
END $baja$;
ALTER FUNCTION sigat.fn_eliminar_usuario_autorizado(integer,text,text) OWNER TO sigat_baja_owner;
REVOKE ALL ON FUNCTION sigat.fn_eliminar_usuario_autorizado(integer,text,text) FROM PUBLIC,sigat_admin;
GRANT EXECUTE ON FUNCTION sigat.fn_eliminar_usuario_autorizado(integer,text,text) TO sigat_baja_executor;
