-- Quantas alterações por dia cada integração pode fazer na empresa. Sem linha, vale o padrão do manifesto.
CREATE TABLE tool_limits (
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    tool text NOT NULL,
    daily integer NOT NULL CHECK (daily BETWEEN 0 AND 10000),
    PRIMARY KEY (company_id, tool)
);
CREATE TABLE tool_uses (
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    tool text NOT NULL,
    day date NOT NULL,
    used integer NOT NULL DEFAULT 0,
    PRIMARY KEY (company_id, tool, day)
);
