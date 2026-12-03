#!/usr/bin/env bash
# Instala no Python corrente o wheel do núcleo anexado à release SKELETON_REF de SKELETON_REPOSITORY,
# conferido contra o SHA256SUMS da mesma release, e os pacotes extras passados como argumentos.
# Usado pelo CI (#252): o wheel publicado dispensa clonar e construir o núcleo a cada job.
#
#   SKELETON_REPOSITORY=alaorneto/skeleton SKELETON_REF=v0.18.0 tools/install_core.sh pytest==9.2.0
set -euo pipefail

: "${SKELETON_REPOSITORY:?defina SKELETON_REPOSITORY}"
: "${SKELETON_REF:?defina SKELETON_REF (tag da release, vX.Y.Z)}"

version="${SKELETON_REF#v}"
wheel="django_skeleton-${version}-py3-none-any.whl"
base="https://github.com/${SKELETON_REPOSITORY}/releases/download/${SKELETON_REF}"
directory="$(mktemp -d)"
trap 'rm -rf "${directory}"' EXIT

curl --fail --silent --show-error --location --retry 3 --output "${directory}/${wheel}" "${base}/${wheel}"
curl --fail --silent --show-error --location --retry 3 --output "${directory}/SHA256SUMS" "${base}/SHA256SUMS"
# Só a linha do wheel: um wheel ausente do SHA256SUMS reprova em vez de passar sem conferência.
grep -E "^[0-9a-f]{64}  ${wheel//./\\.}\$" "${directory}/SHA256SUMS" > "${directory}/wheel.sha256"
(cd "${directory}" && sha256sum --check --strict wheel.sha256)

python -m pip install "${directory}/${wheel}" "$@"
