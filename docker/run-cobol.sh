#!/bin/sh
set -eu

WORKSPACE="${WORKSPACE:-/workspace}"
COBOL_SOURCE="${COBOL_SOURCE:-${WORKSPACE}/src/VALIDA-CPF.cbl}"
COBOL_BUILD_DIR="${COBOL_BUILD_DIR:-/tmp/cobol-build}"

if [ ! -f "${COBOL_SOURCE}" ]; then
    echo "Arquivo COBOL nao encontrado: ${COBOL_SOURCE}"
    echo "Monte o projeto em /workspace ou defina COBOL_SOURCE para outro arquivo .cbl."
    exit 66
fi

mkdir -p "${COBOL_BUILD_DIR}"
program_name="$(basename "${COBOL_SOURCE}")"
program_name="${program_name%.*}"
program_path="${COBOL_BUILD_DIR}/${program_name}"

echo "Compilando ${COBOL_SOURCE}..."
cobc -x -I "${WORKSPACE}/copybooks" -o "${program_path}" "${COBOL_SOURCE}"

echo "Executando ${program_name}..."
exec "${program_path}"
