-- Metas: onde a pessoa quer chegar, o número de hoje e de onde ele veio.
CREATE TABLE goals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    bot_id uuid REFERENCES bots ON DELETE SET NULL,
    -- A conferência semanal, quando há um bot e uma fonte que ele possa ler.
    routine_id uuid REFERENCES routines ON DELETE SET NULL,
    title text NOT NULL,
    unit text NOT NULL DEFAULT '',
    start_value numeric(16, 2) NOT NULL DEFAULT 0,
    target numeric(16, 2) NOT NULL,
    current_value numeric(16, 2),
    measured_at timestamptz,
    measured_by text,
    source text NOT NULL DEFAULT '',
    next_step text NOT NULL DEFAULT '',
    starts_on date NOT NULL,
    due_on date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (due_on > starts_on),
    CHECK (target <> start_value),
    CHECK ((current_value IS NULL) = (measured_at IS NULL))
);
CREATE INDEX goals_owner ON goals (company_id, user_id, due_on);
CREATE INDEX goals_routine ON goals (routine_id) WHERE routine_id IS NOT NULL;

-- Quando e sobre o que a equipe pode chamar a pessoa sem ser perguntada. Sem linha, vale o padrão.
CREATE TABLE notice_prefs (
    user_id uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    enabled boolean NOT NULL DEFAULT true,
    topics text[] NOT NULL DEFAULT '{goal,waiting,approval}'
        CHECK (topics <@ '{goal,waiting,approval,idea}'::text[]),
    late_percent integer NOT NULL DEFAULT 10 CHECK (late_percent BETWEEN 1 AND 90),
    days text NOT NULL DEFAULT 'mon-sat' CHECK (days IN ('mon-fri', 'mon-sat', 'every')),
    start_hour integer NOT NULL DEFAULT 9 CHECK (start_hour BETWEEN 0 AND 22),
    end_hour integer NOT NULL DEFAULT 18 CHECK (end_hour BETWEEN 1 AND 23),
    muted text[] NOT NULL DEFAULT '{}',
    CHECK (end_hour > start_hour)
);

CREATE TABLE notices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    sent_on date NOT NULL,
    topic text NOT NULL,
    subject text NOT NULL,
    message_id bigint REFERENCES messages ON DELETE SET NULL,
    dismissed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- O limite de um aviso por dia é do banco: dois workers não furam.
    UNIQUE (company_id, user_id, sent_on)
);
CREATE INDEX notices_subject ON notices (company_id, user_id, subject, sent_on DESC);

-- "Sempre para esta pessoa": a permissão vale para uma ferramenta e um destinatário.
ALTER TABLE approval_rules ADD COLUMN recipient text;
ALTER TABLE approval_rules DROP CONSTRAINT approval_rules_scope_check;
ALTER TABLE approval_rules DROP CONSTRAINT approval_rules_check;
ALTER TABLE approval_rules ADD CONSTRAINT approval_rules_scope_check
    CHECK (scope IN ('conversation', 'bot', 'recipient'));
ALTER TABLE approval_rules ADD CONSTRAINT approval_rules_check
    CHECK ((scope = 'conversation') = (conversation_id IS NOT NULL)
       AND (scope = 'recipient') = (recipient IS NOT NULL));
CREATE UNIQUE INDEX approval_rules_recipient ON approval_rules
    (company_id, user_id, bot_id, server_key, tool, recipient)
    WHERE scope = 'recipient';
