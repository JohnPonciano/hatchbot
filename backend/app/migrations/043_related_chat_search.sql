CREATE FUNCTION related_chat_terms(value text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT translate(lower(value), 'áàâãäéèêëíìîïóòôõöúùûüç', 'aaaaaeeeeiiiiooooouuuuc')
$$;

CREATE INDEX messages_related_chat_search ON messages USING gin (
    to_tsvector('portuguese', related_chat_terms(left(content, 12000)))
) WHERE kind = 'text' AND content <> '';
