import json

from app import public_search
from app.providers import BuiltinContext, ChatCompletionsProvider, ProviderError

TOKEN_PLAN = 'https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1'
STUDIO = 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1'


def test_token_plan_uses_configured_search_and_synthesizes_its_sources(monkeypatch):
    monkeypatch.setenv('DOT_WEB_SEARCH_URL', 'https://busca.example/search')
    provider = ChatCompletionsProvider(TOKEN_PLAN, 'qwen3.8-max', 'test-key', json_mode=True)

    def fetch(client, url, deadline):
        assert url.params['q'] == 'notícias do Brasil hoje'
        assert url.params['format'] == 'json'
        response = {'results': [
            {'url': 'http://127.0.0.1/', 'title': 'descartar endereço interno'},
            {'url': 'https://jornal.example/noticia', 'title': 'Título', 'content': 'Trecho indexado.'},
            {'url': 'https://jornal.example/noticia#trecho', 'title': 'duplicado'},
        ]}
        return url, 'application/json', json.dumps(response)

    def synthesize(self, guide, text, *, kind):
        assert kind == 'file'
        assert self.base_url == TOKEN_PLAN
        assert json.loads(text)['fontes'][0]['trecho_indexado'] == 'Trecho indexado.'
        return '{"text":"Resumo com a fonte [1]."}'

    monkeypatch.setattr('app.public_pages.fetch', fetch)
    monkeypatch.setattr(ChatCompletionsProvider, 'complete', synthesize)
    assert provider.supports_web_search()
    result = provider.run_builtin(BuiltinContext(tool='web_search', task='notícias do Brasil hoje', message='notícias'))
    assert result.text == 'Resumo com a fonte [1].'
    assert [item.url for item in result.sources] == ['https://jornal.example/noticia']
    local = ChatCompletionsProvider('http://ollama:11434/v1', 'qwen', '')
    assert not local.supports_web_search()


def test_native_search_keeps_priority_and_falls_back_on_failure(monkeypatch):
    from app.providers import BuiltinResult, Source

    monkeypatch.setenv('DOT_WEB_SEARCH_URL', 'https://busca.example/search')
    provider = ChatCompletionsProvider(STUDIO, 'qwen3.7-plus', 'test-key')
    ctx = BuiltinContext(tool='web_search', task='notícias', message='notícias')
    native = BuiltinResult(text='Busca nativa', sources=[Source(url='https://jornal.example/nota')])
    monkeypatch.setattr(ChatCompletionsProvider, 'run_native_builtin', lambda self, context: native)
    assert provider.run_builtin(ctx) is native

    def fail(self, context):
        raise ProviderError('Busca nativa indisponível.')

    monkeypatch.setattr(ChatCompletionsProvider, 'run_native_builtin', fail)
    monkeypatch.setattr(public_search, 'search', lambda endpoint, query: [
        public_search.Hit('https://jornal.example/nota', 'Título', 'Conteúdo', ''),
    ])
    monkeypatch.setattr(ChatCompletionsProvider, 'complete', lambda self, guide, text, kind: 'Resumo.')
    assert provider.run_builtin(ctx).text == 'Resumo.'


def test_x_search_fallback_filters_results_before_summarizing(monkeypatch):
    monkeypatch.setenv('DOT_WEB_SEARCH_URL', 'https://busca.example/search')
    provider = ChatCompletionsProvider(STUDIO, 'qwen3.7-plus', 'test-key')

    def fail_native(self, path, *args, **kwargs):
        assert path == '/responses' or path == '/chat/completions'
        raise ProviderError('Busca nativa indisponível.')

    def search(endpoint, query):
        assert query == '(site:x.com OR site:twitter.com) anúncio de hoje'
        return [
            public_search.Hit('https://noticias.example/artigo', 'Artigo', 'Fonte fora do X.', ''),
            public_search.Hit('https://x.com/zai/status/123', 'Post', 'Uma publicação.', ''),
        ]

    def synthesize(self, guidance, text, *, kind):
        assert 'diferencie relatos de fatos confirmados' in guidance
        assert [source['titulo'] for source in json.loads(text)['fontes']] == ['Post']
        return 'Resumo de um post público.'

    monkeypatch.setattr(ChatCompletionsProvider, 'request', fail_native)
    monkeypatch.setattr(public_search, 'search', search)
    monkeypatch.setattr(ChatCompletionsProvider, 'complete', synthesize)
    context = BuiltinContext(tool='x_search', task='anúncio de hoje', message='procure no X')
    result = provider.run_builtin(context)
    assert [source.url for source in result.sources] == ['https://x.com/zai/status/123']
