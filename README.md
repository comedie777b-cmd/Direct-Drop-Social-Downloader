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
- MP4 first tries a progressive HTTPS stream; if no matching combined format is available, it tries separate HTTPS video and audio streams and merges the downloaded local files with ffmpeg. MP3 also requires ffmpeg. Format selection and availability vary by site. This change does not resolve platform login or bot verification requests.
- The application checks a 150 MiB output limit and asks yt-dlp to enforce a source size limit. Unknown stream sizes and temporary/intermediate files can still consume more disk than this limit; implement storage quotas, resource restrictions, request limits and monitoring before public use. It buffers the result in browser memory. Processing times out after 180 seconds per retrieval and conversion; disconnecting the browser does not immediately stop server work.
- Two jobs may run at once per process by default (`MAX_JOBS` changes this). There is no user authentication, billing protection or rate limiting. Public deployment needs a reverse proxy with rate limits, request limits, abuse controls and network-level egress restrictions; run the app in an isolated container with no access to internal services or secrets. This is a prototype, not a security audit.
- Links are sent to the server; platform providers see the server's requests. Temporary files are deleted after processing. The app does not intentionally log submitted URLs; hosting, proxy or infrastructure logs may differ. Do not submit sensitive links.
- Browser UI and validation were tested locally with simulated responses; actual live yt-dlp extraction and conversion were not tested here. There is no guarantee of uptime, completeness or platform compatibility.

Files: `index.html` is the interface, `server.py` handles retrieval and conversion, `requirements.txt` specifies yt-dlp, and `Dockerfile` installs ffmpeg and runs the web service.

## YouTube runtime update

The container installs Deno and yt-dlp’s default dependencies, including yt-dlp-ejs. They address missing JavaScript runtime and solver components, not YouTube login or bot verification. A successful build and live YouTube download have not been tested in the authoring environment. Deploy all three updated files: Dockerfile, requirements.txt and server.py, maintaining exact case. Deno’s Docker image and Python dependencies must be available to the build. If the updated site still reports login or verification, it remains blocked and is not solved by this change. Platform and rights-holder permissions are still required.

## Compatibility update and testing

The Dockerfile checks that Deno, yt-dlp, yt-dlp-ejs and ffmpeg are installed at build time. On startup the server logs whether each component is present; no input URL or account credentials are included in this status line. Reported bot verification, account verification and missing JavaScript components are distinguished where the upstream message permits. Browser format selection is locked while a download is being prepared, and non-JSON server errors show an HTTP status instead of a parsing error.

Replace Dockerfile, requirements.txt, server.py and index.html in the repository root and commit to main, then deploy the latest commit on Render. Component installation is checked during the Docker build; check Render build logs if it fails and startup logs for `DirectDrop components:`. For a new image build, use Render's clear-build-cache deploy option if needed. Test with videos you are entitled to download.

Tests in the authoring environment: browser-independent simulated extraction for each platform, URL rejection, private IP proxy rejection, actual local ffmpeg MP4 merge and MP3 conversion, and failure classification. Docker, dependency installation and live platform downloads were not tested. Bot checks, login requirements, upstream changes, format limitations and server blocks remain outside the app's control. YouTube compatibility and authorization are not guaranteed. Use the service only where downloading is permitted; it does not resolve or bypass verification.
