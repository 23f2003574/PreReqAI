"""Opt-in validation of real responses against the documented models (backend/api/schemas.py): PREREQAI_VALIDATE_RESPONSES=1.

Off by default (a body is never reshaped or refused in normal use). When on, a 200 JSON body of a modelled route is validated before it is sent; a body that does not match its model is replaced by a 500 failure envelope
(stage `response_validation`) that names the route and, for each problem, the field's location and the kind of error, never the value: a diagnostic that cannot leak learner data. It is meant for tests, CI and staging."""
from typing import Any
import json
import logging
import os

from pydantic import ValidationError

ENV = "PREREQAI_VALIDATE_RESPONSES"
_log = logging.getLogger("prereqai.contract")


def enabled():
    return (os.environ.get(ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def problems(error):
    """[{location, type}] of a ValidationError: where and what, never the offending value."""
    return [{"location": ".".join(str(part) for part in item["loc"]), "type": item["type"]} for item in error.errors(include_input=False, include_url=False)][:20]


def check(model, body):
    """None when `body` (bytes) matches `model`, else the list of problems."""
    try:
        model.model_validate(json.loads(body))
    except ValidationError as error:
        return problems(error)
    except ValueError:
        return [{"location": "", "type": "not_json"}]
    return None


class ResponseValidationMiddleware:
    """A pure ASGI middleware that buffers only the modelled 200 JSON responses, and only while the switch is on."""

    def __init__(self, app, models=None):
        self.app = app
        self._models = models

    def models(self):
        if self._models is None:
            from backend.api.schemas import SUCCESS_MODELS

            self._models = SUCCESS_MODELS
        return self._models

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not enabled():
            return await self.app(scope, receive, send)
        held: dict[str, Any] = {"start": None, "chunks": [], "model": None}

        async def intercept(message):
            if message["type"] == "http.response.start":
                route = getattr(scope.get("route"), "path", None)
                model = self.models().get((scope["method"].lower(), route))
                type_ok = any(k.lower() == b"content-type" and b"json" in v.lower() for k, v in message.get("headers", []))
                if model is not None and message["status"] == 200 and type_ok:
                    held["start"], held["model"], held["route"] = message, model, route
                    return
                return await send(message)
            if held["start"] is None:
                return await send(message)
            held["chunks"].append(message.get("body", b""))
            if message.get("more_body"):
                return None
            body = b"".join(held["chunks"])
            found = check(held["model"], body)
            if found is None:
                await send({**held["start"], "headers": [(k, v) for k, v in held["start"]["headers"] if k.lower() != b"content-length"] + [(b"content-length", str(len(body)).encode())]})
                return await send({"type": "http.response.body", "body": body})
            _log.error("response of %s does not match its model: %s", held["route"], found)
            failure = json.dumps({"status": "failure", "stage": "response_validation", "detail": f"The response of {scope['method']} {held['route']} does not match its documented model.",
                                  "error": {"type": "ResponseValidationError", "message": json.dumps(found)}, "hint": f"Fix the endpoint or backend/api/schemas.py; {ENV} is on.", "warnings": []}).encode()
            await send({"type": "http.response.start", "status": 500, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(failure)).encode())]})
            return await send({"type": "http.response.body", "body": failure})

        await self.app(scope, receive, intercept)
