# The web app with R + euptf2 on port 7860:  docker build -t soilbuilder . && docker run -p 7860:7860 soilbuilder
# Ubuntu base so that R and the euptf2 dependencies come from apt (no CRAN compile).
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip ca-certificates curl \
        r-base-core r-cran-jsonlite r-cran-plyr r-cran-stringr r-cran-data.table \
        r-cran-ranger r-cran-rdpack r-cran-glue \
    && rm -rf /var/lib/apt/lists/*

# euptf2 (euptfv2, Szabo et al. 2021), installed in the site library
RUN curl -fsSL https://codeload.github.com/tkdweber/euptf2/tar.gz/refs/heads/master | tar xz -C /tmp \
    && R CMD INSTALL /tmp/euptf2-master && rm -rf /tmp/euptf2-master \
    && Rscript -e 'library(euptf2); cat("euptf2", as.character(packageVersion("euptf2")), "OK\n")'

# runs as uid 1000 (non-root)
RUN (userdel -r ubuntu 2>/dev/null || true) && useradd -m -u 1000 appuser
ENV VENV=/opt/venv PATH=/opt/venv/bin:$PATH
RUN python3 -m venv $VENV
WORKDIR /app
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt
COPY --chown=1000:1000 . .
RUN pip install --no-deps . && mkdir -p /data/studies && chown -R 1000:1000 /data

USER 1000
ENV HOME=/home/appuser
EXPOSE 7860
CMD ["python3", "-m", "soilbuilder", "serve", "--host", "0.0.0.0", "--port", "7860", "--studies", "/data/studies"]
