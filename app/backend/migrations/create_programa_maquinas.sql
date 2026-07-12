-- Migration to create programa_maquinas table
CREATE TABLE IF NOT EXISTS programa_maquinas (
    id_programa_maquina UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    programa_id UUID NOT NULL REFERENCES programas(id_programa) ON DELETE CASCADE,
    maquina VARCHAR(20) NOT NULL CHECK (maquina IN ('CEPILLADORA','SORTER')),
    escuadria_id UUID NOT NULL,
    producto_id UUID NOT NULL,
    potencial_lpm FLOAT NOT NULL,
    porcentaje_aporte NUMERIC(5,2) NOT NULL,
    activo BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT now()
);

-- Indexes for faster lookup
CREATE INDEX IF NOT EXISTS idx_programa_maquinas_programa ON programa_maquinas(programa_id);
CREATE INDEX IF NOT EXISTS idx_programa_maquinas_maquina ON programa_maquinas(maquina);
