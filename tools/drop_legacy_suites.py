"""Reassina o índice anterior sem as suítes do formato 3 (ou sem nenhuma suíte, com `--signed`).

    python tools/drop_legacy_suites.py previous/skeleton-index.json --output previous/transition.json \
        --trust-store dist/trust.json --private-key <chave> --expires-at 2027-04-01T00:00:00Z [--signed]

Até a v0.8.x o índice declarava a suíte `io.medvita.core` no formato 3 (`index --suite suite.json`,
sem pacote próprio). Desde o núcleo v0.21.0 a suíte é publicada com o seu `.sksuite` assinado
(índice formato 4, skeleton#1148), e o núcleo recusa republicar uma suíte do formato 3 ao lado de
uma assinada; o `index --previous` sempre leva as suítes do índice anterior. Este script confere o
índice anterior (assinatura e publicador, validade à parte) e grava um índice com as mesmas
entradas e só as suítes assinadas, na geração seguinte, para servir de `--previous` (#265). As
versões antigas continuam no índice como apps; só a instalação delas "como suíte" sai.

Com `--signed`, retira também as suítes assinadas (o índice volta ao formato 2, só com as apps): é o que
a publicação faz enquanto houver instâncias com agente anterior à 0.21.0, que não leem o formato 4
(`INDEX_SIGNED_SUITES` no `publish.yml`, #268). O `.sksuite` continua anexado à release.

Usa só a superfície pública de pacotes do núcleo (`skeleton.system.packages`). Sem suíte a retirar do
índice anterior, não grava nada e termina com sucesso: quem chama usa o índice anterior como está.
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
    parser.add_argument("--signed", action="store_true", help="retira também as suítes assinadas (.sksuite)")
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
    kept = [] if options.signed else [suite for suite in catalog["suites"] if "artifact" in suite]
    dropped = [suite for suite in catalog["suites"] if suite not in kept]
    if not dropped:
        what = "suíte" if options.signed else "suíte do formato 3"
        print(f"O índice anterior não tem {what}: nada a retirar.")
        return 0
    build_catalog(
        catalog["entries"],
        options.output,
        options.private_key,
        publisher=catalog["publisher"],
        generation=catalog["generation"] + 1,
        expires_at=options.expires_at,
        suites=kept,
    )
    names = ", ".join(sorted(f"{suite['suite_id']} {suite['version']} ({suite['channel']})" for suite in dropped))
    print(f"{len(catalog['entries'])} entrada(s) mantida(s); suítes retiradas: {names}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
