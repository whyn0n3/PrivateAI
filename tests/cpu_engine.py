"""Run an isolated real llama.cpp CPU preflight with a 1.2 MB public fixture."""
import asyncio
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import httpx

from server.inference import Inference


IMAGE = 'ghcr.io/ggml-org/llama.cpp@sha256:7749304db2a3d77d469eaebd7c7d094a54e132ad3e060955531bca4cdcba0373'
URL = 'https://huggingface.co/ggml-org/models/resolve/499bc8821c6b12b4e53c5bffcb21ec206f212d81/tinyllamas/stories260K.gguf'
SHA256 = '270cba1bd5109f42d03350f60406024560464db173c0e387d91f0426d3bd256d'


async def verify(url):
    os.environ.update(PRIVATEAI_INFERENCE='llama.cpp', PRIVATEAI_MODEL='fixture', PRIVATEAI_CONTEXT='512',
                      PRIVATEAI_ENGINE_URL=url)
    engine = Inference()
    try:
        async with asyncio.timeout(35):
            while not await engine.ready():
                await asyncio.sleep(.3)
        messages = [{'role': 'user', 'content': 'Once upon a time'}]
        context = await engine.fit_chat(messages, 16, False)
        timings = {}
        answer = ''.join([part async for part in engine.fragments(context, 0.2, 16, timings=timings)])
        assert answer.strip() and timings['tokens_per_second'] > 0 and await engine.residency() == 'loaded'
        async with asyncio.timeout(25):
            while await engine.residency() != 'sleeping':
                await asyncio.sleep(.5)
        assert await engine.ready() and await engine.residency() == 'sleeping'
        context = await engine.fit_chat(messages, 16, False)
        assert ''.join([part async for part in engine.fragments(context, 0.2, 16)]).strip()
        print('CPU b12921: real token count, SSE, unload, non-waking readiness and reload verified')
    finally:
        await engine.client.aclose()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        model = Path(tmp)/'fixture.gguf'
        with httpx.stream('GET', URL, follow_redirects=True, timeout=60) as response, model.open('wb') as stream:
            response.raise_for_status()
            for data in response.iter_bytes(65536):
                if stream.tell() + len(data) > 1185376:
                    raise ValueError('Unexpected fixture size')
                stream.write(data)
        with model.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != SHA256:
                raise ValueError('Unexpected fixture hash')
        name = 'privateai-cpu-' + uuid4().hex[:12]
        subprocess.run(['docker', 'run', '-d', '--name', name, '-p', '127.0.0.1::8080',
                        '--mount', f'type=bind,source={model},target=/fixture.gguf,readonly', IMAGE,
                        '-m', '/fixture.gguf', '--alias', 'fixture', '-c', '512', '-np', '1', '--host', '0.0.0.0',
                        '--port', '8080', '--sleep-idle-seconds', '4', '--chat-template', 'chatml'], check=True)
        try:
            binding = subprocess.check_output(['docker', 'port', name, '8080/tcp'], text=True).strip()
            asyncio.run(verify('http://' + binding))
        finally:
            subprocess.run(['docker', 'rm', '-f', name], check=True)


if __name__ == '__main__':
    main()
