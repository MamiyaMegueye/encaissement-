"""Export « Réalisation des objectifs » : même modèle que le tableau de la DSP
(EXP | CENTRE | Encais. | Objectifs | T° Réalis.), bloc par zone, avec les
totaux du fichier d'objectifs (Total Zone…, Total Nouakchott, Total SNDE…).

La structure (ordre des centres, titres de zones, lignes de total) est reprise
telle quelle du fichier referentiel/objectifs_AAAA-MM.xlsx du mois ; seuls les
encaissements viennent de la plateforme."""
from __future__ import annotations

import io
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

# Palette « bleu dégradé » des exports alertes-baisse.
_NAVY = "0C2D5C"
_DEGRADE = ("1E3A8A", "1E4DA8", "2560B5", "2D73C3", "3586D0")
_CLAIR = "DBEAFE"
_ZEBRE = "F0F7FF"
_TEXTE = "0F172A"
_POLICE = "Calibri"
_FIN = Side(style="thin", color="BFDBFE")
_CADRE = Border(left=_FIN, right=_FIN, top=_FIN, bottom=_FIN)
_NOMBRE = '#,##0'
_PCT = '0.00%'


SEUIL_ROUGE = 0.50          # réalisation sous 50 % : cellule en rouge
_ROUGE_FOND = "FDE2E1"
_ROUGE_TEXTE = "B42318"


def _fond(c):
    return PatternFill("solid", fgColor=c)


def _txt(v) -> str:
    return " ".join(str(v or "").replace("\xa0", " ").split())


def _sans_accent(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").upper()


def structure(chemin) -> list[dict]:
    """Lignes du fichier d'objectifs : zone / centre / total, dans l'ordre."""
    wb = load_workbook(chemin, read_only=True, data_only=True)
    elements: list[dict] = []
    try:
        for ligne in wb.worksheets[0].iter_rows(values_only=True):
            ligne = list(ligne) + [None] * 4
            code, nom, obj = ligne[1], ligne[2], ligne[3]
            if code is None or _txt(code) == "":
                continue
            if isinstance(code, (int, float)) or _txt(code).isdigit():
                try:
                    o = float(obj) if obj not in (None, "") else None
                except (TypeError, ValueError):
                    o = None
                elements.append({"type": "centre", "code": str(int(float(code))), "nom": _txt(nom), "objectif": o})
            else:
                lib = _txt(code)
                if lib.upper().startswith("EXP"):
                    continue
                if lib.upper().startswith("TOTAL"):
                    elements.append({"type": "total", "libelle": lib})
                elif nom is None:
                    elements.append({"type": "zone", "libelle": lib})
    finally:
        wb.close()
    return elements


def classeur(elements: list[dict], encaisse: dict[str, float], titre: str,
             garder=None) -> bytes:
    """`encaisse` : code centre -> encaissé ; `garder(code)` : filtre des centres."""
    # 1. blocs par zone, totaux
    blocs, courant, sortie = [], None, []
    for e in elements:
        if e["type"] == "zone":
            courant = {"zone": e["libelle"], "centres": [], "total": None}
            blocs.append(courant)
            sortie.append(("bloc", courant))
        elif e["type"] == "centre" and courant is not None:
            if garder is None or garder(e["code"]):
                courant["centres"].append(e)
        elif e["type"] == "total":
            if courant is not None and courant["total"] is None:
                courant["total"] = e["libelle"]
            else:
                sortie.append(("agregat", e["libelle"]))

    def somme(liste):
        enc = sum(encaisse.get(c["code"], 0.0) for c in liste)
        obj = sum(c["objectif"] or 0.0 for c in liste)
        return enc, obj

    wb = Workbook()
    ws = wb.active
    ws.title = "Réalisation"
    ws.sheet_view.showGridLines = False
    for col, larg in zip("ABCDE", (10, 30, 18, 18, 15)):
        ws.column_dimensions[col].width = larg
    ws.merge_cells("A1:E1")
    ws["A1"] = titre
    ws["A1"].fill = _fond(_NAVY)
    ws["A1"].font = Font(name=_POLICE, bold=True, size=14, color="FFFFFF")
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 32
    r = 3

    def entete(r):
        for i, lib in enumerate(("EXP", "CENTRE", "Encais.", "Objectifs", "T° Réalis."), 1):
            c = ws.cell(r, i, lib)
            c.fill, c.border = _fond(_DEGRADE[i - 1]), _CADRE
            c.font = Font(name=_POLICE, bold=True, size=11, color="FFFFFF")
            c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[r].height = 26

    def valeurs(r, enc, obj, police, fond):
        for i, v in ((3, enc), (4, obj)):
            c = ws.cell(r, i, round(v))
            c.number_format, c.border, c.font = _NOMBRE, _CADRE, police
            if fond:
                c.fill = fond
        taux = (enc / obj) if obj else None
        c = ws.cell(r, 5, taux)
        c.number_format, c.border, c.font = _PCT, _CADRE, police
        c.alignment = Alignment(horizontal="center")
        if fond:
            c.fill = fond
        if taux is not None and taux < SEUIL_ROUGE:
            # Réalisation < 50 % : rouge doux, texte rouge foncé en gras
            c.fill = _fond(_ROUGE_FOND)
            c.font = Font(name=_POLICE, bold=True, size=police.sz or 10, color=_ROUGE_TEXTE)

    def ligne_total(r, lib, enc, obj, general=False):
        fond = _fond(_NAVY if general else _CLAIR)
        police = Font(name=_POLICE, bold=True, size=11, color="FFFFFF" if general else _NAVY)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        for i in (1, 2):
            ws.cell(r, i).fill, ws.cell(r, i).border = fond, _CADRE
        c = ws.cell(r, 1, lib)
        c.font = police
        c.alignment = Alignment(horizontal="center", vertical="center")
        valeurs(r, enc, obj, police, fond)
        ws.row_dimensions[r].height = 22

    faits = []
    for genre, x in sortie:
        if genre == "bloc":
            if not x["centres"]:
                continue
            ws.cell(r, 1, x["zone"]).font = Font(name=_POLICE, bold=True, size=12, color=_NAVY)
            r += 1
            entete(r)
            r += 1
            # Centres de la zone triés par taux de réalisation décroissant
            # (sans objectif : en fin de bloc).
            def _taux(e):
                o_ = e["objectif"] or 0.0
                return encaisse.get(e["code"], 0.0) / o_ if o_ else float("-inf")
            x["centres"] = sorted(x["centres"], key=_taux, reverse=True)
            for n, e in enumerate(x["centres"]):
                zebre = _fond(_ZEBRE) if n % 2 else None
                police = Font(name=_POLICE, size=10, color=_TEXTE)
                c = ws.cell(r, 1, int(e["code"]) if str(e["code"]).isdigit() else e["code"])
                c.fill, c.border = _fond(_CLAIR), _CADRE
                c.font = Font(name=_POLICE, bold=True, size=10, color=_NAVY)
                c.alignment = Alignment(horizontal="center")
                c = ws.cell(r, 2, e["nom"])
                c.border, c.font = _CADRE, police
                if zebre:
                    c.fill = zebre
                valeurs(r, encaisse.get(e["code"], 0.0), e["objectif"] or 0.0, police, zebre)
                r += 1
            enc, obj = somme(x["centres"])
            ligne_total(r, x["total"] or f"Total {x['zone']}", enc, obj)
            faits.append(x)
            r += 2
        else:
            # Total Nouakchott / Interieur : blocs dont la zone contient le mot ;
            # Total SNDE (ou autre) : tous les blocs.
            mot = _sans_accent(x.replace("Total", "").strip())
            choisis = [b for b in faits if mot and mot in _sans_accent(b["zone"])] or \
                      ([] if mot and any(mot in _sans_accent(b["zone"]) for b in blocs) else faits)
            if not choisis:
                continue
            enc, obj = somme([c for b in choisis for c in b["centres"]])
            ligne_total(r, x, enc, obj, general=True)
            r += 2
    ws.freeze_panes = "A2"
    ws.page_setup.orientation = "portrait"
    ws.sheet_properties.pageSetUpPr.fitToPage = True   # A4 : les 5 colonnes sur la largeur
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
