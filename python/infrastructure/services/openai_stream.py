"""Lectura de respuestas SSE en streaming compatibles con OpenAI."""

import json
import time


def read_stream(response, on_partial, timeout):
    deadline = time.monotonic() + timeout
    text = ''
    for raw in response:
        if time.monotonic() >= deadline:
            raise TimeoutError('Se agotó el presupuesto del stream')
        line = raw.decode('utf-8').strip()
        if not line.startswith('data:'):
            continue
        data = line[5:].strip()
        if data == '[DONE]':
            break
        choices = json.loads(data).get('choices', [])
        if not choices:
            continue
        piece = choices[0].get('delta', {}).get('content') or ''
        if piece:
            text += piece
            on_partial(text)
    if not text.strip():
        raise ValueError('El stream devolvió una respuesta vacía')
    return text.strip()
