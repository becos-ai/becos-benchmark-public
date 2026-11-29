"""One fixed OpenRouter HTTPS request, no redirects/retries or access logging."""
from contextlib import contextmanager
import http.client
import json


def openrouter_forward(key):
    if not isinstance(key, str) or not key or any(c in key for c in '\r\n'):
        raise ValueError('Gateway upstream credential is unavailable')
    return _transport(key, 'openrouter.ai', 443, http.client.HTTPSConnection)


def _transport(key, host, port, connection_factory):
    """Dependency-injected wire transport; production target is not configurable."""
    @contextmanager
    def forward(body, timeout):
        connection = connection_factory(host, port, timeout=timeout)
        try:
            connection.request('POST', '/api/v1/chat/completions',
                               json.dumps(body, allow_nan=False).encode(),
                               {'Authorization': 'Bearer ' + key,
                                'Content-Type': 'application/json', 'Accept-Encoding': 'identity'})
            # HTTPConnection does not follow redirects or retry failed requests.
            yield connection.getresponse()
        finally:
            connection.close()
    return forward
