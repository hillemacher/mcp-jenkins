import json

import pytest
from requests import PreparedRequest, Response
from requests.adapters import BaseAdapter
from requests.auth import HTTPBasicAuth
from requests.exceptions import InvalidURL

from mcp_jenkins.jenkins import Jenkins

BASE_URL = 'https://ci.example.com/jenkins'


class RecordingAdapter(BaseAdapter):
    def __init__(self) -> None:
        self.requests = []
        self.responses = iter(())

    def send(self, request: PreparedRequest, **kwargs: object) -> Response:
        self.requests.append(request)
        status, headers, body = next(self.responses)
        response = Response()
        response.request = request
        response.url = request.url
        response.status_code = status
        response.headers.update(headers)
        response._content = json.dumps(body).encode()
        response._content_consumed = True
        return response

    def close(self) -> None:
        pass


@pytest.fixture
def client():
    jenkins = Jenkins(url=BASE_URL, username='ci-reader', password='request-token', fixed_target=True)
    adapter = RecordingAdapter()
    jenkins._session.mount('https://', adapter)
    jenkins._session.mount('http://', adapter)
    return jenkins, adapter


def test_same_origin_redirects_keep_request_auth_and_body(client, mocker):
    jenkins, adapter = client
    netrc = mocker.patch('requests.sessions.get_netrc_auth', return_value=('other-user', 'other-password'))
    adapter.responses = iter(
        [
            (307, {'Location': 'next'}, None),
            (307, {'Location': 'https://CI.EXAMPLE.COM:443/jenkins/final'}, None),
            (200, {}, {}),
        ]
    )

    assert jenkins.request('POST', 'start', data='payload', crumb=False).status_code == 200

    assert [request.url for request in adapter.requests] == [
        f'{BASE_URL}/start',
        f'{BASE_URL}/next',
        'https://ci.example.com:443/jenkins/final',
    ]
    expected = PreparedRequest()
    expected.prepare_headers({})
    HTTPBasicAuth('ci-reader', 'request-token')(expected)
    for request in adapter.requests:
        assert request.headers['Authorization'] == expected.headers['Authorization']
        assert request.method == 'POST'
        assert request.body == 'payload'
    netrc.assert_not_called()


@pytest.mark.parametrize(
    'location',
    [
        'http://ci.example.com/jenkins/api/json',
        '//other.example.com/jenkins/api/json',
        'https://ci.example.com:8443/jenkins/api/json',
        'https://example-user@ci.example.com/jenkins/api/json',
        'https://ci.example.com:invalid/jenkins/api/json',
        'https://[invalid]/jenkins/api/json',
        'https:///jenkins/api/json',
    ],
)
def test_redirect_policy_blocks_invalid_destination_after_allowed_hop(client, location):
    jenkins, adapter = client
    adapter.responses = iter([(302, {'Location': 'next'}, None), (302, {'Location': location}, None)])

    with pytest.raises(InvalidURL, match='Fixed-target Jenkins') as error:
        jenkins.request('GET', 'start', crumb=False)

    assert location not in str(error.value)
    assert [request.url for request in adapter.requests] == [f'{BASE_URL}/start', f'{BASE_URL}/next']


def test_redirect_policy_applies_to_crumb_fetch(client):
    jenkins, adapter = client
    adapter.responses = iter([(302, {'Location': 'https://other.example.com/crumbIssuer/api/json'}, None)])

    with pytest.raises(InvalidURL, match='Fixed-target Jenkins'):
        jenkins.request('POST', 'job/example/build')

    assert [request.url for request in adapter.requests] == [f'{BASE_URL}/crumbIssuer/api/json']


def test_invalid_redirect_closes_streamed_response(client, mocker):
    jenkins, adapter = client
    close = mocker.spy(Response, 'close')
    adapter.responses = iter([(302, {'Location': 'https:///jenkins/api/json'}, None)])

    with pytest.raises(InvalidURL, match='Fixed-target Jenkins'):
        jenkins.get_build_console_output(fullname='example', number=1)

    close.assert_called_once()
    assert close.call_args.args[0].request is adapter.requests[0]


def test_redirect_policy_applies_to_crumb_retry(client):
    jenkins, adapter = client
    jenkins._crumb_header = {'Jenkins-Crumb': 'stale'}
    adapter.responses = iter(
        [
            (403, {}, None),
            (200, {}, {'crumbRequestField': 'Jenkins-Crumb', 'crumb': 'fresh'}),
            (307, {'Location': 'http://ci.example.com/jenkins/job/example/build'}, None),
        ]
    )

    with pytest.raises(InvalidURL, match='Fixed-target Jenkins'):
        jenkins.request('POST', 'job/example/build')

    assert [request.url for request in adapter.requests] == [
        f'{BASE_URL}/job/example/build',
        f'{BASE_URL}/crumbIssuer/api/json',
        f'{BASE_URL}/job/example/build',
    ]
    assert adapter.requests[-1].headers['Jenkins-Crumb'] == 'fresh'
