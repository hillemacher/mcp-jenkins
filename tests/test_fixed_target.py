import os

import pytest
from click.testing import CliRunner
from requests.auth import HTTPBasicAuth
from starlette.testclient import TestClient

from mcp_jenkins import main
from mcp_jenkins.core import lifespan
from mcp_jenkins.jenkins import Jenkins
from mcp_jenkins.server import JenkinsMCP, healthz, mcp

FIXED_TARGET_ARGS = ['--transport', 'streamable-http', '--fixed-target']
JENKINS_URL = 'https://ci.example.com/jenkins'


@pytest.fixture
def server(mocker, monkeypatch, tmp_path):
    mocker.patch.dict(os.environ)
    monkeypatch.chdir(tmp_path)
    mocker.patch('mcp_jenkins.find_dotenv', return_value='')
    os.environ.update(
        JENKINS_URL=JENKINS_URL,
        JENKINS_USERNAME='ci-reader',
        JENKINS_PASSWORD='configured-password',
        JENKINS_TIMEOUT='9',
        JENKINS_VERIFY_SSL='true',
        jenkins_password='legacy-password',
    )
    instance = JenkinsMCP('fixed-target-test', lifespan=lifespan, providers=[mcp.local_provider])
    instance.custom_route('/healthz', methods=['GET'])(healthz)
    mocker.patch.object(instance, 'run_async', new=mocker.Mock())
    mocker.patch('mcp_jenkins.asyncio')
    mocker.patch('mcp_jenkins.server.mcp', instance)
    return instance


@pytest.mark.parametrize(
    'url',
    [
        None,
        'http://ci.example.com',
        'https:///jenkins',
        'https://ci.example.com:invalid/jenkins',
        'https://[::1]invalid/jenkins',
        'https://ci example.com',
        'https://user:password@ci.example.com',
        'https://ci.example.com/jenkins?query=1',
        'https://ci.example.com/jenkins#fragment',
    ],
)
def test_fixed_target_requires_a_valid_https_url(server, url):
    result = CliRunner().invoke(main, FIXED_TARGET_ARGS, env={'JENKINS_URL': url})

    assert result.exit_code == 2
    assert 'requires an absolute HTTPS Jenkins base URL' in result.output
    server.run_async.assert_not_called()


@pytest.mark.parametrize(
    ('args', 'env', 'message'),
    [
        (['--transport', 'stdio'], {}, 'requires --transport streamable-http'),
        (['--transport', 'sse'], {}, 'requires --transport streamable-http'),
        ([], {'JENKINS_USERNAME': None}, 'requires --jenkins-username or JENKINS_USERNAME'),
        (['--jenkins-username', ' '], {}, 'requires --jenkins-username or JENKINS_USERNAME'),
        (['--no-jenkins-verify-ssl'], {}, 'requires Jenkins TLS verification'),
        ([], {'JENKINS_VERIFY_SSL': 'false'}, 'requires Jenkins TLS verification'),
    ],
)
def test_fixed_target_rejects_invalid_startup_configuration(server, args, env, message):
    result = CliRunner().invoke(main, [*FIXED_TARGET_ARGS, *args], env=env)

    assert result.exit_code == 2
    assert message in result.output
    server.run_async.assert_not_called()


def test_fixed_target_accepts_cli_configuration(server):
    result = CliRunner().invoke(
        main,
        [*FIXED_TARGET_ARGS, '--jenkins-url', JENKINS_URL, '--jenkins-username', 'ci-reader'],
        env={'JENKINS_URL': None, 'JENKINS_USERNAME': None},
    )

    assert result.exit_code == 0, result.output
    server.run_async.assert_called_once_with(transport='streamable-http', host='0.0.0.0', port=9887)


@pytest.fixture
def fixed_target_http(server):
    result = CliRunner().invoke(main, [*FIXED_TARGET_ARGS, '--read-only'])
    assert result.exit_code == 0, result.output

    with TestClient(
        server.http_app(transport='streamable-http', json_response=True, stateless_http=False),
        base_url='http://localhost',
    ) as client:
        yield client


@pytest.mark.parametrize(
    ('method', 'headers', 'status'),
    [
        ('POST', {}, 401),
        ('GET', {}, 401),
        ('DELETE', {}, 401),
        ('POST', {'X-Jenkins-Password': '   '}, 401),
        ('POST', [('X-Jenkins-Password', 'first'), ('x-jenkins-password', 'second')], 400),
        ('POST', {'X-Jenkins-URL': '', 'X-Jenkins-Password': 'request-token'}, 400),
        ('POST', {'x-JENKINS-Username': '', 'X-Jenkins-Password': 'request-token'}, 400),
    ],
)
def test_fixed_target_rejects_unauthorized_requests(fixed_target_http, method, headers, status):
    assert fixed_target_http.request(method, '/mcp', headers=headers).status_code == status


def test_fixed_target_healthz_needs_no_token(fixed_target_http):
    response = fixed_target_http.get('/healthz')
    assert response.status_code == 200
    assert response.text == 'OK'


def test_fixed_target_isolates_tokens_within_one_mcp_session(fixed_target_http, mocker):
    get_item_config = mocker.patch.object(Jenkins, 'get_item_config', autospec=True, return_value='<project/>')
    headers = {'Accept': 'application/json, text/event-stream', 'X-Jenkins-Password': 'initialize-token'}
    response = fixed_target_http.post(
        '/mcp',
        headers=headers,
        json={
            'jsonrpc': '2.0',
            'id': 1,
            'method': 'initialize',
            'params': {
                'protocolVersion': '2025-11-25',
                'capabilities': {},
                'clientInfo': {'name': 'fixed-target-test', 'version': '1'},
            },
        },
    )
    assert response.status_code == 200, response.text
    headers['Mcp-Session-Id'] = response.headers['Mcp-Session-Id']
    headers['Mcp-Protocol-Version'] = response.json()['result']['protocolVersion']
    response = fixed_target_http.post(
        '/mcp', headers=headers, json={'jsonrpc': '2.0', 'method': 'notifications/initialized'}
    )
    assert response.status_code == 202, response.text

    response = fixed_target_http.post('/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
    assert response.status_code == 200, response.text
    tool_names = {tool['name'] for tool in response.json()['result']['tools']}
    assert 'get_item_config' in tool_names
    assert 'set_item_config' not in tool_names
    get_item_config.assert_not_called()

    tokens = ('request-token-one', 'request-token-two')
    for request_id, token in enumerate(tokens, start=3):
        headers['X-Jenkins-Password'] = token
        response = fixed_target_http.post(
            '/mcp',
            headers=headers,
            json={
                'jsonrpc': '2.0',
                'id': request_id,
                'method': 'tools/call',
                'params': {'name': 'get_item_config', 'arguments': {'fullname': 'example-job'}},
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()['result']['isError'] is False

    first_client, second_client = [call.args[0] for call in get_item_config.call_args_list]
    assert first_client is not second_client
    for client, token in zip((first_client, second_client), tokens, strict=True):
        assert client.url == JENKINS_URL
        assert client.timeout == 9
        assert client._session.auth == HTTPBasicAuth('ci-reader', token)
        assert client._session.verify is True


def test_fixed_target_stateless_initialization(server):
    result = CliRunner().invoke(main, ['--transport', 'streamable-http', '--fixed-target'])
    assert result.exit_code == 0, result.output
    payload = {
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'initialize',
        'params': {'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}},
    }
    with TestClient(
        server.http_app(transport='streamable-http', json_response=True, stateless_http=True),
        base_url='http://localhost',
    ) as client:
        headers = {'accept': 'application/json, text/event-stream'}
        assert client.post('/mcp', headers=headers, json=payload).status_code == 401
        headers['x-jenkins-password'] = 'token'
        assert (
            client.post('/mcp', headers={**headers, 'origin': 'https://evil.example'}, json=payload).status_code == 403
        )
        response = client.post('/mcp', headers=headers, json=payload)
        assert response.status_code == 200
        assert 'result' in response.json()
        assert 'mcp-session-id' not in response.headers
