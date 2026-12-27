"""Keeps other websites from using quip.

Listening on 127.0.0.1 only blocks other computers. A website open in the user's
own browser can still send requests here, because the browser runs locally.
"""

from aiohttp import web

LOCAL_HOSTS = {"127.0.0.1", "localhost"}


@web.middleware
async def reject_other_websites(request, handler):
    # A website can point its own domain at 127.0.0.1 (DNS rebinding), but the
    # browser still sends that domain as the host
    if request.host.split(":")[0] not in LOCAL_HOSTS:
        raise web.HTTPForbidden(text="Unknown host")

    # Browsers say which site a POST came from, and pages can't fake it. Comparing
    # it with the host also works behind the Vite dev server.
    origin = request.headers.get("Origin")
    if origin is not None and origin != f"http://{request.host}":
        raise web.HTTPForbidden(text="Requests from other websites aren't allowed")

    # Other sites can't send JSON without asking permission first, which we never give
    if request.method == "POST" and request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType(text="Expected application/json")

    return await handler(request)
