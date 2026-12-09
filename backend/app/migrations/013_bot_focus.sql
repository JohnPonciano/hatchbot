ALTER TABLE bots DROP CONSTRAINT IF EXISTS bots_focus_check;
ALTER TABLE bots ADD CONSTRAINT bots_focus_check CHECK (
    focus IN ('research', 'analysis', 'followup', 'messages', 'schedule', 'sales', 'custom')
);
