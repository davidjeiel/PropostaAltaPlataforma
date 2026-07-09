#!/bin/sh
set -eu

TK4_HOME="${TK4_HOME:-/opt/tk4}"
WORKSPACE="${WORKSPACE:-/workspace}"
TK4_ZIP_DIR="${TK4_ZIP_DIR:-${WORKSPACE}/docker/tk4}"

if [ ! -x "${TK4_HOME}/mvs" ]; then
    tk4_zip="$(find "${TK4_ZIP_DIR}" -maxdepth 1 -type f -name '*.zip' -print -quit 2>/dev/null || true)"

    if [ -z "${tk4_zip}" ]; then
        echo "Arquivo TK4- nao encontrado."
        echo "Coloque o ZIP do TK4-/MVS 3.8j em ${TK4_ZIP_DIR} e execute novamente o container."
        echo "Exemplo:"
        echo "  podman run --rm -it -p 3270:3270 -p 8038:8038 -p 3505:3505 -v \"\${PWD}:/workspace\" cobol"
        exit 64
    fi

    tmp_dir="$(mktemp -d)"
    unzip -q "${tk4_zip}" -d "${tmp_dir}"

    if [ -f "${tmp_dir}/mvs" ]; then
        cp -a "${tmp_dir}/." "${TK4_HOME}"
    else
        tk4_root="$(find "${tmp_dir}" -mindepth 1 -maxdepth 2 -type f -name mvs -print -quit | xargs -r dirname)"
        if [ -z "${tk4_root}" ]; then
            echo "O ZIP encontrado nao parece ser um pacote TK4- valido: arquivo 'mvs' nao encontrado."
            exit 65
        fi
        cp -a "${tk4_root}/." "${TK4_HOME}"
    fi

    chmod +x "${TK4_HOME}/mvs"
    rm -rf "${tmp_dir}"
fi

cd "${TK4_HOME}"
exec ./mvs
