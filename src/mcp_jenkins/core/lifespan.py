import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastmcp import Context, FastMCP
from fastmcp.server.dependencies import get_http_request
from loguru import logger
from pydantic import BaseModel, ConfigDict
from starlette.requests import Request

from mcp_jenkins.jenkins import Jenkins


class LifespanContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    jenkins_url: str | None
    jenkins_username: str | None
    jenkins_password: str | None
    jenkins_timeout: int = 5
    jenkins_verify_ssl: bool = True
    jenkins_fixed_target: bool = False

    jenkins_session_singleton: bool = True


def fixed_target_enabled() -> bool:
    return os.getenv('jenkins_fixed_target', 'false') == 'true'


@asynccontextmanager
async def lifespan(app: FastMCP[LifespanContext]) -> AsyncIterator['LifespanContext']:
    fixed_target = fixed_target_enabled()
    jenkins_url = os.getenv('jenkins_url')
    jenkins_username = os.getenv('jenkins_username')
    jenkins_password = None if fixed_target else os.getenv('jenkins_password')

    jenkins_timeout = int(os.getenv('jenkins_timeout', '5'))
    jenkins_verify_ssl = os.getenv('jenkins_verify_ssl', 'true').lower() == 'true'
    jenkins_session_singleton = os.getenv('jenkins_session_singleton', 'true').lower() == 'true'

    yield LifespanContext(
        jenkins_url=jenkins_url,
        jenkins_username=jenkins_username,
        jenkins_password=jenkins_password,
        jenkins_timeout=jenkins_timeout,
        jenkins_verify_ssl=jenkins_verify_ssl,
        jenkins_fixed_target=fixed_target,
        jenkins_session_singleton=jenkins_session_singleton,
    )


def _request_jenkins(config: LifespanContext, request: Request | None) -> Jenkins:
    if request is None or not (token := getattr(request.state, 'jenkins_token', None)):
        msg = 'Fixed-target mode requires a validated X-Jenkins-Password on the current HTTP request.'
        raise RuntimeError(msg)

    if not config.jenkins_url or not config.jenkins_username:
        msg = 'Fixed-target mode requires a server-configured Jenkins URL and username.'
        raise RuntimeError(msg)

    if (client := getattr(request.state, 'jenkins_client', None)) is None:
        client = Jenkins(
            url=config.jenkins_url,
            username=config.jenkins_username,
            password=token,
            timeout=config.jenkins_timeout,
            verify_ssl=True,
            fixed_target=True,
        )
        request.state.jenkins_client = client
    return client


def jenkins(ctx: Context) -> Jenkins:
    request_context = ctx.request_context
    config = request_context.lifespan_context
    if config.jenkins_fixed_target:
        return _request_jenkins(config, request_context.request)

    if config.jenkins_session_singleton and getattr(ctx.session, 'jenkins', None):
        return ctx.session.jenkins

    jenkins_url = config.jenkins_url
    jenkins_username = config.jenkins_username
    jenkins_password = config.jenkins_password

    jenkins_timeout = config.jenkins_timeout
    jenkins_verify_ssl = config.jenkins_verify_ssl

    try:
        requests = get_http_request()

        jenkins_url = getattr(requests.state, 'jenkins_url', None) or jenkins_url
        jenkins_username = getattr(requests.state, 'jenkins_username', None) or jenkins_username
        jenkins_password = getattr(requests.state, 'jenkins_password', None) or jenkins_password

        logger.debug(f'Retrieved Jenkins auth from request state - url: {jenkins_url}, username: {jenkins_username}')
    except RuntimeError as e:
        logger.debug(f'No HTTP request context available, falling back to environment variables: {e}')
    except Exception as e:  # noqa: BLE001
        logger.error(
            f'Unexpected error retrieving Jenkins auth from request, falling back to environment variables: {e}'
        )

    # Checked on the merged values: e.g. username from env and password from a header is a valid pair.
    # Exactly one of username/password is almost always a config typo, so it fails instead of going anonymous.
    if not jenkins_url or bool(jenkins_username) != bool(jenkins_password):
        msg = (
            'Jenkins connection details are incomplete: the URL is required, '
            'and username and password must be provided together or not at all. '
            'Please provide them via x-jenkins-* headers '
            'or CLI arguments (--jenkins-url, --jenkins-username, --jenkins-password).'
        )
        raise ValueError(msg)

    if not jenkins_username:
        logger.info(f'No Jenkins credentials provided, accessing {jenkins_url} anonymously')

    logger.info(
        f'Creating Jenkins client with url: '
        f'{jenkins_url}, username: {jenkins_username}, timeout: {jenkins_timeout}, verify_ssl: {jenkins_verify_ssl}'
    )

    ctx.session.jenkins = Jenkins(
        url=jenkins_url,
        username=jenkins_username,
        password=jenkins_password,
        timeout=jenkins_timeout,
        verify_ssl=jenkins_verify_ssl,
    )

    return ctx.session.jenkins
