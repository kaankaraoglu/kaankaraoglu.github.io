# Calendar page

A private page that shows today's events from your personal and work calendars.
It runs in a container on a NAS and is meant for the home network only.

## Set up

1. Copy this folder to the NAS.
2. Copy `.env.example` to `.env` and set `PAGE_PASSWORD`.
3. Run `docker compose up -d --build` in the folder.
4. Open `http://<NAS address>:8080`. It shows sample events until you add calendar links.

## Add your calendars

Put the links in `.env` on the NAS, then run `docker compose up -d` again.
Anyone who has one of these links can read that calendar, so keep them out of
this public repository and out of chats.

- **Google:** on a computer, open Calendar settings, pick the calendar, then
  **Integrate calendar**, and copy the **Secret address in iCal format**. If it isn't
  there, your administrator may not allow it. Check your employer's rules first.
- **iCloud:** share the calendar as a **Public Calendar** and copy its link
  ([Apple's steps](https://support.apple.com/guide/icloud/share-a-calendar-mm6b1a9479/icloud)).
  Repeat for each calendar.

The page fetches the calendars again when its copy is over 5 minutes old.

## Use calendar.kaankaraoglu.com at home

1. Give the NAS a fixed address in your router.
2. In Cloudflare DNS, add an `A` record named `calendar` with the NAS's home address
   (such as `192.168.x.x`) and set it to **DNS only**. The address only works at home or over a VPN.
3. Open `http://calendar.kaankaraoglu.com:8080`.

Don't forward a port to the NAS in your router. Some routers refuse names that point to
home addresses; if so, allow this name in the router's DNS rebinding setting.

Over plain `http`, the password and events are not encrypted on your home network.
To encrypt them and drop the `:8080`, put the NAS's reverse proxy with a certificate in front.

## Tests

```sh
pip install -r requirements.txt pytest
pytest
```
