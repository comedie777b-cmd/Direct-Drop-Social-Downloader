# DirectDrop — SaveFrom redirect

The existing DirectDrop design, platform navigation, paste and clear controls are retained. Every supported Facebook, TikTok, Instagram and YouTube link navigates in the browser to the corresponding independent SaveFrom page. YouTube continues to use the previous destination and converts accepted single-video links to a canonical YouTube watch URL. Other links preserve their query string but remove the fragment. The chosen navigation tab is visual; the entered hostname determines the destination.

The link is passed as a `url` query parameter on a **best-effort basis**. SaveFrom's routes, query handling, availability, ads, policies, content support, and formats can change; prefill or successful downloads are **not verified or guaranteed**. Users may have to paste their link again on SaveFrom and choose the available format and quality there. Only submit content you own or have permission to use; never submit confidential links or credentials. No downloader API, media-processing packages, ffmpeg, or server-side URL fetching are used.

## Privacy and third parties

When navigating, the video URL and its query parameters are disclosed to SaveFrom in the destination URL, potentially visible to SaveFrom, its providers, browser history and relevant logs. YouTube is reduced to its video ID; other links retain their query parameters, which may contain sensitive data. The original design also loads a third-party advertising script from `accountut.com`. It executes with page privileges and can read entered links or change behavior; review or remove it before deployment. SaveFrom, hosting, advertising and source-platform terms and privacy policies apply. The app server suppresses its own access log, but proxies/hosting providers may log requests. Never assume any third party is trustworthy or that links remain private.

## Run locally

Python 3.10+ is sufficient; no network install or dependencies are needed:

```sh
python server.py
```

Open http://127.0.0.1:8000/. Optionally set `PORT` (1–65535). Local mode binds only `127.0.0.1`; `HOST` must be unset or `127.0.0.1`. The server accepts only a matching local Host and same-origin Origin when present. It serves only `/` and `/index.html`; the old POST `/api/download` returns 404. Cross-site non-GET requests and mismatched origins/hosts are rejected.

## Render Docker deployment

1. Put this folder in a Git repository. Create a Render **Web Service**, choose **Docker**, and set the root directory if needed. The Dockerfile uses Python's standard library only and runs as a non-root user.
2. Render supplies `RENDER=true`, `PORT`, and normally `RENDER_EXTERNAL_HOSTNAME`. Cloud mode binds `0.0.0.0` to `PORT` and requires one exact public DNS hostname. Optionally set `PUBLIC_HOSTNAME` to the external hostname (without a scheme, port, trailing dot or path); it takes precedence. The app fails closed if the hostname is missing or malformed. For a custom domain set that hostname explicitly: one public hostname is allowed at a time.
3. The server expects HTTPS externally, as provided by Render's TLS termination; do not expose its internal port directly. Forwarded-host headers are not trusted. The public Host must match the configured hostname, optionally with port 443, and any Origin must match `https://` plus that hostname. Top-level GET navigation from other sites is allowed; non-GET cross-site requests are rejected. Validate your reverse-proxy behavior before production.

## Offline tests

Run `python -m unittest -v test_server` for server behavior. `node test_browser.js` runs real headless Chromium tests if Playwright Core is available at `/usr/lib/node_modules/playwright-core` and Chromium at `/usr/local/bin/chrome-headless-shell` (or set `PLAYWRIGHT_CORE` and `CHROMIUM_PATH`). It intercepts SaveFrom navigations and blocks all external network requests: it tests attempted URLs, not SaveFrom's response, availability, route validity or prefill behavior. Tests require no network access.
