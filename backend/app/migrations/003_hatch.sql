ALTER TABLE bots
    ADD COLUMN tone text NOT NULL DEFAULT 'friendly'
        CHECK (tone IN ('direct', 'friendly', 'formal', 'playful')),
    ADD COLUMN color text NOT NULL DEFAULT 'pearl'
        CHECK (color IN ('pearl', 'ember', 'moss', 'sky', 'violet', 'gold'));
