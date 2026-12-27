"""Trusted execution context; model/tool arguments cannot grant approvals."""
from contextvars import ContextVar
from functools import wraps
from inspect import signature

approval_id = ContextVar("safety_approval_id", default=None)
actor = ContextVar("safety_actor", default="user")


def guarded(action):
    """Check before opening the business transaction, including direct service calls."""
    def decorate(method):
        sig = signature(method)
        @wraps(method)
        async def wrapped(self, *args, **kwargs):
            from assistant.services.safety import SafetyControlService
            bound = sig.bind(self, *args, **kwargs)
            bound.apply_defaults()
            payload = {k: v for k, v in bound.arguments.items() if k != "self"}
            await SafetyControlService(self._sessions).require(action=action, payload=payload)
            return await method(self, *args, **kwargs)
        return wrapped
    return decorate
