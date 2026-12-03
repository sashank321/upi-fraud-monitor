FROM python:3.12-slim
WORKDIR /service
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --timeout 90 --retries 5 --upgrade pip==26.2 setuptools==84.2.1
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --timeout 90 --retries 5 torch==2.13.0+cpu --index-url https://download.pytorch.org/whl/cpu
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --timeout 90 --retries 5 laya==0.4.35 transformers==5.23.0 \
    && python -m pip check && python -m pip uninstall --yes pip
RUN --mount=type=cache,id=upi-trixie-packages,target=/var/lib/apt/lists,sharing=locked \
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --with-new-pkgs --no-install-recommends \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' zlib1g)" ge '1:1.3.dfsg+really1.3.1-1+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libzstd1)" ge '1.5.7+dfsg-1+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc6)" ge '2.41-12+deb13u5' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc-bin)" ge '2.41-12+deb13u5' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libssl3t64)" ge '3.5.9-1~deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' passwd)" ge '1:4.17.4-2+deb13u1'
COPY laya_service/server.py /service/server.py
ENV HF_HOME=/models HF_HUB_DISABLE_XET=1 TOKENIZERS_PARALLELISM=false
EXPOSE 8090
CMD ["python", "-u", "/service/server.py"]
