-- Voz e jeito de falar escolhidos por pessoa, para a ZaiZai (target 'guide') e para cada bot.
CREATE TABLE voice_prefs (
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    target text NOT NULL,
    voice text NOT NULL DEFAULT '',
    style text NOT NULL DEFAULT 'natural' CHECK (style IN ('natural', 'profissional', 'calma', 'animada')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, target)
);
