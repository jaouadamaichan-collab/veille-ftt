"""Tests hors ligne de GDELT (presse mondiale) et de Brave (secours entre Serper et DuckDuckGo)."""

import pytest

from veille import config, run_daily
from veille.collect import ErreurBrave, ErreurSerper, ErreurSource, rechercher_brave, rechercher_gdelt


class Rep:
    def __init__(self, statut=200, json_=None, texte=""):
        self.status_code, self._json, self.text = statut, json_, texte

    def json(self):
        if self._json is None:
            raise ValueError("pas du JSON")
        return self._json


# ───────────── GDELT ─────────────

def test_gdelt_convertit_les_articles(monkeypatch):
    vus = {}

    def get(url, params, headers, timeout):
        vus.update(params)
        return Rep(json_={"articles": [
            {"url": "https://www.nikkei.com/article/x", "title": "東京ガス、e-メタン製造を拡大", "seendate": "20261207T063000Z",
             "domain": "nikkei.com", "language": "Japanese"},
            {"url": "https://www.utilitydive.com/news/y", "title": "Gas utility files neighborhood electrification pilot",
             "seendate": "20261207T080000Z", "language": "English"},
            {"url": "", "title": "sans lien"},
        ]})

    monkeypatch.setattr("veille.collect.requests.get", get)
    r = rechercher_gdelt('("e-methane" OR "synthetic methane")', "gdelt_e_methane", 25)
    assert vus["maxrecords"] == 25 and vus["mode"] == "ArtList" and vus["format"] == "json"
    assert [a["langue"] for a in r] == ["ja", "en"]
    assert r[0]["origine"] == "gdelt" and r[0]["source_id"] == "gdelt_e_methane" and r[0]["extrait"] == ""
    assert r[0]["publie_le"].startswith("2026-12-07T06:30") and r[1]["domaine"] == "utilitydive.com"


def test_gdelt_requete_refusee_en_texte_brut(monkeypatch):
    monkeypatch.setattr("veille.collect.requests.get", lambda *a, **k: Rep(texte="Your search contained a keyword that was too short."))
    with pytest.raises(ErreurSource, match="too short"):
        rechercher_gdelt("gas", "x", 25)


def test_gdelt_aucun_article(monkeypatch):
    monkeypatch.setattr("veille.collect.requests.get", lambda *a, **k: Rep(json_={}))
    assert rechercher_gdelt('("city gas")', "x", 25) == []


@pytest.mark.parametrize(
    "requete, message",
    [
        ('"city gas" OR "town gas"', "parenthèses"),
        ('site:meti.go.jp ("e-methane")', "domain:"),
        ("", "manquante"),
    ],
)
def test_validation_des_requetes_gdelt(monkeypatch, requete, message):
    sources = config.sources() + [{"id": "gdelt_test", "nom": "t", "type": "gdelt", "requete": requete,
                                   "echiquier": "concurrentiel", "fiabilite": "a_confirmer"}]
    monkeypatch.setattr(config, "sources", lambda: sources)
    assert any(message in e for e in config.valider())


def test_collecte_gdelt_sante_et_pause(monkeypatch):
    class Db:
        sante = []

        def sante_source(self, s, ok, erreur=None):
            self.sante.append((s["id"], ok))

    pauses = []
    monkeypatch.setattr(run_daily.time, "sleep", pauses.append)

    def gdelt(requete, source_id, maximum):
        if source_id == "b":
            raise ErreurSource("GDELT HTTP 429 : trop de requêtes")
        return [{"titre": "x", "langue": "ko"}]

    monkeypatch.setattr(run_daily, "rechercher_gdelt", gdelt)
    db, stats, erreurs = Db(), {}, []
    items = run_daily.collecter_gdelt(db, [{"id": "a", "requete": "qa"}, {"id": "b", "requete": "qb"}], config.parametres(), stats, erreurs)
    assert len(items) == 1 and db.sante == [("a", True), ("b", False)]
    assert pauses == [config.parametres().pause_gdelt] and "429" in erreurs[0]
    assert stats == {"_nb_requetes_gdelt": 2}        # clé « _ » : jamais écrite dans la table runs


def test_titre_en_langue_etrangere_contourne_le_prefiltre(base, monkeypatch):
    """Un titre japonais venu de GDELT passe au tri ; un titre anglais hors sujet venu de GDELT est écarté."""
    ids = []
    for titre, langue in (("東京ガス、e-メタン製造を拡大", "ja"), ("Football results of the weekend", "en")):
        ids.append(base.inserer_signal({"url": f"https://ex.jp/{len(ids)}", "url_norm": f"ex.jp/{len(ids)}", "titre": titre,
                                        "extrait": "", "source_id": "gdelt_e_methane", "origine": "gdelt", "domaine": "ex.jp",
                                        "langue": langue, "publie_le": None, "evenement_id": None, "reprise_de": None}))
    envoyes = []

    class Client:
        def __init__(self, *a):
            from veille.llm import Budget
            self.budget = Budget(5)

        def appeler(self, modele, systeme, message, max_tokens=4096):
            import json
            lot = json.loads(message.split("\n", 1)[1])
            envoyes.extend(a["titre"] for a in lot)
            return json.dumps([{"i": a["i"], "pertinent": True, "score": 5, "echiquier": "concurrentiel",
                                "questions": ["Q4"], "liens": [], "resume": "e-méthane"} for a in lot])

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_daily, "ClientLLM", Client)
    stats = {"nb_tries": 0, "nb_appels_llm": 0}
    run_daily.trier(base, config.parametres(), base.hypotheses_ouvertes(), [], stats, [])
    assert envoyes == ["東京ガス、e-メタン製造を拡大"]


# ───────────── Brave ─────────────

def test_brave_actualites_et_web(monkeypatch):
    appels = []

    def get(url, params, headers, timeout):
        appels.append((url, params["q"], headers["X-Subscription-Token"]))
        if "/news/" in url:
            return Rep(json_={"results": [{"url": "https://www.canarymedia.com/a", "title": "Gas utility pilot",
                                           "description": "Pilot <b>approved</b>", "page_age": "2026-12-06T10:00:00"}]})
        return Rep(json_={"web": {"results": [{"url": "https://www.cpuc.ca.gov/b", "title": "CPUC decision", "description": ""}]}})

    monkeypatch.setattr("veille.collect.requests.get", get)
    actu = rechercher_brave("k", "gas utility pilot", "en", "s", "serper")
    web = rechercher_brave("k", "site:cpuc.ca.gov gas transition", "en", "s", "serper")
    assert "/news/" in appels[0][0] and "/web/" in appels[1][0] and appels[0][2] == "k"
    assert actu[0]["extrait"] == "Pilot approved" and actu[0]["publie_le"].startswith("2026-12-06")
    assert web[0]["domaine"] == "ca.gov" and web[0]["publie_le"] is None


def test_brave_erreur_http(monkeypatch):
    monkeypatch.setattr("veille.collect.requests.get", lambda *a, **k: Rep(429, texte="rate limited"))
    with pytest.raises(ErreurBrave) as ex:
        rechercher_brave("k", "q", "en", "s", "serper")
    assert ex.value.statut == 429


def _plan(n):
    return [{"requete": f"q{k}", "langue": "en", "source_id": "s", "origine": "serper"} for k in range(n)]


def test_serper_refuse_brave_prend_le_relais(monkeypatch):
    serper, brave, ddg = [], [], []

    def refus(cle, requete, *a):
        serper.append(requete)
        raise ErreurSerper(400, "Not enough credits")

    monkeypatch.setattr(run_daily, "rechercher_serper", refus)
    monkeypatch.setattr(run_daily, "rechercher_brave", lambda cle, requete, *a: brave.append(requete) or [{"url": requete}])
    monkeypatch.setattr(run_daily, "rechercher_ddg", lambda requete, *a: ddg.append(requete) or [])
    monkeypatch.setattr(run_daily.time, "sleep", lambda s: None)
    monkeypatch.setenv("SERPER_API_KEY", "x")
    monkeypatch.setenv("BRAVE_API_KEY", "y")
    stats, erreurs = {"nb_requetes_serper": 0}, []
    items = run_daily.rechercher(_plan(4), config.parametres(), stats, erreurs)
    assert serper == ["q0"] and brave == ["q0", "q1", "q2", "q3"] and ddg == []
    assert len(items) == 4 and stats["_nb_requetes_brave"] == 4 and "bascule sur Brave" in erreurs[0]


def test_brave_refuse_duckduckgo_prend_le_relais(monkeypatch):
    brave, ddg = [], []

    def refus(cle, requete, *a):
        brave.append(requete)
        raise ErreurBrave(402, "quota")

    monkeypatch.setattr(run_daily, "rechercher_brave", refus)
    monkeypatch.setattr(run_daily, "rechercher_ddg", lambda requete, *a: ddg.append(requete) or [])
    monkeypatch.setattr(run_daily.time, "sleep", lambda s: None)
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    monkeypatch.setenv("BRAVE_API_KEY", "y")
    erreurs = []
    run_daily.rechercher(_plan(3), config.parametres(), {"nb_requetes_serper": 0}, erreurs)
    assert brave == ["q0"] and ddg == ["q0", "q1", "q2"]
    assert any("Brave refuse" in e for e in erreurs)


def test_sante_des_sources_inclut_gdelt(base, monkeypatch, capsys):
    from veille import check_sources

    monkeypatch.setattr(check_sources, "Base", lambda *a, **k: base)
    monkeypatch.setattr(check_sources, "collecter_rss", lambda s, depuis: [])
    monkeypatch.setattr(check_sources.time, "sleep", lambda s: None)

    def gdelt(requete, source_id, maximum, periode):
        if source_id == "gdelt_e_methane":
            raise ErreurSource("GDELT refuse la requête : syntaxe")
        return [{"langue": "ja"}, {"langue": "en"}, {"langue": "ja"}]

    monkeypatch.setattr(check_sources, "rechercher_gdelt", gdelt)
    assert check_sources.main() == 0
    sortie = capsys.readouterr().out
    assert "## Requêtes GDELT" in sortie and "ja 2, en 1" in sortie and "❌ GDELT refuse" in sortie
    s = base.t("sources").select("*").eq("id", "gdelt_e_methane").execute().data[0]
    assert s["echecs_consecutifs"] == 1
