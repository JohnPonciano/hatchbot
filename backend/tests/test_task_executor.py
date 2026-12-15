import pytest

from app import jobs
from app.providers import Builtin, FileContent, MakeFile, MockProvider
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database
from tests.test_routines import work

pytestmark = needs_database


@pytest.mark.parametrize('origin', ['chat', 'routine', 'delegate'])
def test_task_reuses_web_results_to_create_an_artifact(database, monkeypatch, origin):  # noqa: F811
    steps = []
    mock_builtin = MockProvider.run_builtin

    def decide(self, context):
        if context.tool_results:
            assert context.tool_results[-1].sources
            return MakeFile(name='Resumo', format='pdf', brief='Inclua o fato encontrado e sua fonte.')
        return Builtin(tool='web_search', task='notícias do Brasil')

    def search(self, context):
        steps.append('search')
        return mock_builtin(self, context)

    def write(self, context):
        steps.append('write')
        assert context.tool_results[0].sources
        return FileContent(text=f"Resumo\n\nFonte {context.tool_results[0].sources[0]}", message='PDF pronto.')

    monkeypatch.setattr(MockProvider, 'decide', decide)
    monkeypatch.setattr(MockProvider, 'run_builtin', search)
    monkeypatch.setattr(MockProvider, 'write_file', write)
    ana = login(client())
    bot = new_bot(ana)
    goal = 'Pesquise as notícias do Brasil e gere um PDF do resumo com fontes.'
    params = {'bot_id': bot}
    if origin == 'chat':
        sent = ana.post('/api/chat', json={**params, 'content': goal, 'agent': True})
        assert sent.status_code == 204
    elif origin == 'routine':
        created = ana.post('/api/routines', json={
            **params, 'goal': goal, 'interval_minutes': 60, 'action': 'run_goal',
        })
        assert created.status_code == 201
        assert ana.post(f"/api/routines/{created.json()['id']}/run").status_code == 202
        work(database)
    else:
        params = {}
        assert ana.post('/api/chat/delegate', json={'target_id': bot, 'task': goal}).status_code == 201
        card = ana.get('/api/chat').json()[-1]
        approve = ana.post(f"/api/approvals/{card['approval_id']}/decide", json={'decision': 'approve'})
        assert approve.status_code == 200
        with database() as conn:
            assert jobs.process_one(conn)
            assert not jobs.process_one(conn)

    assert steps == ['search', 'write']
    messages = ana.get('/api/chat', params=params).json()
    assert any((m['payload'] or {}).get('sources') for m in messages)
    last = messages[-1]
    [file] = last['payload']['attachments']
    download = ana.get(f"/api/attachments/{file['id']}")
    assert download.status_code == 200 and download.content.startswith(b'%PDF')
    if origin != 'chat':
        assert last['payload']['sources']
        assert any((m['payload'] or {}).get('status') == 'done' for m in messages[:-1])


def test_background_task_cannot_choose_an_unrelated_action(database, monkeypatch):  # noqa: F811
    from app.providers import Delegate

    ana = login(client())
    bot = new_bot(ana)
    monkeypatch.setattr(MockProvider, 'decide', lambda self, context: Delegate(teammate='Outro', task='Escreva um resumo.'))
    task = ana.post('/api/routines', json={
        'bot_id': bot, 'goal': 'Escreva um resumo.', 'interval_minutes': 60, 'action': 'run_goal',
    }).json()
    assert ana.post(f"/api/routines/{task['id']}/run").status_code == 202
    work(database)
    messages = ana.get('/api/chat', params={'bot_id': bot}).json()
    assert not any(m['kind'] == 'approval' for m in messages)
    assert messages[-2]['payload']['status'] == 'error'


def test_routine_continues_from_the_saved_browser_result_after_restart(database, monkeypatch):  # noqa: F811
    from app.providers import Browse, BuiltinResult, Finish, Source
    from app.python_sandbox import SandboxFile
    from app.worker import process_routine
    from tests.test_agent import FakeBrowser

    fake = FakeBrowser()
    fake.install(monkeypatch)
    real = jobs.run_turn
    interrupted = False

    def restart_on_continuation(conn, company, conversation, context, bots, **kwargs):
        nonlocal interrupted
        if any(result.tool == 'browse' for result in context.tool_results) and not interrupted:
            interrupted = True
            raise RuntimeError('worker restarted')
        return real(conn, company, conversation, context, bots, **kwargs)

    def decide(self, context):
        if not context.tool_results:
            return Builtin(tool='code_interpreter', task='Prepare os dados.')
        if context.tool_results[-1].tool != 'browse':
            return Browse(goal='Leia a página com os planos.', url='https://example.com/planos')
        assert 'Plano anual de R$ 240' in context.tool_results[-1].result
        assert context.sandbox_files == [SandboxFile(name='dados.csv', data=b'plano,preco\nanual,240\n')]
        return MakeFile(name='Planos', format='pdf', brief='Use o resultado da leitura.')

    monkeypatch.setattr(jobs, 'run_turn', restart_on_continuation)
    monkeypatch.setattr(MockProvider, 'decide', decide)
    monkeypatch.setattr(MockProvider, 'run_builtin', lambda self, context: BuiltinResult(
        text='Dados preparados.', sources=[Source(url='https://example.org/tarifas')],
        artifacts=[SandboxFile(name='dados.csv', data=b'plano,preco\nanual,240\n')],
    ))
    monkeypatch.setattr(MockProvider, 'browse_step', lambda self, context: Finish(do='done', summary='Plano anual de R$ 240.'))
    ana = login(client())
    bot = new_bot(ana)
    task = ana.post('/api/routines', json={
        'bot_id': bot, 'goal': 'Abra a página com os planos e entregue um PDF.',
        'interval_minutes': 60, 'action': 'run_goal',
    }).json()
    assert ana.post(f"/api/routines/{task['id']}/run").status_code == 202
    with database() as conn:
        assert process_routine(conn)
        with pytest.raises(RuntimeError, match='worker restarted'):
            jobs.process_one(conn)
    with database() as conn:
        assert jobs.process_one(conn)
        assert not jobs.process_one(conn)

    messages = ana.get('/api/chat', params={'bot_id': bot}).json()
    assert fake.acts == ['Abrindo example.com']
    assert [payload['status'] for message in messages if message['kind'] == 'routine'
            and (payload := message['payload'])['stage'] == 'run'] == ['done']
    deliveries = [message['payload']['attachments'] for message in messages
                  if message['payload'] and message['payload'].get('attachments')]
    assert len(deliveries) == 1
    assert {file['name'] for file in deliveries[0]} == {'dados.csv', 'Planos.pdf'}
    assert {source['url'] for source in messages[-1]['payload']['sources']} == {
        'https://example.org/tarifas', 'https://example.com/planos',
    }


def test_workers_run_distinct_bots_in_parallel_and_serialize_one_bot(database, monkeypatch):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app.providers import Reply

    first_started = Event()
    release_first = Event()
    order = []

    def decide(self, context):
        # A tarefa delegada pode vir acrescida de contexto/skills; a primeira linha é a tarefa.
        message = context.message.split("\n")[0].strip()
        if message == 'Primeira tarefa.':
            first_started.set()
            assert release_first.wait(7)
        order.append(message)
        return Reply(text=message)

    def process():
        with database() as conn:
            return jobs.process_one(conn)

    monkeypatch.setattr(MockProvider, 'decide', decide)
    monkeypatch.setattr(jobs, 'workspace_provider', lambda *args: (lambda tier: MockProvider(), True))
    ana = login(client())
    first = new_bot(ana)
    second = new_bot(ana, 'Radar')
    for target, text in [
        (first, 'Primeira tarefa.'), (first, 'Segunda tarefa.'), (second, 'Tarefa do Radar.'),
    ]:
        assert ana.post('/api/chat/delegate', json={'target_id': target, 'task': text}).status_code == 201
        card = ana.get('/api/chat').json()[-1]
        assert ana.post(f"/api/approvals/{card['approval_id']}/decide", json={'decision': 'approve'}).status_code == 200

    with ThreadPoolExecutor(max_workers=2) as pool:
        running = pool.submit(process)
        try:
            assert first_started.wait(5)
            assert pool.submit(process).result(timeout=5)
            assert order == ['Tarefa do Radar.']
        finally:
            release_first.set()
        assert running.result(timeout=5)
    assert process()
    assert not process()
    assert order == ['Tarefa do Radar.', 'Primeira tarefa.', 'Segunda tarefa.']
