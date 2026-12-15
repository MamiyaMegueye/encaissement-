"""
PRÉVISION DES ENCAISSEMENTS DE L'ANNÉE 2027
===========================================
Données : encaissements de 2026 uniquement (janvier -> dernier mois disponible, novembre compris).
Contrainte : le total annuel 2027 prévu ne peut pas être inférieur à PLANCHER_ANNUEL.

Modèle (par centre, particuliers et État séparés) :
  - Particuliers : niveau mensuel. Plusieurs méthodes (moyenne, médiane, lissage exponentiel,
    tendance, dernier mois) sont comparées par validation chronologique : les MOIS_TEST derniers
    mois sont cachés, prévus, puis comparés au réel. La plus précise est retenue.
  - État : paiements irréguliers -> montant 2026 annualisé et reconduit.
  - Changement de niveau : si les derniers mois sont nettement plus hauts (ou plus bas) que le
    début d'année (rupture détectée sur la série nationale), seuls les mois depuis la rupture servent
    à calculer le niveau des particuliers (RUPTURE = "auto").
  - Contrainte globale : si le total prévu < plancher, toute la prévision est relevée dans la même
    proportion (chaque mois, chaque centre) pour atteindre exactement le plancher.

Commandes (depuis backend\\modele_objectifs, venv activé) :
    python prevision_2027.py --extraire   met à jour encaissements.csv depuis DuckDB (backend arrêté)
    python prevision_2027.py              prévision seule, sur encaissements.csv
Résultat : sorties/prevision_2027.xlsx
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# ----------------------------------------------------------------- paramètres
ANNEE_BASE = "2026"
ANNEE_PREV = "2027"
PLANCHER_ANNUEL = 1_500_000_000     # MRU (= 15 milliards d'anciennes ouguiyas)
MOIS_TEST = 3                       # mois cachés pour la validation
SEUIL_EXC = 2.5                     # particuliers : mois > 2,5 x médiane du centre écrêtés
ALPHAS = [0.1, 0.2, 0.3, 0.5, 0.7]  # lissage exponentiel testés
Z90 = 1.645                         # intervalle à 90 %
RUPTURE = "auto"                    # "auto" = détection d'un changement de niveau ; None = aucune ;
                                    # "AAAA-MM" = forcer le 1er mois du nouveau niveau
SEUIL_RUPTURE = 0.10                # écart de niveau minimal (10 %) pour retenir une rupture
MIN_MOIS_APRES = 2                  # mois minimum après la rupture

ICI = Path(__file__).resolve().parent
FICHIER = ICI / "donnees" / "encaissements.csv"
ZONES = ICI / "donnees" / "zones.csv"
SORTIE = ICI / "sorties" / f"prevision_{ANNEE_PREV}.xlsx"
MOIS_PREV = [f"{ANNEE_PREV}-{m:02d}" for m in range(1, 13)]


# ----------------------------------------------------------------- extraction (encaissements seuls)
def extraire():
    import extraction
    from src.api import service, store
    try:
        extraction.extraire_encaissements()
    except store.BaseLocaleIndisponible as exc:
        sys.exit(f"❌ {exc}\n   Arrêtez le backend (uvicorn) puis relancez.")
    finally:
        try:
            service.arreter()
        except Exception:
            pass
        store.fermer()


# ----------------------------------------------------------------- méthodes de niveau
def ses(x, alpha):
    niv = x[0]
    for v in x[1:]:
        niv = alpha * v + (1 - alpha) * niv
    return niv


def niveau(x, methode):
    """Retourne une fonction h -> valeur prévue h mois après la fin de la série x."""
    x = np.asarray(x, float)
    if len(x) == 0:
        return lambda h: 0.0
    if methode == "moyenne":
        v = x.mean(); return lambda h: v
    if methode == "mediane":
        v = np.median(x); return lambda h: v
    if methode == "dernier_mois":
        v = x[-1]; return lambda h: v
    if methode.startswith("lissage_"):
        v = ses(x, float(methode.split("_")[1])); return lambda h: v
    if methode == "tendance":
        if len(x) < 3:
            v = x.mean(); return lambda h: v
        b, n = np.polyfit(np.arange(len(x)), x, 1), len(x)
        return lambda h: max(np.polyval(b, n - 1 + h), 0.0)
    raise ValueError(methode)


METHODES = ["moyenne", "mediane", "dernier_mois", "tendance"] + [f"lissage_{a}" for a in ALPHAS]
LIBELLES = {
    "moyenne": f"Moyenne des mois {ANNEE_BASE}",
    "mediane": f"Médiane des mois {ANNEE_BASE}",
    "dernier_mois": "Dernier mois connu",
    "tendance": f"Tendance linéaire {ANNEE_BASE}",
    **{f"lissage_{a}": f"Lissage exponentiel (alpha={a})" for a in ALPHAS},
}


def ecreter(df):
    med = df.median(axis=1)
    return df.clip(upper=(med * SEUIL_EXC).where(med > 0), axis=0)


# ----------------------------------------------------------------- données
def charger():
    e = pd.read_csv(FICHIER, sep=";", encoding="utf-8-sig", dtype={"mois": str})
    e = e[e["mois"].str[:4] == ANNEE_BASE]
    if e.empty:
        sys.exit(f"Aucun encaissement {ANNEE_BASE} dans {FICHIER}")
    mois = sorted(e["mois"].unique())
    piv = lambda col: e.pivot_table(index="centre", columns="mois", values=col,
                                    aggfunc="sum").reindex(columns=mois).fillna(0.0)
    prives, etat = piv("montant_prives"), piv("montant_etat")
    noms = pd.DataFrame(index=prives.index)
    if ZONES.exists():
        z = pd.read_csv(ZONES, sep=";", encoding="utf-8-sig").drop_duplicates("centre").set_index("centre")
        noms = noms.join(z[["nom_centre", "zone"]])
    else:
        noms["nom_centre"], noms["zone"] = "", ""
    return prives, etat, mois, noms.fillna("")


# ----------------------------------------------------------------- validation
def valider(prives):
    n = prives.shape[1]
    if n <= MOIS_TEST + 2:
        sys.exit(f"Pas assez de mois {ANNEE_BASE} ({n}) pour valider.")
    train = ecreter(prives.iloc[:, : n - MOIS_TEST])
    test = prives.iloc[:, n - MOIS_TEST:]
    reel_c, reel_nat = test.sum(axis=1), test.values.sum()
    lignes = []
    for m in METHODES:
        pred_c = pd.Series({c: sum(niveau(train.loc[c].values, m)(h) for h in range(1, MOIS_TEST + 1))
                            for c in train.index})
        nat = pred_c.sum()
        lignes.append({"methode": m, "libelle": LIBELLES[m], "prevu": nat, "reel": reel_nat,
                       "erreur_nationale_%": 100 * (nat - reel_nat) / reel_nat,
                       "erreur_par_centre_%": 100 * (pred_c - reel_c).abs().sum() / reel_c.sum()})
    v = pd.DataFrame(lignes).sort_values("erreur_par_centre_%").reset_index(drop=True)
    return v, v.loc[0, "methode"], list(test.columns)


# ----------------------------------------------------------------- rupture de niveau
def detecter_rupture(prives, mois):
    """Rupture unique sur la série nationale des particuliers : le point qui minimise l'erreur
    (moyenne avant / moyenne après). Retenue si l'écart de niveau >= SEUIL_RUPTURE et
    s'il dépasse 2 écarts-types de la période d'avant."""
    if RUPTURE is None:
        return None, None
    if RUPTURE != "auto":
        return (RUPTURE, None) if RUPTURE in mois else (None, None)
    x = prives.sum().values
    n, best = len(x), None
    for k in range(3, n - MIN_MOIS_APRES + 1):
        a, b = x[:k], x[k:]
        sse = ((a - a.mean()) ** 2).sum() + ((b - b.mean()) ** 2).sum()
        if best is None or sse < best[0]:
            best = (sse, k)
    if best is None:
        return None, None
    k = best[1]
    a, b = x[:k], x[k:]
    ecart = b.mean() / a.mean() - 1
    signif = abs(b.mean() - a.mean()) > 2 * a.std(ddof=1) / np.sqrt(len(b))
    info = {"mois": mois[k], "avant": a.mean(), "apres": b.mean(), "ecart": ecart, "signif": signif}
    return (mois[k], info) if abs(ecart) >= SEUIL_RUPTURE and signif else (None, info)


# ----------------------------------------------------------------- prévision
def prevoir(prives, etat, methode, mois, rupture=None):
    p = ecreter(prives)
    if rupture:                                   # nouveau niveau : moyenne depuis la rupture
        p = p[[m for m in mois if m >= rupture]]
        methode = "moyenne"
    niv = pd.Series({c: niveau(p.loc[c].values, methode)(1) for c in p.index})
    prev = pd.DataFrame({"prives_mensuel": niv,
                         "etat_mensuel": etat.sum(axis=1) / len(mois)})      # État annualisé / 12
    prev["total_mensuel"] = prev["prives_mensuel"] + prev["etat_mensuel"]
    brut = 12 * prev["total_mensuel"].sum()

    # fourchette à 90 % (dispersion mensuelle des particuliers, ± 50 % de l'État)
    nat = ecreter(prives).sum().values
    sigma = np.std(nat - nat.mean(), ddof=1)
    etat_an = 12 * prev["etat_mensuel"].sum()
    marge = Z90 * sigma * np.sqrt(12) + 0.5 * etat_an
    fourchette = (brut - marge, brut + marge)

    # contrainte globale : total annuel >= plancher
    coef = max(1.0, PLANCHER_ANNUEL / brut)
    prev["prevision_mensuelle"] = prev["total_mensuel"] * coef
    prev["prevision_" + ANNEE_PREV] = 12 * prev["prevision_mensuelle"]
    return prev, brut, coef, fourchette


# ----------------------------------------------------------------- export Excel
ENTETE = PatternFill("solid", fgColor="1F4E78")


def mettre_en_forme(ws, formats):
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = ENTETE
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, col in enumerate(ws.columns, 1):
        larg = max(len(str(c.value)) if c.value is not None else 0 for c in col)
        ws.column_dimensions[get_column_letter(i)].width = min(max(10, larg + 2), 45)
        fmt = formats.get(ws.cell(1, i).value, "#,##0")
        for c in col[1:]:
            if isinstance(c.value, (int, float)):
                c.number_format = fmt
    ws.freeze_panes = "B2"


def exporter(prives, etat, mois, noms, valid, methode, mois_test, prev, brut, coef, fourchette, rupture, info):
    SORTIE.parent.mkdir(exist_ok=True)
    reel = prives.values.sum() + etat.values.sum()
    annualise = reel * 12 / len(mois)
    final = prev["prevision_" + ANNEE_PREV].sum()
    synth = pd.DataFrame([
        ("Données utilisées", f"encaissements {mois[0]} à {mois[-1]} ({len(mois)} mois)"),
        ("Changement de niveau détecté", f"à partir de {rupture}" if rupture else "aucun"),
        ("Niveau particuliers avant / après", f"{info['avant'] / 1e6:,.1f} M / {info['apres'] / 1e6:,.1f} M "
                                             f"({100 * info['ecart']:+.1f} %)" if info else "—"),
        ("Méthode retenue (particuliers)",
         f"Moyenne des mois depuis {rupture}" if rupture else LIBELLES[methode]),
        ("Erreur de validation sans rupture (national)", f"{valid.loc[0, 'erreur_nationale_%']:+.1f} %"),
        (f"Encaissé {ANNEE_BASE} (mois connus)", reel),
        (f"{ANNEE_BASE} annualisé", annualise),
        (f"Prévision {ANNEE_PREV} du modèle", brut),
        ("Fourchette à 90 % — bas", fourchette[0]),
        ("Fourchette à 90 % — haut", fourchette[1]),
        ("Plancher annuel imposé", PLANCHER_ANNUEL),
        ("Plancher appliqué ?", "Oui" if coef > 1 else "Non"),
        ("Coefficient appliqué", f"x {coef:.4f}"),
        (f"PRÉVISION {ANNEE_PREV} RETENUE", final),
        ("Prévision mensuelle moyenne", final / 12),
        (f"Évolution vs {ANNEE_BASE} annualisé", f"{100 * (final / annualise - 1):+.1f} %"),
    ], columns=["Indicateur", "Valeur"])

    nat_mens = pd.DataFrame({
        "mois": MOIS_PREV + ["TOTAL"],
        "prevision_modele": [prev["total_mensuel"].sum()] * 12 + [brut],
        "prevision_retenue": [prev["prevision_mensuelle"].sum()] * 12 + [final],
    })

    centres = noms.join(prev).reset_index().rename(columns={"index": "centre"})
    centres = centres.sort_values("prevision_" + ANNEE_PREV, ascending=False)

    mensuel = noms.join(pd.DataFrame({m: prev["prevision_mensuelle"] for m in MOIS_PREV}))
    mensuel = mensuel.reset_index().rename(columns={"index": "centre"})
    mensuel["total"] = mensuel[MOIS_PREV].sum(axis=1)

    nat_hist = pd.DataFrame({"mois": mois, "particuliers": prives.sum().values, "etat": etat.sum().values})
    nat_hist["total"] = nat_hist["particuliers"] + nat_hist["etat"]
    hist = noms.join(prives + etat).reset_index().rename(columns={"index": "centre"})
    hist["total"] = hist[mois].sum(axis=1)

    with pd.ExcelWriter(SORTIE, engine="openpyxl") as xw:
        synth.to_excel(xw, sheet_name="Synthèse", index=False)
        nat_mens.to_excel(xw, sheet_name=f"National {ANNEE_PREV}", index=False)
        centres.to_excel(xw, sheet_name="Par centre", index=False)
        mensuel.to_excel(xw, sheet_name=f"Centre x mois {ANNEE_PREV}", index=False)
        valid.to_excel(xw, sheet_name="Validation", index=False)
        nat_hist.to_excel(xw, sheet_name=f"Réel {ANNEE_BASE} national", index=False)
        hist.to_excel(xw, sheet_name=f"Réel {ANNEE_BASE} par centre", index=False)
        fmt = {"erreur_nationale_%": "0.0", "erreur_par_centre_%": "0.0", "centre": "0"}
        for ws in xw.book.worksheets:
            mettre_en_forme(ws, fmt)
        ws = xw.book["Synthèse"]
        ws.column_dimensions["A"].width = 40; ws.column_dimensions["B"].width = 40
        r = ws.max_row + 2
        for i, t in enumerate([
            f"Base : encaissements {ANNEE_BASE} uniquement ; répartition mensuelle plate "
            f"(un seul exemplaire de chaque mois : saisonnalité non estimable).",
            "État : paiements irréguliers, montant annualisé et reconduit.",
            "Plancher : si la prévision du modèle est inférieure, elle est relevée proportionnellement.",
        ]):
            ws.cell(r + i, 1, t).font = Font(italic=True)
        ws = xw.book["Validation"]
        ws.cell(ws.max_row + 2, 1, f"{len(mois) - MOIS_TEST} premiers mois -> prévision de "
                                   f"{', '.join(mois_test)} comparée au réel.")


def main():
    md = lambda v: f"{v / 1e6:,.1f} M".replace(",", " ")
    if "--extraire" in sys.argv:
        extraire()
    prives, etat, mois, noms = charger()
    valid, methode, mois_test = valider(prives)
    rupture, info = detecter_rupture(prives, mois)
    prev, brut, coef, fourchette = prevoir(prives, etat, methode, mois, rupture)
    exporter(prives, etat, mois, noms, valid, methode, mois_test, prev, brut, coef, fourchette, rupture, info)
    final = prev["prevision_" + ANNEE_PREV].sum()
    print(f"Données : {mois[0]} -> {mois[-1]} ({len(mois)} mois), {len(prives)} centres")
    if mois[-1] < f"{ANNEE_BASE}-11":
        print(f"⚠ Le dernier mois est {mois[-1]} : lancez d'abord  python prevision_2027.py --extraire")
    if rupture:
        print(f"Changement de niveau à partir de {rupture} : particuliers {md(info['avant'])} -> "
              f"{md(info['apres'])} par mois ({100 * info['ecart']:+.1f} %)" if info else
              f"Changement de niveau forcé à partir de {rupture}")
        print(f"Méthode : moyenne des mois depuis {rupture}")
    else:
        print(f"Méthode : {LIBELLES[methode]} (validation {valid.loc[0, 'erreur_nationale_%']:+.1f} % national)")
    print(f"Prévision {ANNEE_PREV} du modèle : {md(brut)}  (90 % : {md(fourchette[0])} – {md(fourchette[1])})")
    print(f"Plancher {md(PLANCHER_ANNUEL)} : {'appliqué (x %.3f)' % coef if coef > 1 else 'respecté'}")
    print(f"PRÉVISION {ANNEE_PREV} RETENUE : {md(final)}  ({md(final / 12)} par mois)")
    print(f"Fichier : {SORTIE}")


if __name__ == "__main__":
    main()
