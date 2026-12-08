"""Contrôle de santé des flux RSS et des requêtes GDELT. Met à jour `verifie` / `echecs_consecutifs` et publie un tableau
dans le résumé GitHub Actions. Ne consomme aucun crédit Serper ni appel LLM.

Usage : python -m veille.check_sources
"""

from __future__ import annotations

import os
import sys
import time
from collections import Counter

from . import config
from .collect import ErreurSource, collecter_rss, fenetre, rechercher_gdelt
from .db import Base


def main() -> int:
    p = config.parametres()
    db = Base(p.supabase_url, p.supabase_key)
    run_id = db.debut_run("check_sources")
    lignes = ["| Source | Échiquier | Langue | Résultat |", "|---|---|---|---|"]
    ko = []
    for s in db.t("sources").select("*").eq("type", "rss").order("id").execute().data:
        try:
            items = collecter_rss(s, fenetre(30))
            db.sante_source(s, True)
            res = f"✅ {len(items)} article(s) sur 30 jours"
        except ErreurSource as ex:
            db.sante_source(s, False, str(ex))
            res = f"❌ {ex}"
            ko.append(s["id"])
        lignes.append(f"| {s['nom']} | {s['echiquier']} | {s['langue']} | {res} |")

    # GDELT : la requête est-elle acceptée, et dans quelles langues trouve-t-elle des articles ?
    lignes_g = ["| Requête GDELT | Résultat sur 7 jours |", "|---|---|"]
    for n, s in enumerate(db.t("sources").select("*").eq("type", "gdelt").order("id").execute().data):
        if n:
            time.sleep(p.pause_gdelt)
        try:
            items = rechercher_gdelt(s["requete"], s["id"], 50, "7d")
            db.sante_source(s, True)
            langues = ", ".join(f"{l} {k}" for l, k in Counter(i["langue"] or "?" for i in items).most_common())
            res = f"✅ {len(items)} article(s) ({langues or 'aucun'})"
        except ErreurSource as ex:
            db.sante_source(s, False, str(ex))
            res = f"❌ {ex}"
            ko.append(s["id"])
        lignes_g.append(f"| {s['nom']} | {res} |")

    rapport = "## Santé des flux RSS\n\n" + "\n".join(lignes)
    if len(lignes_g) > 2:
        rapport += "\n\n## Requêtes GDELT\n\n" + "\n".join(lignes_g)
    print(rapport)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(rapport + "\n")
    db.fin_run(run_id, "partiel" if ko else "ok", {}, [f"{k} en échec" for k in ko])
    return 0


if __name__ == "__main__":
    sys.exit(main())
