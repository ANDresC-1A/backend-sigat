-- Reversión transaccional de 0017. No borra datos de negocio ni roles globales.
DROP FUNCTION sigat.fn_eliminar_usuario_autorizado(integer,text,text);
DROP TABLE sigat.baja_token_config;
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA sigat,api
  FROM sigat_baja_owner,sigat_baja_executor;
REVOKE USAGE ON SCHEMA sigat,api FROM sigat_baja_owner,sigat_baja_executor;
REVOKE EXECUTE ON FUNCTION sigat.fn_eliminar_usuario(integer,text) FROM sigat_baja_owner;
GRANT EXECUTE ON FUNCTION sigat.fn_eliminar_usuario(integer,text) TO PUBLIC;
ALTER FUNCTION sigat.fn_eliminar_usuario(integer,text) SET search_path=sigat,public;
ALTER FUNCTION sigat.fn_usuario_tiene_actividad(integer) SET search_path=sigat,public;
ALTER FUNCTION sigat.fn_contar_referencias(regclass,text,text[]) SET search_path=sigat,public;
ALTER FUNCTION sigat.fn_exigir_administrador(integer) SET search_path=sigat,public;
-- pgcrypto se conserva porque otra integración de la misma base puede usarla.
-- Los roles NOLOGIN quedan sin privilegios en esta base; el DBA puede retirarlos
-- si ninguna otra base del clúster depende de ellos.
