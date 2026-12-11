"""Chat using the shared Stage 2 client contract."""
from .client import call, get_client, request_options, text_of


def ask(message, *, model, system=None, operation="chat", **kwargs):
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": message})
    return complete(messages, model=model, operation=operation, **kwargs)


def complete(messages, *, model, operation="chat", timeout=45, retry_timeout=False, **kwargs):
    response = call(operation, lambda: get_client(timeout).chat(
        model=model, messages=messages, request_options=request_options(), **kwargs,
    ), retry_timeout=retry_timeout)
    return text_of(response)
