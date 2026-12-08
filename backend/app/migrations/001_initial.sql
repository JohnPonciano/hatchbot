CREATE TABLE companies (
    id uuid PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE users (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES companies,
    email text NOT NULL UNIQUE,
    name text NOT NULL,
    password_hash text NOT NULL,
    UNIQUE (company_id, id)
);

CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users,
    expires_at timestamptz NOT NULL
);

CREATE TABLE conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, user_id),
    UNIQUE (company_id, user_id, id),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id)
);

CREATE TABLE messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX messages_history ON messages (conversation_id, id DESC);

CREATE TABLE form_leads (
    company_id uuid NOT NULL REFERENCES companies,
    lead_id text NOT NULL,
    source text NOT NULL,
    PRIMARY KEY (company_id, lead_id)
);

CREATE TABLE crm_records (
    company_id uuid NOT NULL REFERENCES companies,
    form_lead_id text NOT NULL,
    PRIMARY KEY (company_id, form_lead_id)
);

CREATE TABLE tool_results (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations,
    checked_at timestamptz NOT NULL,
    missing jsonb NOT NULL CHECK (jsonb_typeof(missing) = 'array')
);

CREATE INDEX tool_results_context ON tool_results (conversation_id, checked_at DESC, id DESC);

CREATE TABLE proposals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES conversations,
    message_id bigint NOT NULL UNIQUE REFERENCES messages,
    action text NOT NULL CHECK (action = 'recheck_missing_leads'),
    run_at timestamptz NOT NULL
);

CREATE TABLE tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    proposal_id uuid NOT NULL UNIQUE REFERENCES proposals,
    run_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed', 'failed', 'cancelled')),
    error text,
    FOREIGN KEY (company_id, user_id, conversation_id)
        REFERENCES conversations (company_id, user_id, id)
);

CREATE INDEX tasks_due ON tasks (run_at, id) WHERE status = 'pending';
CREATE INDEX tasks_owner ON tasks (company_id, user_id, run_at DESC);

CREATE TABLE executions (
    task_id uuid PRIMARY KEY REFERENCES tasks,
    checked_result_id bigint UNIQUE REFERENCES tool_results,
    finished_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL CHECK (status IN ('completed', 'failed')),
    error text
);

CREATE TABLE notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid NOT NULL UNIQUE REFERENCES executions,
    content text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    read_at timestamptz
);
