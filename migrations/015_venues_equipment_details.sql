-- Round 3: richer venue records for the recommender, and a useful equipment inventory. Additive only.

-- Venues: where, for whom, with what, when, under which rules - and where the facts come from.
ALTER TABLE venues ADD COLUMN IF NOT EXISTS building VARCHAR(100);
ALTER TABLE venues ADD COLUMN IF NOT EXISTS wheelchair_accessible BOOLEAN;
ALTER TABLE venues ADD COLUMN IF NOT EXISTS accessibility_notes TEXT;
ALTER TABLE venues ADD COLUMN IF NOT EXISTS equipment TEXT;                 -- audio-visual / technical equipment, comma separated
ALTER TABLE venues ADD COLUMN IF NOT EXISTS event_types TEXT;               -- e.g. 'seminar, conference, lecture', comma separated
ALTER TABLE venues ADD COLUMN IF NOT EXISTS restrictions TEXT;
ALTER TABLE venues ADD COLUMN IF NOT EXISTS open_from TIME;
ALTER TABLE venues ADD COLUMN IF NOT EXISTS open_until TIME;
ALTER TABLE venues ADD COLUMN IF NOT EXISTS data_source VARCHAR(10) CHECK (data_source IN ('official', 'seed', 'synthetic', 'admin'));
ALTER TABLE venues ADD COLUMN IF NOT EXISTS source_ref TEXT;                -- which facts are official and where they were found
ALTER TABLE venues DROP CONSTRAINT IF EXISTS venues_open_hours_check;
ALTER TABLE venues ADD CONSTRAINT venues_open_hours_check CHECK (open_from IS NULL OR open_until IS NULL OR open_from < open_until);
UPDATE venues SET data_source = 'seed' WHERE data_source IS NULL;          -- rows created by seed_db.py (team data)

-- Equipment: model, how many units an asset (kit/pack) holds, a description, and provenance.
ALTER TABLE lab_equipment ADD COLUMN IF NOT EXISTS model VARCHAR(120);
ALTER TABLE lab_equipment ADD COLUMN IF NOT EXISTS quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity BETWEEN 1 AND 10000);
ALTER TABLE lab_equipment ADD COLUMN IF NOT EXISTS unit VARCHAR(20) NOT NULL DEFAULT 'unit';
ALTER TABLE lab_equipment ADD COLUMN IF NOT EXISTS description TEXT;
ALTER TABLE lab_equipment ADD COLUMN IF NOT EXISTS data_source VARCHAR(10) CHECK (data_source IN ('official', 'seed', 'synthetic', 'admin'));
UPDATE lab_equipment SET data_source = 'seed' WHERE data_source IS NULL;
ALTER TABLE lab_equipment DROP CONSTRAINT IF EXISTS lab_equipment_status_check;
ALTER TABLE lab_equipment ADD CONSTRAINT lab_equipment_status_check CHECK (status IN ('available', 'in_custody', 'under_repair', 'retired'));
CREATE INDEX IF NOT EXISTS idx_lab_equipment_lab ON lab_equipment (lab);
CREATE INDEX IF NOT EXISTS idx_lab_equipment_category ON lab_equipment (category);
