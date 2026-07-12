DROP VIEW IF EXISTS vw_programas_detalle;
CREATE OR REPLACE VIEW vw_programas_detalle AS
SELECT p.id_programa,
    p.id_turno,
    t.fecha_turno,
    t.turno,
    t.jornada,
    p.orden_programa,
    pmc.producto_id AS id_producto_cepilladora,
    prod_c.nombre AS producto_cepilladora,
    prod_c.mercado AS mercado_cepilladora,
    pmc.escuadria_id AS id_escuadria_cepilladora,
    esc_c.codigo AS escuadria_cepilladora,
    pmc.potencial_lpm AS potencial_cepilladora_lpm,
    pms.producto_id AS id_producto_sorter,
    prod_s.nombre AS producto_sorter,
    prod_s.mercado AS mercado_sorter,
    pms.escuadria_id AS id_escuadria_sorter,
    esc_s.codigo AS escuadria_sorter,
    pms.potencial_lpm AS potencial_sorter_lpm,
    p.potencial_lpm,
    p.hora_inicio,
    p.hora_fin,
    p.hora_colacion,
    p.estado
   FROM programas p
     JOIN turnos t ON t.id_turno = p.id_turno
     LEFT JOIN programa_maquinas pmc ON pmc.programa_id = p.id_programa AND pmc.maquina::text = 'CEPILLADORA'::text
     LEFT JOIN productos prod_c ON prod_c.id_producto = pmc.producto_id
     LEFT JOIN escuadrias esc_c ON esc_c.id_escuadria = pmc.escuadria_id
     LEFT JOIN programa_maquinas pms ON pms.programa_id = p.id_programa AND pms.maquina::text = 'SORTER'::text
     LEFT JOIN productos prod_s ON prod_s.id_producto = pms.producto_id
     LEFT JOIN escuadrias esc_s ON esc_s.id_escuadria = pms.escuadria_id;
