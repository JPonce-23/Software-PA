-- El primer lote nacional se ordena por nombre normalizado y después por id.
CREATE INDEX idx_nucleo_ran_nombre_id
    ON public.nucleo_agrario (lower(btrim(nombre_nucleo)), id_nucleo)
    WHERE activo IS TRUE AND fuente_datos = 'RAN_PHINA_CATALOGO_NUCLEOS';
