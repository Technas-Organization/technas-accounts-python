"""AGENTS.md et llms.txt suivent le code : ce sont les fichiers que lisent les agents de code des clients.
Un appel public ajouté au SDK et oublié dans AGENTS.md échoue ici, comme une erreur du contrat non expliquée."""

import inspect
import json
import re
from pathlib import Path

import pytest

import technas_accounts
from technas_accounts import TechnasAccounts

RACINE = Path(__file__).resolve().parent.parent
AGENTS = (RACINE / "AGENTS.md").read_text(encoding="utf-8")
LLMS = (RACINE / "llms.txt").read_text(encoding="utf-8")
CONTRAT = json.loads((RACINE / "contract" / "accounts-contract.v1.json").read_text(encoding="utf-8"))


def _appels():
    client = TechnasAccounts("tps_test_pk_demo12345678.whsec_demo")
    trouves = ["accounts.config"]
    for groupe in ("users", "roles", "tokens"):
        objet = getattr(client, groupe)
        trouves += [f"accounts.{groupe}.{n}" for n in dir(objet) if not n.startswith("_") and inspect.ismethod(getattr(objet, n))]
    return trouves


def test_la_garde_voit_les_appels():
    assert {"accounts.users.resolve", "accounts.users.set_roles", "accounts.tokens.verify", "accounts.roles.declare"} <= set(_appels())
    assert len(_appels()) >= 11


@pytest.mark.parametrize("texte", [AGENTS, LLMS], ids=["AGENTS.md", "llms.txt"])
def test_chaque_appel_public_y_est(texte):
    assert [a for a in _appels() if f"{a}(" not in texte] == []
    assert f"technas-accounts-python@v{technas_accounts.__version__}" in texte


@pytest.mark.parametrize("texte", [AGENTS, LLMS], ids=["AGENTS.md", "llms.txt"])
def test_chaque_erreur_du_contrat_y_est(texte):
    codes = [e["body"]["code"] for e in CONTRAT["errors"]]
    assert len(codes) >= 6 and [c for c in codes if f"`{c}`" not in texte] == []


def test_les_exemples_compilent_et_les_recettes_y_sont():
    blocs = re.findall(r"```python\n(.*?)```", AGENTS, flags=re.S)
    assert len(blocs) >= 2
    for bloc in blocs:
        compile(bloc, "AGENTS.md", "exec")
    assert len(re.findall(r"^### [1-5]\. ", AGENTS, flags=re.M)) == 5
    assert "aucun appel pour supprimer un compte" in AGENTS
