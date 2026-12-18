import pytest
from click.testing import CliRunner
from starlette.testclient import TestClient

from mcp_jenkins import main
from mcp_jenkins.server import JenkinsMCP


@pytest.mark.parametrize(
    ('host', 'status'),
    [
        ('localhost:9004', 200),
        ('127.0.0.1:42', 200),
        ('[::1]:42', 200),
        ('evil.example:9004', 403),
        ('localhost.evil:9004', 403),
        ('[::1]evil', 403),
        ('localhost:bad', 403),
    ],
)
def test_default_hosts(host, status):
    server = JenkinsMCP('test')
    client = TestClient(server.http_app(transport='streamable-http'))
    assert client.get('/missing', headers={'host': host}).status_code == (404 if status == 200 else status)


@pytest.mark.parametrize(
    ('headers', 'allowed'),
    [
        ({'host': 'host.docker.internal:9004'}, True),
        ({'host': 'localhost:9004'}, True),
        ({'host': 'localhost:9005'}, False),
        ({'host': '127.0.0.1:9004'}, False),
        ({'host': 'localhost:9004', 'origin': 'https://client.example'}, True),
        ({'host': 'localhost:9004', 'origin': 'https://client.example:443'}, True),
        ({'host': 'localhost:9004', 'origin': 'http://client.example'}, False),
        ({'host': 'localhost:9004', 'origin': 'https://client.example:444'}, False),
        ({'host': 'localhost:9004', 'origin': ''}, False),
    ],
)
def test_configured_policy(headers, allowed):
    server = JenkinsMCP('test')
    server.allowed_hosts = ('host.docker.internal:9004', 'localhost:9004')
    server.allowed_origins = ('https://client.example',)
    client = TestClient(server.http_app(transport='streamable-http'))
    assert client.get('/missing', headers=headers).status_code == (404 if allowed else 403)


def test_default_rejects_any_supplied_origin():
    client = TestClient(JenkinsMCP('test').http_app(transport='streamable-http'))
    assert client.get('/missing', headers={'host': 'localhost', 'origin': 'http://localhost'}).status_code == 403


def test_cli_proxy_configuration(mocker):
    mocker.patch('mcp_jenkins.asyncio')
    server = mocker.patch('mcp_jenkins.server.mcp')
    result = CliRunner().invoke(
        main, ['--transport', 'streamable-http', '--no-proxy-headers', '--allowed-host', 'localhost:9004']
    )
    assert result.exit_code == 0, result.output
    assert server.allowed_hosts == ('localhost:9004',)
    server.run_async.assert_called_once_with(
        transport='streamable-http', host='0.0.0.0', port=9887, uvicorn_config={'proxy_headers': False}
    )


def test_invalid_cli_origin(mocker):
    server = mocker.patch('mcp_jenkins.server.mcp')
    result = CliRunner().invoke(main, ['--allowed-origin', 'https://example.com/path'])
    assert result.exit_code == 2
    server.run_async.assert_not_called()
