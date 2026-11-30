#!/usr/bin/env python3
"""Spike: проверка реального MTProto-транспорта для «Держателя».

Проверяет не HTTP до api.telegram.org, а настоящий DH-хендшейк MTProto
через Telethon. Это и есть preflight из ТЗ (AC: транспорт, а не DNS).

Режимы:
  direct   — TCP 443 напрямую до DC
  mtproxy  — MTProxy (tg-ws-proxy / любой MTProto-прокси), secret 32 hex
  socks5   — SOCKS5 (в этом режиме tg-ws-proxy работает без secret)

Примеры:
  python3 proxytest.py --mode direct
  python3 proxytest.py --mode mtproxy --host 127.0.0.1 --port 1080 --secret dd<32hex>
  python3 proxytest.py --mode socks5 --host 127.0.0.1 --port 1080
  python3 proxytest.py --all --secret dd<32hex>     # прогнать все варианты подряд

api_id/api_hash берутся из TG_API_ID/TG_API_HASH, иначе фиктивные:
для DH-хендшейка они не нужны, авторизация не выполняется.
Ничего не логирует из секретов: secret печатается маскированным.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

from telethon import TelegramClient
from telethon.network import ConnectionTcpFull
from telethon.network.connection import (
    ConnectionTcpMTProxyAbridged,
    ConnectionTcpMTProxyIntermediate,
    ConnectionTcpMTProxyRandomizedIntermediate,
)

API_ID = int(os.environ.get("TG_API_ID") or 1)
API_HASH = os.environ.get("TG_API_HASH") or "0" * 32


def mask(secret: str | None) -> str:
    if not secret:
        return "-"
    return secret[:4] + "…" + secret[-4:] + f" (len={len(secret)})"


def normalize_mtproxy_secret(raw: str) -> tuple[str, str]:
    """Возвращает (hex16, режим). dd/ee — префиксы формата tg://proxy.

    dd = случайный padding, поддерживается Telethon.
    ee = FakeTLS, Telethon его НЕ умеет — сообщаем явно.
    """
    s = raw.strip().lower()
    if s.startswith("dd"):
        return s[2:], "dd"
    if s.startswith("ee"):
        return s[2:], "ee"
    return s, "plain"


async def probe(label: str, client: TelegramClient, timeout: float) -> dict:
    started = time.monotonic()
    try:
        await asyncio.wait_for(client.connect(), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — спайк: интересен любой тип ошибки
        elapsed = time.monotonic() - started
        return {
            "label": label,
            "ok": False,
            "ms": int(elapsed * 1000),
            "error": f"{type(exc).__name__}: {exc}",
        }
    elapsed = time.monotonic() - started
    dc = None
    try:
        dc = client.session.dc_id if client.session else None
    except Exception:  # noqa: BLE001
        pass
    return {"label": label, "ok": True, "ms": int(elapsed * 1000), "dc": dc}


async def run_case(name: str, kwargs: dict, timeout: float) -> dict:
    client = TelegramClient(
        session=f"/tmp/spike-{name}-{os.getpid()}",
        api_id=API_ID,
        api_hash=API_HASH,
        timeout=timeout,  # type: ignore[arg-type]
        connection_retries=1,
        request_retries=1,
        **kwargs,
    )
    try:
        return await probe(name, client, timeout)
    finally:
        try:
            await client.disconnect()  # type: ignore[misc]
        except Exception:  # noqa: BLE001
            pass
        for suffix in ("", "-journal"):
            path = f"/tmp/spike-{name}-{os.getpid()}{suffix}"
            if os.path.exists(path):
                os.remove(path)


def cases(mode: str, host: str, port: int, secret: str | None, dc_ip: str | None) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    base: dict = {"connection": ConnectionTcpFull}
    if dc_ip:
        base["connection"] = type(
            "Conn", (ConnectionTcpFull,), {"dc_ipv4": dc_ip}
        )

    if mode in ("direct", "all"):
        out.append(("direct", dict(base)))

    if mode in ("mtproxy", "all") and secret:
        hex16, kind = normalize_mtproxy_secret(secret)
        proxy = (host, port, hex16)
        if kind == "ee":
            out.append(("mtproxy-ee", dict(base, proxy=proxy,
                                           connection=ConnectionTcpMTProxyRandomizedIntermediate)))
            out.append(("mtproxy-ee-note", {"_note": "FakeTLS (ee) не поддерживается Telethon"}))
        else:
            out.append(("mtproxy-dd", dict(base, proxy=proxy,
                                           connection=ConnectionTcpMTProxyRandomizedIntermediate)))
            out.append(("mtproxy-abridged", dict(base, proxy=proxy,
                                                 connection=ConnectionTcpMTProxyAbridged)))
            out.append(("mtproxy-intermediate", dict(base, proxy=proxy,
                                                     connection=ConnectionTcpMTProxyIntermediate)))

    if mode in ("socks5", "all"):
        out.append(("socks5", dict(base, proxy=("socks5", host, port))))

    return out


async def main_async(args: argparse.Namespace) -> int:
    results: list[dict] = []
    for name, kwargs in cases(args.mode, args.host, args.port, args.secret, args.dc_ip):
        if "_note" in kwargs:
            results.append({"label": name, "ok": None, "ms": 0, "error": kwargs["_note"]})
            continue
        results.append(await run_case(name, kwargs, args.timeout))

    print(f"api_id={'env' if os.environ.get('TG_API_ID') else 'dummy'}  "
          f"target={args.host}:{args.port}  secret={mask(args.secret)}  timeout={args.timeout}s")
    for r in results:
        if r["ok"] is True:
            print(f"  OK    {r['label']:<22} {r['ms']:>5} ms  dc={r.get('dc')}")
        elif r["ok"] is False:
            print(f"  FAIL  {r['label']:<22} {r['ms']:>5} ms  {r['error']}")
        else:
            print(f"  NOTE  {r['label']:<22} {'':>5}     {r['error']}")

    good = [r["label"] for r in results if r["ok"] is True]
    if good:
        print(f"\nрабочий вариант: {', '.join(good)}")
        return 0
    print("\nни один вариант не прошёл")
    return 1


def main() -> None:
    ap = argparse.ArgumentParser(description="MTProto preflight для Holder Sfera")
    ap.add_argument("--mode", choices=["direct", "mtproxy", "socks5", "all"], default="all")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1080)
    ap.add_argument("--secret", default=os.environ.get("TG_PROXY_SECRET"))
    ap.add_argument("--dc-ip", default=None, help="принудительный IPv4 DC, напр. 149.154.167.220")
    ap.add_argument("--timeout", type=float, default=12.0)
    args = ap.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
