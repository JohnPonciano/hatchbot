ALTER TABLE bots
    ADD COLUMN shape text NOT NULL DEFAULT 'round'
        CHECK (shape IN ('round', 'square', 'flower', 'star', 'clover', 'bean'));

ALTER TABLE bots DROP CONSTRAINT bots_color_check;
ALTER TABLE bots ADD CONSTRAINT bots_color_check
    CHECK (color IN ('pearl', 'ember', 'moss', 'sky', 'violet', 'gold', 'teal', 'pink'));

-- Cada bot tem a própria conversa; bot_id nulo é a conversa geral legada.
ALTER TABLE conversations ADD COLUMN bot_id uuid REFERENCES bots ON DELETE CASCADE;
ALTER TABLE conversations DROP CONSTRAINT conversations_company_id_user_id_key;
CREATE UNIQUE INDEX conversations_owner_main ON conversations (company_id, user_id)
    WHERE bot_id IS NULL;
CREATE UNIQUE INDEX conversations_owner_bot ON conversations (company_id, user_id, bot_id)
    WHERE bot_id IS NOT NULL;
