FROM ghcr.io/copilotkit/openbot:v1.2.2@sha256:6d1aa900d87574a9b523b201fafbe4aebf717dd85b814745b7ef5c1fef16bd89

RUN npm install --global --ignore-scripts --no-audit --no-fund npm@12.2.3 \
    && test "$(npm --version)" = "12.2.3" \
    && npm cache clean --force
