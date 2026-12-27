# DirectDrop: social video downloader

A web app and Python backend for public YouTube, TikTok, Facebook and Instagram video links. It tries to retrieve a single public video and download it as MP4 or convert its audio to MP3. Only download material you own or have permission to use. It does not bypass logins, access controls or DRM.

## Deployment: Render

This is **not a static site**. It requires a web server, yt-dlp and ffmpeg. A static-only deployment will not work.

1. Put the files from this folder in a Git repository.
2. In Render, create a **Web Service**, connect your repository, and select the **Docker** runtime. If this folder is not at the repository root, set the service's Root Directory to this folder.
3. Deploy. Render supplies `PORT`; the server listens on `0.0.0.0`. No API credentials are included.
4. Open the service URL and test a public video from each platform, using content you have permission to download. Test MP4 and MP3 separately. Update yt-dlp and redeploy when platforms change.

For local testing: install Python 3, ffmpeg and `yt-dlp` (`pip install -r requirements.txt`), then run `python server.py` and open `http://localhost:8000/`. Alternatively build the Dockerfile and run with port 8000 published.

## Limitations and operational cautions

- Live downloads from the four platforms have **not been verified** in this environment. Platforms frequently change, block hosting-provider IP addresses, enforce rate limits or demand verification. Public links are not guaranteed to work. Some Facebook or Instagram links require a login; no cookies, credentials, DRM circumvention, or bypass is included. A public-address-only HTTPS proxy restricts server-side access to non-private IPs, but is not a substitute for network isolation.
- MP4 selects a single progressive HTTPS stream containing both audio and video; higher-quality video-only streams that require merging are not selected. MP3 requires ffmpeg. Selection/availability differs between videos and sites.
- The application checks a 150 MiB output limit and asks yt-dlp to enforce a source size limit. Unknown stream sizes and temporary/intermediate files can still consume more disk than this limit; implement storage quotas, resource restrictions, request limits and monitoring before public use. It buffers the result in browser memory. Processing times out after 180 seconds per retrieval and conversion; disconnecting the browser does not immediately stop server work.
- Two jobs may run at once per process by default (`MAX_JOBS` changes this). There is no user authentication, billing protection or rate limiting. Public deployment needs a reverse proxy with rate limits, request limits, abuse controls and network-level egress restrictions; run the app in an isolated container with no access to internal services or secrets. This is a prototype, not a security audit.
- Links are sent to the server; platform providers see the server's requests. Temporary files are deleted after processing. The app does not intentionally log submitted URLs; hosting, proxy or infrastructure logs may differ. Do not submit sensitive links.
- Browser UI and validation were tested locally with simulated responses; actual live yt-dlp extraction and conversion were not tested here. There is no guarantee of uptime, completeness or platform compatibility.

Files: `index.html` is the interface, `server.py` handles retrieval and conversion, `requirements.txt` specifies yt-dlp, and `Dockerfile` installs ffmpeg and runs the web service.
