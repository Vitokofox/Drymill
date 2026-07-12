BEGIN;

-- ============================================================
-- Supervisores
-- Datos utilizados para desplegable del formulario de turnos
-- ============================================================

INSERT INTO supervisores (nombre, activo)
VALUES
('Supervisor Turno 1', true),
('Supervisor Turno 2', true)
ON CONFLICT (nombre) DO NOTHING;


-- ============================================================
-- Operadores
-- Datos utilizados para desplegable del formulario de turnos
-- ============================================================

INSERT INTO operadores (nombre, activo)
VALUES
('Operador Turno 1', true),
('Operador Turno 2', true)
ON CONFLICT (nombre) DO NOTHING;


-- ============================================================
-- Productos
-- El mercado queda como atributo del producto
-- ============================================================

INSERT INTO productos (nombre, mercado, linea, activo)
VALUES
('RIP', 'NACIONAL', 'CEPILLADORA', true),
('CHINA', 'CHINA', 'SORTER', true),
('EXPORTACION', 'EXPORTACION', 'SORTER', true),
('NACIONAL', 'NACIONAL', 'SORTER', true)
ON CONFLICT (nombre, mercado, linea) DO NOTHING;


-- ============================================================
-- Escuadrías
-- El potencial_lpm se utiliza para calcular el potencial del programa
-- Los valores son referenciales y deben ajustarse con el JSON real
-- ============================================================

INSERT INTO escuadrias (codigo, espesor_mm, ancho_mm, potencial_lpm, activo)
VALUES
('20x99', 20, 99, 120, true),
('38x150', 38, 150, 70, true),
('45x120', 45, 120, 80, true),
('50x150', 50, 150, 65, true)
ON CONFLICT (codigo) DO NOTHING;

COMMIT;