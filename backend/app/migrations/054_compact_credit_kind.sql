-- A compactação de contexto é cobrada como uso de IA próprio no extrato de créditos.
ALTER TABLE credit_ledger DROP CONSTRAINT credit_ledger_kind_check;
ALTER TABLE credit_ledger ADD CONSTRAINT credit_ledger_kind_check
    CHECK (kind IN ('reply', 'agent', 'agent_task', 'suggest', 'watch', 'voice', 'compact'));
