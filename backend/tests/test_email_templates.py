"""Template HTML dos e-mails: marca escura, botão da ação e escape total do conteúdo."""

from app.email_templates import render_email_html


def test_template_is_dark_branded_with_action_button():
    html = render_email_html(
        public_url="https://zaizai.example.test", subject="Convite para entrar",
        body="Você foi convidado.\n\nAbra o link para aceitar.",
        action_url="https://zaizai.example.test/#convite=abc", action_label="Aceitar convite",
    )
    assert "#101012" in html
    assert "https://zaizai.example.test/icons/dot-192.png" in html
    assert "href='https://zaizai.example.test/#convite=abc'" in html
    assert "Aceitar convite" in html
    assert "background:#ffffff" in html


def test_template_escapes_user_content_and_omits_button_without_url():
    html = render_email_html(
        public_url="https://zaizai.example.test", subject="<script>x</script>",
        body="Oi <b>negrito</b>\n\nSegundo parágrafo.",
    )
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;b&gt;negrito&lt;/b&gt;" in html
    assert "display:inline-block" not in html
