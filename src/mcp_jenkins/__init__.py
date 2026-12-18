import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import click
from dotenv import find_dotenv, load_dotenv
from loguru import logger
from requests import PreparedRequest
from requests.exceptions import RequestException

from mcp_jenkins.toolsets import resolve_tool_names, resolve_toolsets

try:
    LOG_DIR = Path.home() / '.mcp_jenkins'
    logger.add(LOG_DIR / 'log.log', rotation='10 MB')
except Exception as e:  # noqa: BLE001
    logger.error(f'Failed to set up logger directory: {e}')

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _load_env_file(ctx: click.Context, param: click.Parameter, value: str | None) -> str | None:  # noqa: ARG001
    # Eager so JENKINS_* variables from the file are visible to the other options' envvar lookups below.
    # find_dotenv(usecwd=True) is used instead of load_dotenv()'s own discovery, which locates the
    # .env file relative to the caller's source file rather than the current working directory.
    load_dotenv(dotenv_path=value or find_dotenv(usecwd=True))
    return value


def _validate_fixed_target_url(url: str) -> None:
    error = '--fixed-target requires an absolute HTTPS Jenkins base URL without credentials, a query, or a fragment.'
    try:
        parts = urlsplit(url)
        # Check that the URL is also usable by the HTTP client before starting the server.
        PreparedRequest().prepare_url(url, None)
        port = parts.port
    except (ValueError, RequestException) as exc:
        raise click.BadParameter(error, param_hint='--jenkins-url') from exc

    if (
        parts.scheme != 'https'
        or not parts.hostname
        or parts.username is not None
        or port == 0
        or any(char.isspace() or not char.isprintable() or char in '\\?#' for char in url)
    ):
        raise click.BadParameter(error, param_hint='--jenkins-url')


def _validate_fixed_target(url: str, username: str | None, transport: str, *, verify_ssl: bool) -> None:
    if transport != 'streamable-http':
        msg = '--fixed-target requires --transport streamable-http.'
        raise click.UsageError(msg)
    _validate_fixed_target_url(url)
    if not username or not username.strip():
        msg = '--fixed-target requires --jenkins-username or JENKINS_USERNAME.'
        raise click.UsageError(msg)
    if not verify_ssl:
        msg = '--fixed-target requires Jenkins TLS verification.'
        raise click.UsageError(msg)


@click.command()
@click.option(
    '--env-file',
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    is_eager=True,
    expose_value=False,
    callback=_load_env_file,
    help='Path to a .env file to load configuration from. If omitted, a .env file in the current '
    'directory (or a parent directory) is loaded automatically if present.',
)
@click.option('--jenkins-url', required=False, envvar='JENKINS_URL')
@click.option('--jenkins-username', required=False, envvar='JENKINS_USERNAME')
@click.option('--jenkins-password', required=False, envvar='JENKINS_PASSWORD')
@click.option('--jenkins-timeout', default=5, envvar='JENKINS_TIMEOUT')
@click.option(
    '--fixed-target',
    is_flag=True,
    help='Use a configured HTTPS Jenkins URL, username, and a token header on every Streamable HTTP request.',
)
@click.option(
    '--jenkins-verify-ssl/--no-jenkins-verify-ssl',
    default=True,
    envvar='JENKINS_VERIFY_SSL',
    help='Whether to verify SSL certificates, default is True',
)
@click.option(
    '--read-only',
    default=False,
    is_flag=True,
    help='Whether to run in read-only mode, default is False',
)
@click.option(
    '--toolsets',
    envvar='JENKINS_TOOLSETS',
    help='Comma-separated toolsets to enable, such as ci or ci,artifacts. Defaults to all.',
)
@click.option(
    '--include-tools',
    envvar='JENKINS_INCLUDE_TOOLS',
    help='Comma-separated tool names to add to the selected toolsets.',
)
@click.option(
    '--enabled-tools',
    envvar='JENKINS_ENABLED_TOOLS',
    help='Comma-separated tool names to enable. Combines with --toolsets and --read-only.',
)
@click.option(
    '--tool-regex',
    default='',
    help='(Deprecated) Regex pattern to enable specific tools',
)
@click.option(
    '--jenkins-session-singleton/--no-jenkins-session-singleton',
    default=True,
    help='In the same session, does it share the Jenkins request instance, '
    'significantly reducing the number of instantiations and crumb requests',
)
@click.option(
    '--transport',
    type=click.Choice(['stdio', 'sse', 'streamable-http']),
    default='stdio',
)
@click.option(
    '--host',
    default='0.0.0.0',
    help='Host to bind to for SSE or Streamable HTTP transport',
)  # noqa: S104
@click.option(
    '--allowed-host',
    'allowed_hosts',
    multiple=True,
    help='Allowed HTTP Host, including port; repeat to build the list.',
)
@click.option(
    '--allowed-origin', 'allowed_origins', multiple=True, help='Allowed HTTP Origin; repeat to build the list.'
)
@click.option(
    '--proxy-headers/--no-proxy-headers', default=True, help='Trust forwarded headers from Uvicorn trusted proxies.'
)
@click.option(
    '--port',
    default=9887,
    help='Port to listen on for SSE or Streamable HTTP transport',
)
def main(
    jenkins_url: str | None,
    jenkins_username: str | None,
    jenkins_password: str | None,
    jenkins_timeout: int,
    fixed_target: bool,  # noqa: FBT001
    jenkins_verify_ssl: bool,  # noqa: FBT001
    read_only: bool,  # noqa: FBT001
    toolsets: str | None,
    include_tools: str | None,
    enabled_tools: str | None,
    tool_regex: str,
    jenkins_session_singleton: bool,  # noqa: FBT001
    transport: str,
    host: str,
    allowed_hosts: tuple[str, ...],
    allowed_origins: tuple[str, ...],
    proxy_headers: bool,  # noqa: FBT001
    port: int,
) -> None:
    from mcp_jenkins.core.transport_security import authority, origin

    try:
        for value in allowed_hosts:
            authority(value)
        for value in allowed_origins:
            origin(value)
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc

    try:
        tool_names = resolve_toolsets(toolsets)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint='--toolsets') from exc

    try:
        included_names = resolve_tool_names(include_tools)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint='--include-tools') from exc

    try:
        enabled_names = resolve_tool_names(enabled_tools)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint='--enabled-tools') from exc

    if tool_names is not None and included_names is not None:
        tool_names |= included_names
    if enabled_names is not None:
        tool_names = enabled_names if tool_names is None else tool_names & enabled_names

    if jenkins_url:
        os.environ['jenkins_url'] = jenkins_url
    if jenkins_username:
        os.environ['jenkins_username'] = jenkins_username
    if fixed_target:
        _validate_fixed_target(jenkins_url or '', jenkins_username, transport, verify_ssl=jenkins_verify_ssl)
    elif jenkins_password:
        os.environ['jenkins_password'] = jenkins_password

    os.environ['jenkins_fixed_target'] = str(fixed_target).lower()
    os.environ['jenkins_timeout'] = str(jenkins_timeout)
    os.environ['jenkins_verify_ssl'] = str(jenkins_verify_ssl).lower()
    os.environ['jenkins_session_singleton'] = str(jenkins_session_singleton).lower()

    from mcp_jenkins.server import mcp

    mcp.allowed_hosts = allowed_hosts or None
    mcp.allowed_origins = allowed_origins

    if tool_names is not None or read_only:
        mcp.disable(components={'tool'})
        if tool_names is None or tool_names:
            mcp.enable(names=tool_names, tags={'read'} if read_only else None, components={'tool'})

    if tool_regex:
        logger.warning('The [--tool-regex] option is deprecated and will be removed in future versions.')

    if transport == 'stdio':
        asyncio.run(mcp.run_async(transport=transport))
    elif transport in ('sse', 'streamable-http'):
        kwargs = {} if proxy_headers else {'uvicorn_config': {'proxy_headers': False}}
        asyncio.run(mcp.run_async(transport=transport, host=host, port=port, **kwargs))


if __name__ == '__main__':
    main()
