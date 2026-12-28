# MCP Jenkins
[![Tests](https://github.com/hillemacher/mcp-jenkins/actions/workflows/test.yml/badge.svg)](https://github.com/hillemacher/mcp-jenkins/actions/workflows/test.yml)
![License](https://img.shields.io/github/license/hillemacher/mcp-jenkins)

MCP Jenkins exposes Jenkins operations through the Model Context Protocol (MCP). This repository is a fork of [the upstream MCP Jenkins project](https://github.com/lanbaoshen/mcp-jenkins).

## Installation

The fork publishes its releases as container images on GHCR. Pull a specific release with:

```sh
docker pull ghcr.io/hillemacher/mcp-jenkins:4.0.0
docker run --rm -p 127.0.0.1:9887:9887 ghcr.io/hillemacher/mcp-jenkins:4.0.0 --transport streamable-http
```

The `:latest` tag tracks the most recent fork release. The upstream Python package is available separately on [PyPI](https://pypi.org/project/mcp-jenkins/).

## Line Arguments

The command examples use the executable from this fork. To run it from a source checkout, use `uv run mcp-jenkins`.

When using command line arguments, you can specify the Jenkins server details as follows:

```shell
# Simple streamable-http example
mcp-jenkins --transport streamable-http
```

| Argument                                                     | Description                                                                                                     | Required |
|--------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|----------|
| `--env-file`                                                 | Path to a `.env` file to load configuration from. See [Environment Variables / .env file](#environment-variables--env-file) below. | No       |
| `--fixed-target`                                             | For Streamable HTTP, require a server-configured HTTPS Jenkins URL and username and an API token on each request. See [Fixed-target mode](#fixed-target-mode). | No       |
| `--jenkins-url`                                              | The URL of the Jenkins server. (Http app can set it via headers `x-jenkins-url`)                                | No       |
| `--jenkins-username`                                         | The username for Jenkins authentication. (Http app can set it via headers `x-jenkins-username`) Set it together with the password, or leave both unset to access Jenkins anonymously. | No       |
| `--jenkins-password`                                         | The password or API token for Jenkins authentication. (Http app can set it via headers `x-jenkins-password`) Set it together with the username, or leave both unset to access Jenkins anonymously: what the server can then do is decided by the anonymous user's permissions in Jenkins. | No       |
| `--jenkins-timeout`                                          | Timeout for Jenkins API requests in seconds. Default is `5` seconds.                                            | No       |
| `--jenkins-verify-ssl/--no-jenkins-verify-ssl`               | Whether to verify SSL certificates when connecting to Jenkins. Default is to verify.                            | No       |
| `--jenkins-session-singleton/--no-jenkins-session-singleton` | Whether to use a singleton Jenkins client for all requests in the same session. Default is True.                | No       |
| `--read-only`                                                | Whether to enable read-only mode. Default is False                                                              | No       |
| `--toolsets`                                                 | Comma-separated [toolsets](#toolsets) to enable. Defaults to `all`.                                             | No       |
| `--include-tools`                                            | Comma-separated [individual tool names](#individual-tools) to add to selected toolsets.                        | No       |
| `--enabled-tools`                                            | Comma-separated [individual tool names](#individual-tools) to enable.                                          | No       |
| `--transport`                                                | Transport method to use for communication. Options are `stdio`, `sse` or `streamable-http`. Default is `stdio`. | No       |
| `--host`                                                     | Host address for `streamable-http` transport. Default is `0.0.0.0`                                              | No       |
| `--port`                                                     | Port number for `streamable-http` transport. Default is `9887`.                                                 | No       |
| `--allowed-host`                                             | Allowed Streamable HTTP Host authority, including port; repeat for each value. Replaces the loopback defaults. | No |
| `--allowed-origin`                                           | Allowed Streamable HTTP Origin; repeat for each value. The default allows no supplied Origin. | No |
| `--proxy-headers/--no-proxy-headers`                         | Enable or disable Uvicorn's forwarded-header processing. Default is enabled for Uvicorn's trusted proxies. | No |

## Environment Variables / .env file

Instead of passing credentials on the command line, you can set them as environment variables, or put them in a `.env` file:

```
JENKINS_URL=https://jenkins.example.com
JENKINS_USERNAME=alice
JENKINS_PASSWORD=xxxx
JENKINS_TIMEOUT=5
JENKINS_VERIFY_SSL=true
```

If a `.env` file is present in the current directory (or a parent directory), it is loaded automatically — no flag needed:
```shell
mcp-jenkins --transport streamable-http
```

To load a `.env` file from a specific location, use `--env-file`:
```shell
mcp-jenkins --env-file /path/to/.env --transport streamable-http
```

CLI options take precedence over environment variables, which take precedence over values from the `.env` file.

## Fixed-target mode

Start the server with `--transport streamable-http --fixed-target` and configure the Jenkins HTTPS base URL and username with `--jenkins-url` and `--jenkins-username` or `JENKINS_URL` and `JENKINS_USERNAME`. The URL can include a Jenkins context path, such as `https://ci.example.com/jenkins`. TLS certificate verification must be enabled.

Send the Jenkins API token for that username in `X-Jenkins-Password` on every `/mcp` request, including initialization and tool discovery. The server returns `401` if the token is missing or blank and `400` for duplicate token headers or any `X-Jenkins-URL` or `X-Jenkins-Username` header. Each request that calls Jenkins gets its own client. The server ignores `--jenkins-password`, `JENKINS_PASSWORD`, and the session singleton setting in this mode. `/healthz` remains available without credentials.

Jenkins redirects must stay on the configured HTTPS origin, with the same hostname and effective port. Each allowed hop uses the current request's token. Artifact downloads that redirect to a separate host fail in fixed-target mode.

See the [read-only Docker example](docker/DOCKER.md#fixed-target-streamable-http-behind-a-reverse-proxy) for authenticating MCP callers at a reverse proxy and injecting the token.

### Streamable HTTP Host and Origin policy

Streamable HTTP checks the inbound `Host` on all HTTP routes, including `/healthz`. By default it accepts `localhost`, `127.0.0.1`, and `[::1]` with any port. Use repeated `--allowed-host` options to replace this default with exact host and port entries; a hostname without a port matches only a Host without a port. A missing or unexpected Host is rejected. Requests without an `Origin` are accepted; a supplied Origin is rejected with HTTP 403 unless it matches a repeated `--allowed-origin` option by scheme, host, and effective port. This applies in both regular and fixed-target modes.

For direct loopback use with the default Host allowlist and no permitted browser origins:

```bash
FASTMCP_STATELESS_HTTP=true FASTMCP_JSON_RESPONSE=true mcp-jenkins \
  --transport streamable-http --fixed-target --read-only \
  --jenkins-url https://jenkins.example.com --jenkins-username ci-reader \
  --host 127.0.0.1 --port 9004 --no-proxy-headers
```

Supply the real Jenkins URL and username. Fixed-target requests still require `X-Jenkins-Password` on each MCP request. No `--allowed-origin` options means every supplied Origin is rejected. Uvicorn normally processes `X-Forwarded-For` and `X-Forwarded-Proto` from trusted peers (by default loopback); `--no-proxy-headers` disables that processing. Behind a proxy, configure trusted proxies and ensure it forwards the intended Host header. A container health probe must use an allowed Host.

## Configuration and Usage

Choose the transport in your MCP client and configure the corresponding endpoint:

- **Streamable HTTP** uses `http://localhost:9887/mcp` for a local server.
- **SSE** uses `http://localhost:9887/sse` for a local server started with `--transport sse`.
- **stdio** launches the locally installed `mcp-jenkins --transport stdio` command. Pass Jenkins connection settings through the client's environment configuration.

When upgrading a remote Streamable HTTP deployment to 4.0.0, configure the exact Host authority forwarded by the proxy using `--allowed-host`. If a browser sends an Origin, configure it with `--allowed-origin`. Ensure health probes also send an allowed Host.

## Health Check Endpoint

When running with `--transport streamable-http` or `--transport sse`, the server exposes a plain HTTP liveness endpoint:

```
GET /healthz  ->  200 OK
```

With an allowed Host and Origin, it returns `200` and bypasses the `x-jenkins-*` auth headers, so it is safe to use directly as a Kubernetes liveness/readiness probe without any Jenkins credentials. Example probe:

```yaml
livenessProbe:
  httpGet:
    path: /healthz
    port: 9887
  initialDelaySeconds: 5
  periodSeconds: 10
```

Note: this is a liveness check only — it does not verify connectivity to the upstream Jenkins server.

## Toolsets

Select toolsets to reduce the tool definitions sent to MCP clients. `ci` enables `jobs,builds,queue`
(17 tools). Add `--read-only` to restrict the selection to read tools (14 in `ci`).

```shell
mcp-jenkins --toolsets ci,artifacts --read-only
JENKINS_TOOLSETS=ci mcp-jenkins --transport streamable-http
```

`JENKINS_TOOLSETS` can also be set in `.env`. If neither the CLI nor `JENKINS_TOOLSETS` supplies a
selection, the server uses `all` and enables every toolset. Names are case-sensitive, and invalid
entries cause a startup error. The selection applies to tool discovery and tool calls on every transport.

### Individual Tools

Use `--enabled-tools` or `JENKINS_ENABLED_TOOLS` to select exact names from [Available Tools](#available-tools).
The flag takes precedence over the environment variable, which can also be set in `.env`. Names are
case-sensitive. Surrounding whitespace and duplicate names are ignored, and unknown names or empty
list entries cause a startup error. An unset or empty environment variable applies no per-tool filter.

```shell
mcp-jenkins --enabled-tools get_build,get_build_console_output
JENKINS_ENABLED_TOOLS=get_build,stop_build mcp-jenkins --toolsets ci --read-only
```

The second example exposes only `get_build`. Filters with no tools in common expose an empty tool list.

To add individual tools to selected toolsets, use `--include-tools` or `JENKINS_INCLUDE_TOOLS`.
This uses the same name validation and configuration precedence as `--enabled-tools`.

```shell
mcp-jenkins --toolsets builds --include-tools get_queue_item --read-only
```

This exposes the read tools in `builds` plus `get_queue_item`. The server adds the named tools to the
selected toolsets first, then applies `--enabled-tools` and `--read-only` to both discovery and calls.
If the base selection is `all` or no toolsets are specified, it already includes every tool name.

## Available Tools

| Toolset | Tool | Description |
| --- | --- | --- |
| `jobs` | `get_all_items` | Get all items in Jenkins. |
| `jobs` | `get_item` | Get a specific item by name. |
| `jobs` | `query_items` | Query items based on pattern. |
| `jobs` | `get_item_parameters` | Get the parameters of a specific item. |
| `builds` | `build_item` | Build a item. |
| `builds` | `get_running_builds` | Get all currently running builds in Jenkins. |
| `builds` | `get_build` | Get a specific build by job name and build number. |
| `builds` | `get_build_details` | Get build trigger causes and a bounded preview of recorded SCM changes. |
| `builds` | `get_build_scripts` | Get scripts associated with a specific build. |
| `builds` | `get_build_console_output` | Get the console output of a specific build. |
| `builds` | `get_build_parameters` | Get the parameters of a specific build. |
| `builds` | `get_build_test_report` | Get the test report of a specific build. |
| `builds` | `get_build_test_failures` | Get the failing tests of a specific build. |
| `builds` | `stop_build` | Stop a specific build by job name and build number. |
| `queue` | `get_all_queue_items` | Get all queue items in Jenkins. |
| `queue` | `get_queue_item` | Get a specific queue item by ID. |
| `queue` | `cancel_queue_item` | Cancel a specific queue item by ID. |
| `artifacts` | `get_all_build_artifacts` | List the artifacts of a specific build. |
| `artifacts` | `get_build_artifact` | Download an artifact from a specific build. |
| `artifacts` | `get_build_artifact_url` | Get the direct URL of an artifact from a specific build. |
| `pipeline_inputs` | `get_pending_inputs` | Get the pending input steps of a build paused for input. |
| `pipeline_inputs` | `submit_input` | Proceed with or abort a pipeline input step of a build. |
| `job_config` | `get_item_config` | Get the configuration of a specific item. |
| `job_config` | `set_item_config` | Set the configuration of a specific item. |
| `nodes` | `get_all_nodes` | Get all nodes in Jenkins. |
| `nodes` | `get_node` | Get a specific node by name. |
| `nodes` | `get_node_config` | Get the configuration of a specific node. |
| `nodes` | `set_node_config` | Set the configuration of a specific node. |
| `views` | `get_all_views` | Get the configuration of a specific view. |
| `views` | `get_view` | Get a specific view by name. |
| `plugins` | `get_all_plugins` | Get all installed plugins. |
| `plugins` | `get_plugin` | Get a specific plugin by short name. |
| `plugins` | `get_plugins_with_problems` | Get plugins with problems (missing dependencies, version mismatch, etc.). |
| `plugins` | `get_plugins_with_backup` | Get plugins that can be downgraded. |
| `plugins` | `get_plugins_with_updates` | Get plugins that have available updates. |
| `plugins` | `get_plugin_dependency_graph` | Get dependency graph for a plugin in Graphviz format. |
| `script_console` | `run_groovy_script` | Execute an arbitrary Groovy script on Jenkins. |

`get_build_details` takes a job full name and an optional build number. It uses the latest build when the
number is omitted. It returns up to 100 causes from the first 100 actions, and up to 50 commits across
the first 20 change sets in Jenkins order. The `causesTruncated`, `changeSetsTruncated`, and `textTruncated`
flags indicate when the preview hit a limit. Individual text fields are capped at 1,000 characters.
Empty lists mean Jenkins supplied no records for that part of the preview. Jenkins request failures
surface as tool errors. The tool is available in `builds` and `ci` with `--read-only`.

Note: `get_pending_inputs` reads the `wfapi` endpoint served by the `pipeline-rest-api` plugin (bundled with
`pipeline-stage-view`). `submit_input` only needs that plugin when `input_id` is omitted — pass `input_id`
explicitly and it works on any Jenkins with the `pipeline-input-step` plugin.

## Contributing
[CONTRIBUTING.md](CONTRIBUTING.md)

## License
Licensed under MIT - see [LICENSE](LICENSE) file. This is not an official Jenkins product.

## Star History
[![Star History Chart](https://api.star-history.com/svg?repos=lanbaoshen/mcp-jenkins&type=Date)](https://www.star-history.com/#lanbaoshen/mcp-jenkins&Date)
