#!/usr/bin/env python3
"""Локальный SOCKS5-сервер для проверки режима «SOCKS5» в панели.

Запуск:  python tools/fake_socks5.py --port 1080
Потом в «Настройки → Сеть» выберите SOCKS5 и адрес 127.0.0.1:1080.

Сервер принимает CONNECT без авторизации, печатает каждое соединение и по
умолчанию пересылает трафик дальше, так что весь путь панель → прокси → Telegram
проверяется по-настоящему. Флаг --dry отвечает «успех» и закрывает соединение,
не выходя в сеть: удобно проверять только связку панели с прокси.
Базу данных скрипт не трогает.
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import struct
import sys

VERSION = 5
CMD_CONNECT = 1
ATYP_IPV4, ATYP_DOMAIN, ATYP_IPV6 = 1, 3, 4
REPLY_OK = b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00"
REPLY_FAIL = b"\x05\x05\x00\x01\x00\x00\x00\x00\x00\x00"


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Переслать данные в одну сторону, пока соединение живо."""
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        writer.close()


async def _target(reader: asyncio.StreamReader) -> tuple[str, int] | None:
    """Прочитать адрес из запроса CONNECT; None, если запрос не поддерживается."""
    version, command, _, atyp = await reader.readexactly(4)
    if version != VERSION or command != CMD_CONNECT:
        return None
    if atyp == ATYP_IPV4:
        host = socket.inet_ntoa(await reader.readexactly(4))
    elif atyp == ATYP_DOMAIN:
        size = (await reader.readexactly(1))[0]
        host = (await reader.readexactly(size)).decode("idna")
    elif atyp == ATYP_IPV6:
        host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
    else:
        return None
    (port,) = struct.unpack("!H", await reader.readexactly(2))
    return host, port


def make_handler(dry: bool, log):
    """Собрать обработчик подключений."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            header = await reader.readexactly(2)
            await reader.readexactly(header[1])
            writer.write(b"\x05\x00")
            target = await _target(reader)
            if target is None:
                writer.write(REPLY_FAIL)
                return
            log(f"CONNECT {target[0]}:{target[1]}")
            if dry:
                writer.write(REPLY_OK)
                await writer.drain()
                return
            try:
                up_reader, up_writer = await asyncio.wait_for(
                    asyncio.open_connection(*target), timeout=10
                )
            except (OSError, TimeoutError):
                writer.write(REPLY_FAIL)
                return
            writer.write(REPLY_OK)
            await writer.drain()
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    return handle


async def serve(host: str, port: int, dry: bool, log=print) -> asyncio.AbstractServer:
    """Запустить сервер и вернуть его (порт 0 — свободный, смотрите server.sockets)."""
    return await asyncio.start_server(make_handler(dry, log), host, port)


async def main_async(args: argparse.Namespace) -> None:
    server = await serve(args.host, args.port, args.dry)
    bound = server.sockets[0].getsockname()  # type: ignore[index]
    mode = "без выхода в сеть (--dry)" if args.dry else "с пересылкой"
    print(f"SOCKS5 слушает {bound[0]}:{bound[1]}, {mode}. Остановка: Ctrl+C", flush=True)
    async with server:
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Локальный SOCKS5 для проверки панели")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1080)
    parser.add_argument("--dry", action="store_true", help="не выходить в сеть")
    try:
        asyncio.run(main_async(parser.parse_args()))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
