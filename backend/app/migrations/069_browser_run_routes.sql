-- Compartilhado por worker e API: NULL em machine_id significa execução na nuvem.
-- machine_id não tem FK: revogar o PC não deve apagar o destino da limpeza.
CREATE TABLE browser_run_routes (
    bot_id uuid PRIMARY KEY REFERENCES bots(id) ON DELETE CASCADE,
    machine_id uuid,
    route_token uuid NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
