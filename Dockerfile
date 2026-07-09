FROM debian:bookworm-slim

LABEL org.opencontainers.image.title="COBOL Mainframe Lab"
LABEL org.opencontainers.image.description="Ambiente local para testes COBOL com Hercules, TK4-/MVS 3.8j e x3270."

ENV DEBIAN_FRONTEND=noninteractive
ENV TK4_HOME=/opt/tk4
ENV WORKSPACE=/workspace

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        c3270 \
        gnucobol \
        hercules \
        make \
        procps \
        unzip \
        x3270 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p "${TK4_HOME}" "${WORKSPACE}"

WORKDIR ${WORKSPACE}

# Copia o projeto para dentro da imagem. No VS Code, prefira montar o workspace
# com: docker run -v "${PWD}:/workspace" ...
COPY . ${WORKSPACE}
RUN rm -f ${WORKSPACE}/docker/tk4/*.zip
COPY docker/start-tk4.sh /usr/local/bin/start-tk4
COPY docker/run-cobol.sh /usr/local/bin/run-cobol
RUN chmod +x /usr/local/bin/start-tk4 /usr/local/bin/run-cobol

# TK4-/Hercules expoe terminal 3270, console HTTP e portas auxiliares.
EXPOSE 3270 8038 3505

VOLUME ["/workspace"]

CMD ["/usr/local/bin/run-cobol"]
