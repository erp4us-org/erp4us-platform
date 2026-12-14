"""TCP bridges for Registry, which accepts only literal loopback owner and model sockets.

Usage: bridge.py LISTEN_HOST:PORT=TARGET_HOST:PORT ...  Bytes are copied, never inspected;
TLS to the model gateway passes through unchanged and is verified by Registry.
"""

import asyncio
import sys


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


def handler(host, port):
    async def connect(client_reader, client_writer):
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
        except (OSError, asyncio.TimeoutError):
            client_writer.close()
            return
        await asyncio.gather(pipe(client_reader, writer), pipe(reader, client_writer))
    return connect


def split(address):
    host, _, port = address.rpartition(":")
    return host, int(port)


async def main(routes):
    servers = []
    for route in routes:
        listen, _, target = route.partition("=")
        servers.append(await asyncio.start_server(handler(*split(target)), *split(listen)))
    await asyncio.gather(*(server.serve_forever() for server in servers))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: bridge.py LISTEN=TARGET ...")
    asyncio.run(main(sys.argv[1:]))
