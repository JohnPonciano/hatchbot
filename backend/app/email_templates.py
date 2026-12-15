"""Template HTML dos e-mails do ZaiZai: escuro, com a marca do app e botão pill branco.

O texto puro continua sendo a versão alternativa (quem não lê HTML recebe o corpo simples);
o HTML é montado aqui com tudo escapado, estilos inline e logotipo hospedado na própria origem.
"""

from html import escape


def render_email_html(
    *, public_url: str, subject: str, body: str,
    action_url: str | None = None, action_label: str = "Abrir no ZaiZai",
) -> str:
    paragraphs = "".join(
        f"<p style='margin:0 0 16px;line-height:1.65;font-size:15px;color:#c9c9cd'>"
        f"{escape(part).replace(chr(10), '<br>')}</p>"
        for part in body.split("\n\n") if part.strip()
    )
    action = (
        f"<p style='margin:26px 0 6px'><a href='{escape(action_url, quote=True)}' "
        "style='display:inline-block;padding:13px 24px;background:#ffffff;color:#000;"
        "border-radius:999px;text-decoration:none;font-weight:700;font-size:15px'>"
        f"{escape(action_label)}</a></p>"
        if action_url else ""
    )
    logo = (
        f"<img src='{escape(public_url, quote=True)}/icons/dot-192.png' width='44' height='44' "
        "alt='ZaiZai' style='display:block;border-radius:12px'>"
        if public_url else ""
    )
    return (
        "<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'></head>"
        "<body style='margin:0;padding:36px 12px;background:#050505;"
        "font-family:Arial,Helvetica,sans-serif;color:#ececec'>"
        f"<div style='display:none;max-height:0;overflow:hidden;opacity:0'>{escape(subject)}</div>"
        "<main style='max-width:560px;margin:auto;background:#101012;border:1px solid #26262b;"
        "border-radius:20px;padding:36px 34px'>"
        f"<div>{logo}<div style='font-size:20px;font-weight:700;letter-spacing:-.02em;"
        "margin-top:14px;color:#ffffff'>ZaiZai</div></div>"
        "<div style='height:3px;border-radius:99px;margin:22px 0 26px;"
        "background:linear-gradient(90deg,#8b5cf6,#4fb8a4,#ec4899)'></div>"
        f"<h1 style='font-size:22px;line-height:1.3;margin:0 0 18px;color:#ffffff'>{escape(subject)}</h1>"
        f"{paragraphs}{action}"
        "<footer style='border-top:1px solid #26262b;padding-top:18px;margin-top:30px;"
        "color:#8b8b93;font-size:12px;line-height:1.5'>Mensagem automática do ZaiZai. "
        "Não responda a este e-mail.</footer></main></body></html>"
    )
