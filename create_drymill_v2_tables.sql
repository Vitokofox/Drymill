-- ============================================================
-- DRYMILL 2.0
-- Modelo nuevo PostgreSQL para configuración, turnos, programas,
-- PLC, lugs, piezas, lotes y velocidad de línea.
--
-- Criterio de diseño:
-- 1. Sin prefijos en los nombres de tablas.
-- 2. Los programas pertenecen a un turno.
-- 3. El programa es el tramo real de cálculo de indicadores.
-- 4. Los datos de PLC se guardan separados de las piezas TISA/Mongo.
-- 5. Los datos de buzón, grado, lote y pieza vienen desde TISA/Mongo,
--    por lo tanto no se administran como configuración editable.
-- ============================================================

BEGIN;

-- ============================================================
-- Extensiones requeridas
-- ============================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ============================================================
-- Función general para actualizar updated_at automáticamente
-- ============================================================

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;


-- ============================================================
-- TABLAS DE CONFIGURACIÓN
-- Estas tablas alimentan los box desplegables del frontend.
-- ============================================================

-- ============================================================
-- Supervisores
-- ============================================================

CREATE TABLE IF NOT EXISTS supervisores (
    id_supervisor UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    nombre VARCHAR(150) NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_supervisores_nombre
        UNIQUE (nombre)
);

DROP TRIGGER IF EXISTS trg_supervisores_updated_at ON supervisores;

CREATE TRIGGER trg_supervisores_updated_at
BEFORE UPDATE ON supervisores
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- Operadores
-- ============================================================

CREATE TABLE IF NOT EXISTS operadores (
    id_operador UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    nombre VARCHAR(150) NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_operadores_nombre
        UNIQUE (nombre)
);

DROP TRIGGER IF EXISTS trg_operadores_updated_at ON operadores;

CREATE TRIGGER trg_operadores_updated_at
BEFORE UPDATE ON operadores
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- Productos
-- El mercado queda como atributo del producto.
-- Ejemplos:
-- nombre = RIP, mercado = NACIONAL, linea = CEPILLADORA
-- nombre = CHINA, mercado = CHINA, linea = SORTER
-- ============================================================

CREATE TABLE IF NOT EXISTS productos (
    id_producto UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    nombre VARCHAR(100) NOT NULL,
    mercado VARCHAR(100) NOT NULL,

    linea VARCHAR(30) NOT NULL,

    activo BOOLEAN NOT NULL DEFAULT true,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_productos_linea
        CHECK (linea IN ('CEPILLADORA', 'SORTER', 'AMBAS')),

    CONSTRAINT uq_productos_nombre_mercado_linea
        UNIQUE (nombre, mercado, linea)
);

CREATE INDEX IF NOT EXISTS idx_productos_linea
ON productos(linea);

CREATE INDEX IF NOT EXISTS idx_productos_activo
ON productos(activo);

DROP TRIGGER IF EXISTS trg_productos_updated_at ON productos;

CREATE TRIGGER trg_productos_updated_at
BEFORE UPDATE ON productos
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- Escuadrías
-- El potencial_lpm queda asociado a la escuadría.
-- El programa copia este valor al momento de crearse para conservar
-- el histórico aunque después se modifique la configuración.
-- ============================================================

CREATE TABLE IF NOT EXISTS escuadrias (
    id_escuadria UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    codigo VARCHAR(50) NOT NULL,          -- Ejemplo: 20x99, 38x150
    espesor_mm NUMERIC(10,2),
    ancho_mm NUMERIC(10,2),

    potencial_lpm NUMERIC(10,2) NOT NULL DEFAULT 0,

    activo BOOLEAN NOT NULL DEFAULT true,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_escuadrias_codigo
        UNIQUE (codigo),

    CONSTRAINT chk_escuadrias_potencial
        CHECK (potencial_lpm >= 0),

    CONSTRAINT chk_escuadrias_espesor
        CHECK (espesor_mm IS NULL OR espesor_mm > 0),

    CONSTRAINT chk_escuadrias_ancho
        CHECK (ancho_mm IS NULL OR ancho_mm > 0)
);

CREATE INDEX IF NOT EXISTS idx_escuadrias_activo
ON escuadrias(activo);

DROP TRIGGER IF EXISTS trg_escuadrias_updated_at ON escuadrias;

CREATE TRIGGER trg_escuadrias_updated_at
BEFORE UPDATE ON escuadrias
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- TABLAS OPERATIVAS
-- ============================================================

-- ============================================================
-- Turnos
-- Es la entrada principal del sistema.
-- Dentro de cada turno viven los programas de producción.
-- ============================================================

CREATE TABLE IF NOT EXISTS turnos (
    id_turno UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    fecha_turno DATE NOT NULL,

    turno VARCHAR(2) NOT NULL,       -- T1 o T2
    jornada VARCHAR(10) NOT NULL,    -- DIA o NOCHE

    id_supervisor UUID REFERENCES supervisores(id_supervisor),
    id_operador UUID REFERENCES operadores(id_operador),

    hora_inicio TIMESTAMPTZ NOT NULL,
    hora_fin TIMESTAMPTZ NOT NULL,

    hora_colacion TIME,

    estado VARCHAR(20) NOT NULL DEFAULT 'BORRADOR',

    observaciones TEXT,

    creado_por VARCHAR(150),
    actualizado_por VARCHAR(150),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_turnos_turno
        CHECK (turno IN ('T1', 'T2')),

    CONSTRAINT chk_turnos_jornada
        CHECK (jornada IN ('DIA', 'NOCHE')),

    CONSTRAINT chk_turnos_estado
        CHECK (estado IN ('BORRADOR', 'ACTIVO', 'CERRADO', 'ARCHIVADO')),

    CONSTRAINT chk_turnos_horas
        CHECK (hora_fin > hora_inicio),

    CONSTRAINT uq_turnos_fecha_turno
        UNIQUE (fecha_turno, turno)
);

CREATE INDEX IF NOT EXISTS idx_turnos_fecha
ON turnos(fecha_turno);

CREATE INDEX IF NOT EXISTS idx_turnos_estado
ON turnos(estado);

CREATE INDEX IF NOT EXISTS idx_turnos_supervisor
ON turnos(id_supervisor);

CREATE INDEX IF NOT EXISTS idx_turnos_operador
ON turnos(id_operador);

DROP TRIGGER IF EXISTS trg_turnos_updated_at ON turnos;

CREATE TRIGGER trg_turnos_updated_at
BEFORE UPDATE ON turnos
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- Programas
-- Cada programa pertenece a un turno.
-- El programa representa el tramo operativo real para calcular KPIs.
-- No existe tabla de tramos separada.
-- ============================================================

CREATE TABLE IF NOT EXISTS programas (
    id_programa UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    id_turno UUID NOT NULL REFERENCES turnos(id_turno) ON DELETE CASCADE,

    orden_programa INTEGER NOT NULL,

    tipo VARCHAR(20) NOT NULL, -- UNICO o MIX

    id_producto_cepilladora UUID REFERENCES productos(id_producto),
    id_producto_sorter UUID REFERENCES productos(id_producto),

    id_escuadria_cepilladora UUID REFERENCES escuadrias(id_escuadria),
    id_escuadria_sorter UUID REFERENCES escuadrias(id_escuadria),

    mix_cepilladora_pct NUMERIC(5,2),
    mix_sorter_pct NUMERIC(5,2),

    -- Potencial calculado al crear el programa.
    -- Se conserva como dato histórico del programa.
    potencial_lpm NUMERIC(10,2) NOT NULL DEFAULT 0,

    hora_inicio TIMESTAMPTZ NOT NULL,
    hora_fin TIMESTAMPTZ,
    
    hora_colacion TIME,

    estado VARCHAR(20) NOT NULL DEFAULT 'BORRADOR',

    observaciones TEXT,

    creado_por VARCHAR(150),
    actualizado_por VARCHAR(150),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_programas_tipo
        CHECK (tipo IN ('UNICO', 'MIX')),

    CONSTRAINT chk_programas_estado
        CHECK (estado IN ('BORRADOR', 'ACTIVO', 'CERRADO', 'ANULADO')),

    CONSTRAINT chk_programas_potencial
        CHECK (potencial_lpm >= 0),

    CONSTRAINT chk_programas_orden
        CHECK (orden_programa > 0),

    CONSTRAINT chk_programas_mix_cepilladora
        CHECK (mix_cepilladora_pct IS NULL OR mix_cepilladora_pct BETWEEN 0 AND 100),

    CONSTRAINT chk_programas_mix_sorter
        CHECK (mix_sorter_pct IS NULL OR mix_sorter_pct BETWEEN 0 AND 100),

    CONSTRAINT chk_programas_horas
        CHECK (hora_fin IS NULL OR hora_fin >= hora_inicio),

    CONSTRAINT uq_programas_orden
        UNIQUE (id_turno, orden_programa)
);

CREATE INDEX IF NOT EXISTS idx_programas_turno
ON programas(id_turno);

CREATE INDEX IF NOT EXISTS idx_programas_estado
ON programas(estado);

CREATE INDEX IF NOT EXISTS idx_programas_hora_inicio
ON programas(hora_inicio);

CREATE INDEX IF NOT EXISTS idx_programas_hora_fin
ON programas(hora_fin);

DROP TRIGGER IF EXISTS trg_programas_updated_at ON programas;

CREATE TRIGGER trg_programas_updated_at
BEFORE UPDATE ON programas
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- PLC Muestras
-- Guarda lecturas crudas o semiprocesadas del PLC.
-- Esta tabla es la base para recalcular velocidad real, detectar
-- lugs llenos/vacíos y mejorar la confiabilidad del dato.
-- ============================================================

CREATE TABLE IF NOT EXISTS plc_muestras (
    id_muestra UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    id_turno UUID REFERENCES turnos(id_turno) ON DELETE SET NULL,
    id_programa UUID REFERENCES programas(id_programa) ON DELETE SET NULL,

    fecha_hora TIMESTAMPTZ NOT NULL DEFAULT now(),

    source_system VARCHAR(50) NOT NULL DEFAULT 'PLC',
    maquina VARCHAR(100) NOT NULL DEFAULT 'LUG_LOADER',
    tag_origen VARCHAR(150),

    -- Contadores acumulados recibidos desde PLC.
    contador_lugs_total BIGINT,
    contador_lugs_llenos_total BIGINT,
    contador_lugs_vacios_total BIGINT,
    contador_piezas_total BIGINT,

    -- Diferenciales calculados contra la lectura anterior.
    delta_lugs_total INTEGER NOT NULL DEFAULT 0,
    delta_lugs_llenos INTEGER NOT NULL DEFAULT 0,
    delta_lugs_vacios INTEGER NOT NULL DEFAULT 0,
    delta_piezas INTEGER NOT NULL DEFAULT 0,

    -- Estados útiles para validar la lectura.
    lug_ocupado BOOLEAN,
    lug_vacio BOOLEAN,
    sensor_presencia_pieza BOOLEAN,

    linea_corriendo BOOLEAN,
    linea_detenida BOOLEAN,

    -- Datos calculados o recibidos que ayudan a graficar en vivo.
    velocidad_instantanea_lpm NUMERIC(10,2),
    velocidad_linea_m_min NUMERIC(10,2),

    segundos_desde_muestra_anterior NUMERIC(10,3),

    -- Calidad del dato para filtrar rampas, detenciones o lecturas erróneas.
    calidad_muestra VARCHAR(20) NOT NULL DEFAULT 'VALIDA',
    motivo_descarte VARCHAR(200),

    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_plc_muestras_calidad
        CHECK (calidad_muestra IN ('VALIDA', 'SOSPECHOSA', 'DESCARTADA')),

    CONSTRAINT chk_plc_muestras_deltas
        CHECK (
            delta_lugs_total >= 0
            AND delta_lugs_llenos >= 0
            AND delta_lugs_vacios >= 0
            AND delta_piezas >= 0
        ),

    CONSTRAINT chk_plc_muestras_velocidad
        CHECK (velocidad_instantanea_lpm IS NULL OR velocidad_instantanea_lpm >= 0)
);

CREATE INDEX IF NOT EXISTS idx_plc_muestras_turno
ON plc_muestras(id_turno);

CREATE INDEX IF NOT EXISTS idx_plc_muestras_programa
ON plc_muestras(id_programa);

CREATE INDEX IF NOT EXISTS idx_plc_muestras_fecha
ON plc_muestras(fecha_hora);

CREATE INDEX IF NOT EXISTS idx_plc_muestras_calidad
ON plc_muestras(calidad_muestra);


-- ============================================================
-- Lugs
-- Guarda cada lug validado como evento operacional.
-- No reemplaza a plc_muestras; es el resultado limpio del PLC.
-- ============================================================

CREATE TABLE IF NOT EXISTS lugs (
    id_lug UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    id_programa UUID NOT NULL REFERENCES programas(id_programa) ON DELETE CASCADE,
    id_muestra UUID REFERENCES plc_muestras(id_muestra) ON DELETE SET NULL,

    fecha_hora TIMESTAMPTZ NOT NULL DEFAULT now(),

    numero_lug BIGINT,

    ocupado BOOLEAN NOT NULL DEFAULT true,
    cuenta_como_pieza BOOLEAN NOT NULL DEFAULT true,

    estado VARCHAR(20) NOT NULL DEFAULT 'VALIDADO',

    source_system VARCHAR(50) NOT NULL DEFAULT 'PLC',

    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_lugs_estado
        CHECK (estado IN ('REGISTRADO', 'VALIDADO', 'DESCARTADO'))
);

CREATE INDEX IF NOT EXISTS idx_lugs_programa
ON lugs(id_programa);

CREATE INDEX IF NOT EXISTS idx_lugs_muestra
ON lugs(id_muestra);

CREATE INDEX IF NOT EXISTS idx_lugs_fecha
ON lugs(fecha_hora);

CREATE INDEX IF NOT EXISTS idx_lugs_estado
ON lugs(estado);

CREATE UNIQUE INDEX IF NOT EXISTS uq_lugs_programa_numero_lug
ON lugs(id_programa, numero_lug)
WHERE numero_lug IS NOT NULL;


-- ============================================================
-- Lotes
-- Datos recibidos desde TISA/Mongo.
-- El lote pertenece a un programa y al turno que lo evacua.
-- Buzón, producto, mercado, escuadría y grado se guardan como texto
-- operacional porque no son configurados manualmente por el operador.
-- ============================================================

CREATE TABLE IF NOT EXISTS lotes (
    id_lote UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    id_programa UUID NOT NULL REFERENCES programas(id_programa) ON DELETE CASCADE,
    id_turno_evacuacion UUID REFERENCES turnos(id_turno) ON DELETE SET NULL,

    fecha_creacion TIMESTAMPTZ NOT NULL,
    fecha_evacuacion TIMESTAMPTZ,

    buzon VARCHAR(50),

    producto VARCHAR(100),
    mercado VARCHAR(100),
    escuadria VARCHAR(100),
    grado VARCHAR(100),

    volumen_m3 NUMERIC(12,4) NOT NULL DEFAULT 0,
    cantidad_piezas INTEGER NOT NULL DEFAULT 0,

    estado VARCHAR(20) NOT NULL DEFAULT 'EN_BUZON',

    source_system VARCHAR(50) NOT NULL DEFAULT 'TISA_MONGO',
    source_lote_id VARCHAR(150),

    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_lotes_estado
        CHECK (estado IN ('EN_BUZON', 'EVACUADO', 'ANULADO')),

    CONSTRAINT chk_lotes_volumen
        CHECK (volumen_m3 >= 0),

    CONSTRAINT chk_lotes_cantidad
        CHECK (cantidad_piezas >= 0),

    CONSTRAINT chk_lotes_fechas
        CHECK (fecha_evacuacion IS NULL OR fecha_evacuacion >= fecha_creacion)
);

CREATE INDEX IF NOT EXISTS idx_lotes_programa
ON lotes(id_programa);

CREATE INDEX IF NOT EXISTS idx_lotes_turno_evacuacion
ON lotes(id_turno_evacuacion);

CREATE INDEX IF NOT EXISTS idx_lotes_fecha_creacion
ON lotes(fecha_creacion);

CREATE INDEX IF NOT EXISTS idx_lotes_fecha_evacuacion
ON lotes(fecha_evacuacion);

CREATE INDEX IF NOT EXISTS idx_lotes_buzon
ON lotes(buzon);

CREATE INDEX IF NOT EXISTS idx_lotes_estado
ON lotes(estado);

CREATE UNIQUE INDEX IF NOT EXISTS uq_lotes_origen
ON lotes(source_system, source_lote_id)
WHERE source_lote_id IS NOT NULL;

DROP TRIGGER IF EXISTS trg_lotes_updated_at ON lotes;

CREATE TRIGGER trg_lotes_updated_at
BEFORE UPDATE ON lotes
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- Piezas
-- Datos finos recibidos desde TISA/Mongo.
-- Cada pieza pertenece a un solo programa.
-- Opcionalmente se asocia a un lug y a un lote.
-- ============================================================

CREATE TABLE IF NOT EXISTS piezas (
    id_pieza UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    id_programa UUID NOT NULL REFERENCES programas(id_programa) ON DELETE CASCADE,

    id_lug UUID REFERENCES lugs(id_lug) ON DELETE SET NULL,
    id_lote UUID REFERENCES lotes(id_lote) ON DELETE SET NULL,

    fecha_hora TIMESTAMPTZ NOT NULL,

    source_system VARCHAR(50) NOT NULL DEFAULT 'TISA_MONGO',
    source_piece_id VARCHAR(150),

    linea VARCHAR(50),

    buzon VARCHAR(50),
    producto VARCHAR(100),
    mercado VARCHAR(100),
    escuadria VARCHAR(100),
    grado VARCHAR(100),

    espesor_mm NUMERIC(10,2),
    ancho_mm NUMERIC(10,2),
    largo_mm NUMERIC(10,2),

    volumen_m3 NUMERIC(12,6),

    -- Datos para reportes de pérdida, rechazo o piezas quebradas.
    es_quebrada BOOLEAN NOT NULL DEFAULT false,
    es_rechazo BOOLEAN NOT NULL DEFAULT false,
    motivo_rechazo VARCHAR(150),

    borde_cercano_mm NUMERIC(10,2),
    borde_lejano_mm NUMERIC(10,2),
    volumen_perdida_m3 NUMERIC(12,6),

    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_piezas_volumen
        CHECK (volumen_m3 IS NULL OR volumen_m3 >= 0),

    CONSTRAINT chk_piezas_volumen_perdida
        CHECK (volumen_perdida_m3 IS NULL OR volumen_perdida_m3 >= 0),

    CONSTRAINT chk_piezas_dimensiones
        CHECK (
            (espesor_mm IS NULL OR espesor_mm > 0)
            AND (ancho_mm IS NULL OR ancho_mm > 0)
            AND (largo_mm IS NULL OR largo_mm > 0)
        )
);

CREATE INDEX IF NOT EXISTS idx_piezas_programa
ON piezas(id_programa);

CREATE INDEX IF NOT EXISTS idx_piezas_lug
ON piezas(id_lug);

CREATE INDEX IF NOT EXISTS idx_piezas_lote
ON piezas(id_lote);

CREATE INDEX IF NOT EXISTS idx_piezas_fecha
ON piezas(fecha_hora);

CREATE INDEX IF NOT EXISTS idx_piezas_buzon
ON piezas(buzon);

CREATE INDEX IF NOT EXISTS idx_piezas_producto
ON piezas(producto);

CREATE INDEX IF NOT EXISTS idx_piezas_escuadria
ON piezas(escuadria);

CREATE INDEX IF NOT EXISTS idx_piezas_grado
ON piezas(grado);

CREATE INDEX IF NOT EXISTS idx_piezas_quebrada
ON piezas(es_quebrada);

CREATE UNIQUE INDEX IF NOT EXISTS uq_piezas_origen
ON piezas(source_system, source_piece_id)
WHERE source_piece_id IS NOT NULL;


-- ============================================================
-- Velocidad por programa
-- Tabla resumida para alimentar gráficos del frontend.
-- Se calcula desde plc_muestras, lugs y piezas.
-- Permite buckets de 1, 10, 30 y 60 minutos.
-- ============================================================

CREATE TABLE IF NOT EXISTS velocidad_programa (
    id_velocidad UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    id_turno UUID NOT NULL REFERENCES turnos(id_turno) ON DELETE CASCADE,
    id_programa UUID NOT NULL REFERENCES programas(id_programa) ON DELETE CASCADE,

    bucket_minutos INTEGER NOT NULL,

    fecha_inicio TIMESTAMPTZ NOT NULL,
    fecha_fin TIMESTAMPTZ NOT NULL,

    lugs_total INTEGER NOT NULL DEFAULT 0,
    lugs_llenos INTEGER NOT NULL DEFAULT 0,
    lugs_vacios INTEGER NOT NULL DEFAULT 0,
    lugs_validos INTEGER NOT NULL DEFAULT 0,

    piezas_detectadas INTEGER NOT NULL DEFAULT 0,

    velocidad_real_lpm NUMERIC(10,2) NOT NULL DEFAULT 0,
    potencial_lpm NUMERIC(10,2) NOT NULL DEFAULT 0,
    cumplimiento_pct NUMERIC(10,2) NOT NULL DEFAULT 0,

    segundos_operando INTEGER NOT NULL DEFAULT 0,
    segundos_detenido INTEGER NOT NULL DEFAULT 0,

    calidad_calculo VARCHAR(20) NOT NULL DEFAULT 'VALIDO',

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_velocidad_bucket
        CHECK (bucket_minutos IN (1, 10, 30, 60)),

    CONSTRAINT chk_velocidad_fechas
        CHECK (fecha_fin > fecha_inicio),

    CONSTRAINT chk_velocidad_contadores
        CHECK (
            lugs_total >= 0
            AND lugs_llenos >= 0
            AND lugs_vacios >= 0
            AND lugs_validos >= 0
            AND piezas_detectadas >= 0
            AND segundos_operando >= 0
            AND segundos_detenido >= 0
        ),

    CONSTRAINT chk_velocidad_lpm
        CHECK (velocidad_real_lpm >= 0 AND potencial_lpm >= 0),

    CONSTRAINT chk_velocidad_calidad
        CHECK (calidad_calculo IN ('VALIDO', 'PARCIAL', 'DESCARTADO')),

    CONSTRAINT uq_velocidad_programa_bucket
        UNIQUE (id_programa, bucket_minutos, fecha_inicio, fecha_fin)
);

CREATE INDEX IF NOT EXISTS idx_velocidad_turno
ON velocidad_programa(id_turno);

CREATE INDEX IF NOT EXISTS idx_velocidad_programa
ON velocidad_programa(id_programa);

CREATE INDEX IF NOT EXISTS idx_velocidad_bucket
ON velocidad_programa(bucket_minutos);

CREATE INDEX IF NOT EXISTS idx_velocidad_fechas
ON velocidad_programa(fecha_inicio, fecha_fin);


-- ============================================================
-- Vista útil para frontend: programas con datos legibles
-- ============================================================

CREATE OR REPLACE VIEW vw_programas_detalle AS
SELECT
    p.id_programa,
    p.id_turno,
    t.fecha_turno,
    t.turno,
    t.jornada,
    p.orden_programa,
    p.tipo,

    pc.nombre AS producto_cepilladora,
    pc.mercado AS mercado_cepilladora,
    ps.nombre AS producto_sorter,
    ps.mercado AS mercado_sorter,

    ec.codigo AS escuadria_cepilladora,
    es.codigo AS escuadria_sorter,

    p.mix_cepilladora_pct,
    p.mix_sorter_pct,
    p.potencial_lpm,
    p.hora_inicio,
    p.hora_fin,
    p.hora_colacion,
    p.estado
FROM programas p
INNER JOIN turnos t
    ON t.id_turno = p.id_turno
LEFT JOIN productos pc
    ON pc.id_producto = p.id_producto_cepilladora
LEFT JOIN productos ps
    ON ps.id_producto = p.id_producto_sorter
LEFT JOIN escuadrias ec
    ON ec.id_escuadria = p.id_escuadria_cepilladora
LEFT JOIN escuadrias es
    ON es.id_escuadria = p.id_escuadria_sorter;


-- ============================================================
-- Vista útil para frontend: velocidad con contexto de programa
-- ============================================================

CREATE OR REPLACE VIEW vw_velocidad_programa_detalle AS
SELECT
    v.id_velocidad,
    v.id_turno,
    v.id_programa,
    t.fecha_turno,
    t.turno,
    t.jornada,
    p.orden_programa,
    p.tipo,
    v.bucket_minutos,
    v.fecha_inicio,
    v.fecha_fin,
    v.lugs_total,
    v.lugs_llenos,
    v.lugs_vacios,
    v.lugs_validos,
    v.piezas_detectadas,
    v.velocidad_real_lpm,
    v.potencial_lpm,
    v.cumplimiento_pct,
    v.segundos_operando,
    v.segundos_detenido,
    v.calidad_calculo
FROM velocidad_programa v
INNER JOIN turnos t
    ON t.id_turno = v.id_turno
INNER JOIN programas p
    ON p.id_programa = v.id_programa;


-- ============================================================
-- Consultas de validación rápida
-- Se dejan comentadas para ejecutar manualmente si se requiere.
-- ============================================================

-- SELECT table_name
-- FROM information_schema.tables
-- WHERE table_schema = 'public'
--   AND table_name IN (
--       'supervisores',
--       'operadores',
--       'productos',
--       'escuadrias',
--       'turnos',
--       'programas',
--       'plc_muestras',
--       'lugs',
--       'piezas',
--       'lotes',
--       'velocidad_programa'
--   )
-- ORDER BY table_name;

-- SELECT * FROM vw_programas_detalle ORDER BY fecha_turno DESC, turno, orden_programa;

-- SELECT * FROM vw_velocidad_programa_detalle ORDER BY fecha_inicio DESC;

COMMIT;
