"""The route that passes agents' model requests on to an LLM gateway.

See ``llm_gateways.py``.
"""

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from open_crypto_agent import llm_gateways
from open_crypto_agent.api import services
from open_crypto_agent.api.operations import require_local
from open_crypto_agent.secrets_store import NoSecretError, SecretError

router = APIRouter()

BAD_GATEWAY = 502


@router.api_route(
    "/api/llm/{name}/{path:path}",
    methods=["GET", "POST"],
    dependencies=[Depends(require_local)],
    include_in_schema=False,
)
async def pass_on(name: str, path: str, request: Request) -> Response:
    """Pass a model request on to the LLM gateway in the secret ``name``.

    Only from this machine: the harnesses run here. The answer streams back
    as it comes.
    """
    state = services(request)
    try:
        llm_gateways.check_path(path)
        target = llm_gateways.upstream(state.secrets.gateway(name))
    except NoSecretError as error:
        return JSONResponse(
            status_code=404, content=llm_gateways.error_body(str(error))
        )
    except SecretError as error:
        return JSONResponse(
            status_code=400, content=llm_gateways.error_body(str(error))
        )
    client = state.llm_client
    url = f"{target.base_url}/{path}"
    if request.url.query:
        url += f"?{request.url.query}"
    upstream_request = client.build_request(
        request.method,
        url,
        headers=llm_gateways.request_headers(request.headers, target),
        content=await request.body(),
    )
    try:
        answer = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as error:
        message = f"could not reach the LLM gateway {name!r}: {type(error).__name__}"
        return JSONResponse(
            status_code=BAD_GATEWAY, content=llm_gateways.error_body(message)
        )
    return StreamingResponse(
        answer.aiter_raw(),
        status_code=answer.status_code,
        headers=llm_gateways.response_headers(answer.headers),
        background=BackgroundTask(answer.aclose),
    )
