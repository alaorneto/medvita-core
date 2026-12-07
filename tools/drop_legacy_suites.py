"""Reassina o índice anterior sem as suítes do formato 3, para a primeira publicação com `.sksuite`.

    python tools/drop_legacy_suites.py previous/skeleton-index.json --output previous/transition.json \
        --trust-store dist/trust.json --private-key <chave> --expires-at 2027-04-01T00:00:00Z

Até a v0.8.x o índice declarava a suíte `io.medvita.core` no formato 3 (`index --suite suite.json`,
sem pacote próprio). Desde o núcleo v0.21.0 a suíte é publicada com o seu `.sksuite` assinado
(índice formato 4, skeleton#1148), e o núcleo recusa republicar uma suíte do formato 3 ao lado de
uma assinada; o `index --previous` sempre leva as suítes do índice anterior. Este script confere o
índice anterior (assinatura e publicador, validade à parte) e grava um índice com as mesmas
entradas e só as suítes assinadas, na geração seguinte, para servir de `--previous` (#265). As
versões antigas continuam no índice como apps; só a instalação delas "como suíte" sai.

Usa só a superfície pública de pacotes do núcleo (`skeleton.system.packages`). Sem suíte do formato
3 no índice anterior, não grava nada e termina com sucesso: quem chama usa o índice anterior como está.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skeleton.system.packages import build_catalog, load_trust_store, validate_catalog


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("previous")
    parser.add_argument("--output", required=True)
    parser.add_argument("--trust-store", required=True)
    parser.add_argument("--private-key", required=True)
    parser.add_argument("--expires-at", required=True)
    options = parser.parse_args(argv)

    envelope = json.loads(Path(options.previous).read_text(encoding="utf-8"))
    raw = envelope.get("catalog", {}) if isinstance(envelope, dict) else {}
    channels = {item.get("channel") for item in [*raw.get("entries", []), *raw.get("suites", [])]}
    catalog = validate_catalog(
        envelope,
        load_trust_store(options.trust_store),
        allow_expired=True,
        channels=tuple(sorted(channel for channel in channels if channel)),
    )
    signed = [suite for suite in catalog["suites"] if "artifact" in suite]
    legacy = [suite for suite in catalog["suites"] if "artifact" not in suite]
    if not legacy:
        print("O índice anterior não tem suíte do formato 3: nada a retirar.")
        return 0
    build_catalog(
        catalog["entries"],
        options.output,
        options.private_key,
        publisher=catalog["publisher"],
        generation=catalog["generation"] + 1,
        expires_at=options.expires_at,
        suites=signed,
    )
    dropped = ", ".join(sorted(f"{suite['suite_id']} {suite['version']} ({suite['channel']})" for suite in legacy))
    print(f"{len(catalog['entries'])} entrada(s) mantida(s); suítes do formato 3 retiradas: {dropped}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
