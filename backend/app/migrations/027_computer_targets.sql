-- A conferência periódica vale para qualquer item do computador do bot: um app conectado
-- (whatsapp, instagram, gmail...) ou o endereço de um site. Um bot pode ter vários.
ALTER TABLE routines ADD COLUMN target text NOT NULL DEFAULT '';
UPDATE routines SET target = 'whatsapp' WHERE action = 'check_computer';
ALTER TABLE routines DROP CONSTRAINT routines_conversation_id_action_key;
ALTER TABLE routines ADD CONSTRAINT routines_conversation_action_target
    UNIQUE (conversation_id, action, target);
ALTER TABLE routines ADD CONSTRAINT routines_target_check
    CHECK ((action = 'check_computer') = (target <> '') AND char_length(target) <= 500);
