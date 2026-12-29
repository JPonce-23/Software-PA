-- Cada hito aporta una fila por fecha presente, incluso si ambas coinciden.
-- Solo la realización aporta superficie y monto.
CREATE OR REPLACE VIEW public.vw_dashboard_kpi AS
SELECT h.id_proyecto, extract(year FROM f.fecha)::integer AS anio, h.indicador,
       count(*) FILTER (WHERE NOT f.realizado) AS programado,
       count(*) FILTER (WHERE f.realizado) AS realizado,
       count(DISTINCT h.clave_hito) AS cantidad,
       sum(h.superficie_ha) FILTER (WHERE f.realizado) AS superficie_ha,
       sum(h.monto) FILTER (WHERE f.realizado) AS monto
FROM public.vw_hito_seguimiento h
CROSS JOIN LATERAL (VALUES (h.fecha_programada, false), (h.fecha_realizada, true)) f(fecha, realizado)
WHERE f.fecha IS NOT NULL
GROUP BY h.id_proyecto, extract(year FROM f.fecha)::integer, h.indicador;

CREATE OR REPLACE VIEW public.vw_reporte_avance_periodo AS
SELECT h.id_proyecto, h.id_entidad, h.ambito, h.tipo_cop_operativo, h.tipo_convenio,
       h.destino_superficie, extract(year FROM f.fecha)::integer AS anio,
       extract(month FROM f.fecha)::integer AS mes,
       extract(quarter FROM f.fecha)::integer AS trimestre, h.indicador,
       count(*) FILTER (WHERE NOT f.realizado) AS programado,
       count(*) FILTER (WHERE f.realizado) AS realizado,
       count(DISTINCT h.clave_hito) AS cantidad,
       sum(h.superficie_ha) FILTER (WHERE f.realizado) AS superficie_ha,
       sum(h.monto) FILTER (WHERE f.realizado) AS monto
FROM public.vw_hito_seguimiento h
CROSS JOIN LATERAL (VALUES (h.fecha_programada, false), (h.fecha_realizada, true)) f(fecha, realizado)
WHERE f.fecha IS NOT NULL
GROUP BY h.id_proyecto, h.id_entidad, h.ambito, h.tipo_cop_operativo, h.tipo_convenio,
         h.destino_superficie, extract(year FROM f.fecha), extract(month FROM f.fecha),
         extract(quarter FROM f.fecha), h.indicador;
