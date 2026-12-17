# Доступ к панели через туннели

По умолчанию `ACCESS_MODE=local`: панель отвечает только на запросы с этого устройства, а запросы из сети и туннелей получают `403`. Чтобы открыть её по ссылке, включите внешний режим:

```dotenv
ACCESS_MODE=external
AUTH_ENABLED=true
TRUSTED_PROXIES=127.0.0.1,::1
```

Токен входа создаётся заново при каждом запуске и печатается в консоли. Постоянный токен включается через `HOLDER_TOKEN_MODE=fixed` и `HOLDER_TOKEN`.

Панель остаётся на `127.0.0.1:8081`, туннель подключается к ней локально и отдаёт наружу свой адрес. Параметры `HOLDER_TUNNELS` и `HOLDER_ALLOWED_HOSTS` необязательны: они сужают список допустимых имён хоста, если нужен только свой адрес.

| Сервис | Запуск туннеля | Настройка в `.env` |
|---|---|---|
| Cloudflare, быстрый туннель | `cloudflared tunnel --url http://127.0.0.1:8081` | `HOLDER_TUNNELS=cloudflare` |
| Cloudflare, свой домен | именованный туннель на `127.0.0.1:8081` | `HOLDER_ALLOWED_HOSTS=panel.example.com` |
| Localtonet | HTTP-туннель на `127.0.0.1:8081` | `HOLDER_TUNNELS=localtonet` |
| Localtonet, свой домен | Custom Domain в DNS Manager | `HOLDER_ALLOWED_HOSTS=panel.example.com` |
| Tailscale, только свои устройства | `tailscale serve --bg 8081` | `HOLDER_TUNNELS=tailscale` |
| Tailscale, открыто всем | `tailscale funnel 8081` | `HOLDER_TUNNELS=tailscale` |
| Tailscale по адресу 100.x | без serve | `HOLDER_TUNNELS=tailscale` и `HOLDER_HOST=0.0.0.0` |

Список можно перечислить через запятую: `HOLDER_TUNNELS=cloudflare,localtonet,tailscale` или `all`.

## Что проверяет панель

- Принимает только разрешённые имена в `Host`; чужое имя получает `403`.
- Для изменяющих запросов сверяет `Origin` и `Referer`: запись разрешена только со страниц панели.
- За туннелем берёт IP клиента из `CF-Connecting-IP` и `X-Forwarded-For` только от доверенных прокси. Лимит попыток входа (10 за 5 минут) считается по IP клиента.
- Ставит cookie с флагом `Secure`, когда туннель сообщает HTTPS, и заголовок HSTS.
- Отправляет запрет встраивания во фрейм, `noindex` и `Cache-Control: no-store` для страниц.

## Безопасность

- Вход по ссылке защищён только токеном. Для Tailscale предпочтительнее `serve` (видят только ваши устройства), а не `funnel`.
- Для Cloudflare можно добавить Cloudflare Access перед панелью.
- Пароль хранилища в туннель не передаётся: он вводится при запуске панели.
- Не публикуйте ссылку и токен. Для смены токена отредактируйте `.env` и перезапустите панель.
