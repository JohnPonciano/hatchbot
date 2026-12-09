-- A conversa pertence ao bot. Exclua também os registros que só existem nessa conversa.
ALTER TABLE notifications
    DROP CONSTRAINT notifications_task_id_fkey,
    ADD CONSTRAINT notifications_task_id_fkey FOREIGN KEY (task_id)
        REFERENCES executions ON DELETE CASCADE;

ALTER TABLE executions
    DROP CONSTRAINT executions_task_id_fkey,
    ADD CONSTRAINT executions_task_id_fkey FOREIGN KEY (task_id)
        REFERENCES tasks ON DELETE CASCADE;

ALTER TABLE tasks
    DROP CONSTRAINT tasks_company_id_user_id_conversation_id_fkey,
    ADD CONSTRAINT tasks_company_id_user_id_conversation_id_fkey
        FOREIGN KEY (company_id, user_id, conversation_id)
        REFERENCES conversations (company_id, user_id, id) ON DELETE CASCADE;

ALTER TABLE proposals
    DROP CONSTRAINT proposals_conversation_id_fkey,
    ADD CONSTRAINT proposals_conversation_id_fkey FOREIGN KEY (conversation_id)
        REFERENCES conversations ON DELETE CASCADE;

ALTER TABLE tool_results
    DROP CONSTRAINT tool_results_conversation_id_fkey,
    ADD CONSTRAINT tool_results_conversation_id_fkey FOREIGN KEY (conversation_id)
        REFERENCES conversations ON DELETE CASCADE;

ALTER TABLE messages
    DROP CONSTRAINT messages_conversation_id_fkey,
    ADD CONSTRAINT messages_conversation_id_fkey FOREIGN KEY (conversation_id)
        REFERENCES conversations ON DELETE CASCADE;
