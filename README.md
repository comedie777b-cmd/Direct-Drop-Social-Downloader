# DirectDrop: local and Render

The original page is unchanged. It sends YouTube links to an independent third-party SaveFrom website, whose availability, advertising, policies and data handling are outside this project. The unchanged page also loads a third-party advertising script with this page's origin privileges; review or remove it before deployment.

## Run locally

Install Python 3.10+, ffmpeg, and the dependencies in `requirements.txt`, then run:

```sh
python -m pip install -r requirements.txt
python server.py
```

Open `http://127.0.0.1:8000/`. Optionally set `PORT`; local mode binds only `127.0.0.1`. `HOST` must be unset or `127.0.0.1` unless explicit cloud mode is enabled. Local Host and same-origin checks remain active.

## Deploy on Render using Docker

1. Put this entire folder in a Git repository. In Render, create a **Web Service** from the repository and choose **Docker** as the runtime. Set the root directory if these files live in a subfolder. The Dockerfile installs ffmpeg and the Python requirements; Render builds it with network access.
2. Render provides `RENDER=true`, `PORT`, and `RENDER_EXTERNAL_HOSTNAME` for a web service. These values select cloud mode, bind `0.0.0.0` to `PORT`, and identify the one permitted public hostname. If your environment does not provide the hostname, configure `PUBLIC_HOSTNAME` to the exact public DNS hostname, e.g. `my-app.onrender.com`, without `https://`, a path, or port. `PUBLIC_HOSTNAME` takes precedence. For a custom domain, configure its hostname explicitly and use only that hostname; this app allows one hostname at a time. If the hostname is missing or invalid, startup fails closed.
3. Deploy and open the **HTTPS** URL for that exact hostname. Render terminates TLS at its proxy; this container itself speaks HTTP. Host must match the configured hostname (optionally port 443); an Origin, when present, must match the HTTPS origin, and cross-site Fetch Metadata is rejected for download requests. A normal page navigation from another site is allowed. Forwarded and X-Forwarded headers do not determine trust. Missing Origin is accepted for CLI clients and ordinary navigations, so these checks are not authentication.
4. If you previously set `HOST=0.0.0.0`, it is valid only with `RENDER=true`; alternatively remove the `HOST` setting. To test the container outside Render, you must provide `RENDER=true`, `PUBLIC_HOSTNAME`, and `PORT`, and simulate the configured public Host/Origin. Setting cloud mode intentionally exposes the listener on all interfaces. Render's HTTPS/Host forwarding behavior is assumed; validate it after deployment.

**Security warning:** this is not a hardened public service. Anyone who reaches the public URL can submit downloads: there are no accounts, authentication, per-user quotas, robust rate limiting, or abuse protection. The two process-local slots and timeout are not adequate DoS protection. Never expose it to the public without a separate authentication/access layer, request limits, resource controls, monitoring, and a threat review. The process should run isolated with no sensitive credentials or access to internal networks.

**SSRF warning:** the allowed URL and path checks constrain only the initial URL. yt-dlp/ffmpeg may follow redirects, manifests, media URLs or DNS changes to arbitrary hosts, including loopback, private networks, cloud metadata and internal services. This is not a redirect-aware SSRF defense. Enforce network-level egress isolation blocking loopback, private, link-local and metadata destinations, including DNS-rebinding and IPv6 variants, or do not deploy it. The project does not provide that isolation; confirm your hosting environment supports it before deployment. ffmpeg/yt-dlp also process untrusted content. Keep dependencies patched.

Only download public material you own or are permitted to use. The app implements no accounts, cookies, DRM bypass, or playlist downloads. TikTok, Instagram and Facebook individual public URLs use `POST /api/download` with JSON `{"url":"...","format":"mp4","quality":"720"}`. Formats are `mp4`/`mp3`; quality is `480`/`720`/`1080`/`best`. Known dimensions are capped, but dimensionless sources can exceed the requested resolution. Platform changes, login requirements, challenges, regions and unsupported media may cause failure. yt-dlp requires ffmpeg and may need updates.

Two process-local download slots, a 300-second processing timeout and 150 MiB final output limit apply; temporary disk usage can be larger. The page buffers the result in browser memory. Cancellation may not immediately stop server processing.

## Offline tests

Run `python -m unittest -v test_server.py`. Tests use mocked media; no real downloads or deployed Render instance are exercised.

## Troubleshooting a rejected page request

Opening a link from another website can send `Sec-Fetch-Site: cross-site`; the navigation fix allows this for GET while retaining the configured-host and Origin checks and rejecting cross-site download POST requests. If the error persists, verify `PUBLIC_HOSTNAME` is exactly the hostname in the address bar (without scheme or slash). A custom hostname takes precedence over the Render-provided hostname. Save and redeploy, then check the new startup log.
