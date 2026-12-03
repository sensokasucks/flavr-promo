# VTuberHQ website image (vtuberhq/), for the Akamai Nanode. Built by Portainer from
# site/docker-compose.yml (build context = the repo root), or by hand from the repo root:
#   docker build -f site/Dockerfile -t vtuberhq-site .
# Not the bot's image: only aiohttp and the vtuberhq package go in (no bot code, no Chromium).
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY site/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY vtuberhq ./vtuberhq

# not root inside the container
RUN useradd --system --uid 1000 site
USER site

# SITE_PORT inside the stack's network only; site/docker-compose.yml publishes nothing on the Nanode
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('SITE_PORT','8080'),timeout=4)"

CMD ["python", "-m", "vtuberhq"]
