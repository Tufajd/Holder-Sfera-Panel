"""Справочник IP через бесплатные публичные API.

Первый провайдер — `ipwho.is` (HTTPS, без ключа), резервный — `ip-api.com`
(HTTP, без ключа). Наружу уходит только проверяемый адрес или домен:
данные аккаунтов, токены и пароли в запрос не попадают. Ответы кэшируются
в памяти процесса на сутки; при недоступности сети возвращается понятная
ошибка, а панель продолжает работать.
"""

from __future__ import annotations

import ipaddress
import re
import threading
import time
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

CACHE_TTL = 86400.0
CACHE_LIMIT = 128
REQUEST_TIMEOUT = 4.0
USER_AGENT = "Holder-Sfera/2.0 (+local panel)"

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_LOCK = threading.Lock()


def normalize_host(raw: str) -> str:
    """Вытащить host из адреса, ссылки или `host:port` и проверить его.

    Raises:
        ValueError: пустой или некорректный адрес/домен.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Укажите IP-адрес или домен")
    if "://" in text:
        try:
            parsed = urlsplit(text)
            text = parsed.hostname or ""
        except ValueError as exc:
            raise ValueError("Некорректная ссылка") from exc
    elif not text.startswith("[") and text.count(":") == 1:
        host, _, port = text.rpartition(":")
        if port.isdigit():
            text = host
    text = text.strip("[]").lower()
    if not text:
        raise ValueError("Укажите IP-адрес или домен")
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        pass
    if len(text) > 253 or not _HOST_RE.match(text):
        raise ValueError("Некорректный IP-адрес или домен")
    return text


def _flag(code: str) -> str:
    """Региональный индикатор флага из двухбуквенного кода страны."""
    code = (code or "").strip().upper()
    if len(code) != 2 or not code.isalpha() or not code.isascii():
        return ""
    return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in code)


def _get_json(url: str) -> dict[str, Any]:
    response = httpx.get(
        url,
        timeout=REQUEST_TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    if response.status_code != 200:
        raise LookupError(f"HTTP {response.status_code}")
    data = response.json()
    if not isinstance(data, dict):
        raise LookupError("Некорректный ответ")
    return data


def _normalize(
    ip: str,
    country: str,
    country_code: str,
    region: str,
    city: str,
    isp: str,
    org: str,
    asn: str,
    timezone: str,
    source: str,
) -> dict[str, Any]:
    return {
        "ip": ip,
        "country": country,
        "country_code": country_code,
        "flag": _flag(country_code),
        "region": region,
        "city": city,
        "isp": isp,
        "org": org,
        "asn": asn,
        "timezone": timezone,
        "source": source,
    }


def _from_ipwho(host: str) -> dict[str, Any] | None:
    data = _get_json(f"https://ipwho.is/{quote(host, safe='')}")
    if not data.get("success"):
        message = str(data.get("message") or "адрес не найден")
        raise LookupError(message)
    connection = data.get("connection") if isinstance(data.get("connection"), dict) else {}
    timezone = data.get("timezone") if isinstance(data.get("timezone"), dict) else {}
    asn = connection.get("asn") if isinstance(connection.get("asn"), (str, int)) else ""
    return _normalize(
        ip=str(data.get("ip") or host),
        country=str(data.get("country") or ""),
        country_code=str(data.get("country_code") or ""),
        region=str(data.get("region") or ""),
        city=str(data.get("city") or ""),
        isp=str(connection.get("isp") or ""),
        org=str(connection.get("org") or ""),
        asn=f"AS{asn}" if asn else "",
        timezone=str(timezone.get("id") or ""),
        source="ipwho.is",
    )


def _from_ipapi(host: str) -> dict[str, Any] | None:
    fields = "status,message,country,countryCode,regionName,city,isp,org,as,query,timezone"
    data = _get_json(f"http://ip-api.com/json/{quote(host, safe='')}?fields={fields}&lang=ru")
    if data.get("status") != "success":
        raise LookupError(str(data.get("message") or "адрес не найден"))
    return _normalize(
        ip=str(data.get("query") or host),
        country=str(data.get("country") or ""),
        country_code=str(data.get("countryCode") or ""),
        region=str(data.get("regionName") or ""),
        city=str(data.get("city") or ""),
        isp=str(data.get("isp") or ""),
        org=str(data.get("org") or ""),
        asn=str(data.get("as") or ""),
        timezone=str(data.get("timezone") or ""),
        source="ip-api.com",
    )


_PROVIDERS = (_from_ipwho, _from_ipapi)


def _cached(host: str, now: float) -> dict[str, Any] | None:
    with _LOCK:
        entry = _CACHE.get(host)
        if entry is None:
            return None
        stamp, data = entry
        if now - stamp > CACHE_TTL:
            _CACHE.pop(host, None)
            return None
        return {**data, "cached": True}


def _store(host: str, data: dict[str, Any], now: float) -> None:
    with _LOCK:
        _CACHE[host] = (now, data)
        if len(_CACHE) > CACHE_LIMIT:
            oldest = sorted(_CACHE.items(), key=lambda item: item[1][0])[: len(_CACHE) - CACHE_LIMIT]
            for key, _ in oldest:
                _CACHE.pop(key, None)


def lookup(host: str) -> dict[str, Any]:
    """Определить страну, город и провайдера для IP или домена.

    Raises:
        ValueError: некорректный адрес.
    """
    target = normalize_host(host)
    now = time.time()
    cached = _cached(target, now)
    if cached is not None:
        return {"ok": True, "host": target, **cached, "looked_up_at": int(now)}
    errors: list[str] = []
    for provider in _PROVIDERS:
        try:
            data = provider(target)
        except Exception as exc:  # noqa: BLE001 — пробуем следующий провайдер
            errors.append(str(exc) or type(exc).__name__)
            continue
        if not data:
            continue
        _store(target, data, now)
        return {"ok": True, "host": target, **data, "cached": False, "looked_up_at": int(now)}
    return {
        "ok": False,
        "host": target,
        "error": "Не удалось получить данные: " + ("; ".join(errors[:2]) if errors else "сервис недоступен"),
    }
