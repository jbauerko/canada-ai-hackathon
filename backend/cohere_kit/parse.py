"""Document-image parsing, adapted from Stage 2's parse_page."""
from .client import InvalidResponse, REQUEST_OPTIONS, call, get_client, image_data


def parse_page(data, mime, *, model, timeout=60):
    response = call("document OCR", lambda: get_client(timeout).parse(
        model=model, document={"type": "image_url", "image_url": image_data(data, mime)},
        output_format="markdown", request_options=REQUEST_OPTIONS,
    ), retry_timeout=True)
    if response.finish_reason == "MAX_TOKENS":
        raise InvalidResponse("Cohere document OCR truncated the page")
    return "\n\n".join(page.markdown.content.strip() for page in response.pages
                       if page.type == "markdown" and page.markdown.content.strip())
