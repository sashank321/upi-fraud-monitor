FROM python:3.12-slim
WORKDIR /app
RUN python -m pip uninstall --yes pip && mkdir /app/data && chown 10001:10001 /app/data
RUN --mount=type=cache,id=upi-trixie-packages,target=/var/lib/apt/lists,sharing=locked \
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --with-new-pkgs --no-install-recommends \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' zlib1g)" ge '1:1.3.dfsg+really1.3.1-1+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libzstd1)" ge '1.5.7+dfsg-1+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc6)" ge '2.41-12+deb13u5' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc-bin)" ge '2.41-12+deb13u5' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libssl3t64)" ge '3.5.9-1~deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' passwd)" ge '1:4.17.4-2+deb13u1'
COPY UI-LICENSES.md ./
COPY risk_scoring.py ./
COPY models/screen-risk.json models/
COPY app.py autonomous_store.py demo_auth.py hosted_agent.py investigation.py laya_decisions.py openbot_bridge.py operations.py orchestration.py payments.py payer_checks.py qr_safety.py quiet_shop.py rules.py second_opinions.py shop_helpers.py specialists.py ./
COPY web/index.html web/ui.js web/ui.css web/
COPY web/JSQR-LICENSE.txt ./
COPY web/react-bits/LICENSE.md ./REACT-BITS-LICENSE.md
ENTRYPOINT ["python", "-u", "/app/app.py"]
