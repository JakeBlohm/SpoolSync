import asyncio

from spoolsync import port80


def test_forwards_bytes():
    async def run():
        async def echo(r, w):
            w.write(b"got:" + await r.read(100))
            await w.drain()
            w.close()

        target = await asyncio.start_server(echo, "127.0.0.1", 0)
        tport = target.sockets[0].getsockname()[1]
        fwd = await port80.start(0, tport, "127.0.0.1")
        fport = fwd.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", fport)
        w.write(b"GET /")
        await w.drain()
        w.write_eof()
        data = await r.read(100)
        fwd.close(); target.close()
        return data

    assert asyncio.run(run()) == b"got:GET /"


def test_bind_failure_is_quiet():
    async def run():
        a = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = a.sockets[0].getsockname()[1]
        res = await port80.start(port, 1, "127.0.0.1")
        a.close()
        return res
    assert asyncio.run(run()) is None
