CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS shift_instances (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    shift_date DATE NOT NULL,
    shift_name VARCHAR(50) NOT NULL,
    jornada VARCHAR(50),

    supervisor_name VARCHAR(150),
    operator_name VARCHAR(150),

    planned_start_at TIMESTAMPTZ,
    planned_end_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    closed_at TIMESTAMPTZ,

    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    source VARCHAR(50) NOT NULL DEFAULT 'frontend',

    observations_start TEXT,
    observations_close TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_shift_status
        CHECK (status IN ('DRAFT', 'ACTIVE', 'CLOSED', 'ARCHIVED'))
);

CREATE TABLE IF NOT EXISTS production_programs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    shift_instance_id UUID NOT NULL REFERENCES shift_instances(id) ON DELETE CASCADE,

    program_name VARCHAR(150),
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',

    total_segments INTEGER NOT NULL DEFAULT 0,
    avg_lpm NUMERIC(10,2) NOT NULL DEFAULT 0,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_program_status
        CHECK (status IN ('EMPTY', 'DRAFT', 'ACTIVE', 'CLOSED')),

    CONSTRAINT uq_program_by_shift
        UNIQUE (shift_instance_id)
);

CREATE TABLE IF NOT EXISTS production_program_segments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    production_program_id UUID NOT NULL REFERENCES production_programs(id) ON DELETE CASCADE,

    segment_order INTEGER NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,

    lpm NUMERIC(10,2) NOT NULL DEFAULT 0,

    description VARCHAR(200),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_segment_order_by_program
        UNIQUE (production_program_id, segment_order)
);

CREATE TABLE IF NOT EXISTS shift_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    shift_instance_id UUID NOT NULL REFERENCES shift_instances(id) ON DELETE CASCADE,

    event_type VARCHAR(80) NOT NULL,
    event_time TIMESTAMPTZ NOT NULL DEFAULT now(),

    payload JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_shift_instances_status
    ON shift_instances(status);

CREATE INDEX IF NOT EXISTS idx_shift_instances_date
    ON shift_instances(shift_date);

CREATE INDEX IF NOT EXISTS idx_programs_shift
    ON production_programs(shift_instance_id);

CREATE INDEX IF NOT EXISTS idx_segments_program
    ON production_program_segments(production_program_id);

CREATE INDEX IF NOT EXISTS idx_shift_events_shift
    ON shift_events(shift_instance_id);