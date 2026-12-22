# Voz

Mensagens de voz e ligações com os bots.

Com `VOICE_ENABLED=1`, o chat ganha um microfone no lugar do botão de enviar enquanto o campo está vazio:

- **No celular:** segure para gravar e solte para enviar; deslize para o lado para cancelar.
- **No computador (ou num toque rápido):** clique para começar e use os botões de cancelar e enviar.
- **Durante a gravação:** aparecem o tempo e o nível do som, e ela para sozinha em `VOICE_MAX_SECONDS`.
- **Na conversa:** o áudio vira texto ("Transcrevendo…") e entra como uma mensagem normal, com um 🎤 discreto.

Como funciona:

- O navegador grava em PCM16 mono 16 kHz com um AudioWorklet (`frontend/public/voice-recorder.js`) e manda o áudio para `POST /api/voice/transcribe`.
- A API abre uma sessão no modelo realtime do Alibaba (`VOICE_MODEL`, por WebSocket, com a `LLM_API_KEY`), só para transcrever, e devolve o texto.
- **A chave nunca vai para o navegador**, e o áudio não é guardado.
- Nomes que a IA costuma errar ("Jajá" → ZaiZai, nomes dos bots) são corrigidos na transcrição.
- O uso entra em **Uso e limites** como `alibaba_realtime` e os créditos são cobrados com o tipo `voice`.
- Sem `allow_external_ai` na empresa, a voz fica indisponível.

**Ligação:** o botão de telefone no topo da conversa (ZaiZai ou qualquer bot) abre a tela de ligação, com estado (ouvindo, pensando, falando), tempo, mudo e encerrar.

- O navegador abre `WS /api/voice/call` (com cookie de sessão e checagem de origem, como a tela do navegador do bot), manda o microfone em PCM16 16 kHz e toca a voz do bot em PCM16 24 kHz pelo Web Audio.
- A API faz a ponte com o realtime usando detecção de turno do servidor (`server_vad`).
- Se a pessoa fala por cima do bot, o áudio que está tocando para na hora (barge-in).
- O bot recebe as próprias instruções e um resumo da conversa recente.
- No fim, as falas das duas partes entram no chat como mensagens, com uma linha "Ligação encerrada · m:ss".
- Limites: uma ligação por pessoa e `VOICE_CALL_MAX_MINUTES`. O uso e os créditos entram como `voice`.
- **Voz e jeito de falar:** use o botão **Voz** durante a ligação. Dá para escolher a voz e o jeito de falar (Natural, Profissional, Calma, Animada); ao escolher, toca uma amostra na hora, e o ▶ toca de novo. Amostras já ouvidas ficam guardadas na aba e não gastam créditos de novo. A escolha fica salva por pessoa, separada para a ZaiZai e para cada bot, e ao aplicar a ligação reconecta. O padrão é Natural, com voz adulta e sem tom de personagem. Se o modelo recusar a voz escolhida, a ligação segue com a voz padrão e avisa na tela.
- **Leitura durante a ligação.** Nos modelos Qwen Omni Realtime que oferecem function calling, o bot pode ler até três páginas públicas na ligação e resumir o resultado em voz alta. Para ações como delegar ou criar tarefas, use o chat. [Qwen Omni Realtime](https://www.alibabacloud.com/help/en/model-studio/realtime)

| Variável | Padrão | O que faz |
| --- | --- | --- |
| `VOICE_ENABLED` | `0` | Liga a voz. |
| `VOICE_REALTIME_URL` | derivado do `LLM_BASE_URL` | Endereço `wss://…/api-ws/v1/realtime`. Vazio: usa o host do `LLM_BASE_URL` quando é Alibaba. |
| `VOICE_MODEL` | `qwen-audio-3.0-realtime-plus` | Modelo realtime. |
| `VOICE_MAX_SECONDS` | `120` | Duração máxima de uma mensagem de voz. |
| `VOICE_CALL_MAX_MINUTES` | `15` | Duração máxima de uma ligação. |
| `VOICE_VOICES` | Ethan, Cherry, Serena, Chelsie | Vozes da ligação, `Id:Rótulo,Id:Rótulo`. A voz padrão do modelo sempre aparece. |

No Coolify, defina `VOICE_ENABLED=1` e use a `LLM_BASE_URL` e a `LLM_API_KEY` do Model Studio com acesso à API de voz em tempo real. O nginx do `web` já aceita o upload de áudio em `/api/voice/transcribe` e o WebSocket da ligação em `/api/voice/call`.

Os testes (`backend/tests/test_voice.py`) usam um servidor realtime falso local (`tests/voice_fake.py`); nunca chamam o Alibaba.
