"""Envoi des rapports des chutes par WhatsApp (API Cloud de Meta).

Le fichier Excel est d'abord téléversé chez Meta (identifiant de média), puis
envoyé dans l'en-tête « Document » du modèle approuvé, avec les variables du
texte : {{1}} date (et, si WHATSAPP_VARIABLES_DG=3, {{2}} secteurs en chute, {{3}} perte en MRU).

Destinataires : backend/referentiel/destinataires_whatsapp.xlsx
(colonnes TYPE = DG ou CENTRE, CENTRE = code du centre, NOM, TELEPHONE au
format international sans + ni espaces, ex. 22236123456).

Seule la bibliothèque standard est utilisée (pas de dépendance à installer).
"""
from __future__ import annotations

import csv
import json
import logging
import mimetypes
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime
from pathlib import Path

from .config import get_settings

log = logging.getLogger("controle.whatsapp")

DOSSIER_BACKEND = Path(__file__).resolve().parents[2]
FICHIER_DESTINATAIRES = DOSSIER_BACKEND / "referentiel" / "destinataires_whatsapp.xlsx"
JOURNAL_ENVOIS = DOSSIER_BACKEND / "logs" / "envois_whatsapp.csv"
_MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ErreurWhatsApp(RuntimeError):
    pass


def _url(chemin: str) -> str:
    s = get_settings()
    return f"https://graph.facebook.com/{s.whatsapp_api_version}/{chemin}"


def _requete(req: urllib.request.Request) -> dict:
    req.add_header("Authorization", f"Bearer {get_settings().whatsapp_token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as rep:
            return json.loads(rep.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        corps = exc.read().decode("utf-8", "replace")
        try:
            message = json.loads(corps).get("error", {}).get("message", corps)
        except ValueError:
            message = corps
        raise ErreurWhatsApp(f"Meta a refusé la demande ({exc.code}) : {message}") from exc
    except urllib.error.URLError as exc:
        raise ErreurWhatsApp(f"Meta injoignable : {exc.reason}") from exc


def televerser(chemin: Path) -> str:
    """Téléverse un fichier chez Meta ; retourne l'identifiant du média."""
    s = get_settings()
    mime = _MIME_XLSX if chemin.suffix.lower() == ".xlsx" else (mimetypes.guess_type(chemin.name)[0] or "application/octet-stream")
    limite = uuid.uuid4().hex
    morceaux = []
    for nom, valeur in (("messaging_product", "whatsapp"), ("type", mime)):
        morceaux.append(f'--{limite}\r\nContent-Disposition: form-data; name="{nom}"\r\n\r\n{valeur}\r\n'.encode())
    morceaux.append(
        f'--{limite}\r\nContent-Disposition: form-data; name="file"; filename="{chemin.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n".encode() + chemin.read_bytes() + b"\r\n")
    morceaux.append(f"--{limite}--\r\n".encode())
    req = urllib.request.Request(_url(f"{s.whatsapp_phone_number_id}/media"), data=b"".join(morceaux), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={limite}")
    return _requete(req)["id"]


def noter_envoi(telephone: str, wamid: str, modele: str, texte: str = "", fichier: str = ""):
    """Note le message envoyé dans le journal du webhook partagé (snde-bot), pour
    qu'il apparaisse dans « Conversations ». Sans effet si WA_JOURNAL_URL est vide ;
    une erreur ici n'annule jamais l'envoi WhatsApp."""
    s = get_settings()
    if not s.whatsapp_journal_url:
        return
    corps = {"telephone": telephone, "wamid": wamid, "modele": modele,
             "texte": texte, "fichier": fichier, "auteur": s.whatsapp_journal_auteur}
    req = urllib.request.Request(s.whatsapp_journal_url, data=json.dumps(corps).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Journal-Cle", s.whatsapp_journal_cle)
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception as exc:  # webhook éteint : l'envoi reste valable
        log.info("Journal du webhook non mis à jour (%s) : %s", telephone, exc)


def envoyer_modele(telephone: str, modele: str, media_id: str, nom_fichier: str, variables: list[str],
                   langue: str | None = None) -> str:
    """Envoie un modèle avec document en en-tête ; retourne l'identifiant du message."""
    s = get_settings()
    corps = {
        "messaging_product": "whatsapp",
        "to": telephone,
        "type": "template",
        "template": {
            "name": modele,
            "language": {"code": langue or s.whatsapp_langue},
            "components": [
                {"type": "header", "parameters": [
                    {"type": "document", "document": {"id": media_id, "filename": nom_fichier}}]},
                {"type": "body", "parameters": [{"type": "text", "text": v} for v in variables]},
            ],
        },
    }
    req = urllib.request.Request(_url(f"{s.whatsapp_phone_number_id}/messages"),
                                 data=json.dumps(corps).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    wamid = _requete(req)["messages"][0]["id"]
    noter_envoi(telephone, wamid, modele, " · ".join(variables), nom_fichier)
    return wamid


def destinataires() -> list[dict]:
    """Lignes du fichier des destinataires : TYPE, CENTRE, NOM, TELEPHONE."""
    if not FICHIER_DESTINATAIRES.exists():
        return []
    from openpyxl import load_workbook
    feuille = load_workbook(FICHIER_DESTINATAIRES, read_only=True, data_only=True).worksheets[0]
    lignes = feuille.iter_rows(values_only=True)
    entete = [str(v or "").strip().upper() for v in next(lignes)]
    resultat = []
    for ligne in lignes:
        d = dict(zip(entete, ligne))
        tel = "".join(ch for ch in str(d.get("TELEPHONE") or "") if ch.isdigit())
        if not tel or "X" in str(d.get("TELEPHONE") or "").upper():
            continue
        centre = d.get("CENTRE")
        resultat.append({
            "type": str(d.get("TYPE") or "").strip().upper(),
            "centre": str(int(centre) if isinstance(centre, float) else centre).strip() if centre is not None else "",
            "nom": str(d.get("NOM") or "").strip(),
            "telephone": tel,
        })
    return resultat


def _journaliser(jour: date, destinataire: dict, fichier: str, resultat: str):
    JOURNAL_ENVOIS.parent.mkdir(exist_ok=True)
    nouveau = not JOURNAL_ENVOIS.exists()
    with JOURNAL_ENVOIS.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if nouveau:
            w.writerow(["envoye_le", "jour_rapport", "type", "centre", "nom", "telephone", "fichier", "resultat"])
        w.writerow([datetime.now().strftime("%d/%m/%Y"), jour.strftime("%d/%m/%Y"), destinataire["type"],
                    destinataire["centre"], destinataire["nom"], destinataire["telephone"], fichier, resultat])


def _montant(v: float) -> str:
    return f"{abs(v):,.0f}".replace(",", " ")


def envoyer_rapport_dg(fichier: Path, jour: date, nb_chutes: int, perte: float,
                       numero_test: str | None = None) -> list[dict]:
    """Envoie la synthèse DG à chaque destinataire DG (ou au seul `numero_test`)."""
    s = get_settings()
    if not s.whatsapp_configure:
        raise ErreurWhatsApp("WHATSAPP_TOKEN et WHATSAPP_PHONE_NUMBER_ID manquent dans backend/.env")
    cibles = ([{"type": "TEST", "centre": "", "nom": "Test", "telephone": numero_test}] if numero_test
              else [d for d in destinataires() if d["type"] == "DG"])
    if not cibles:
        raise ErreurWhatsApp(f"Aucun destinataire DG dans {FICHIER_DESTINATAIRES}")
    media_id = televerser(fichier)
    # Autant de valeurs que de variables dans le texte du modèle (1 : la date seule).
    fmt = s.whatsapp_format_dg.strip().lower()
    salut = "Bonjour" if datetime.now().hour < 18 else "Bonsoir"
    if fmt == "salut_date":
        # rapport_chute_encaissement_dg (01/12/2026) : {{1}} Bonjour/Bonsoir, {{2}} date d'arrêté
        variables = [salut, jour.strftime("%d/%m/%Y")]
    elif fmt == "salut":
        # rapport_baisse_dg validé chez Meta (01/12/2026) : 1 variable, {{1}} = salutation
        variables = [salut]
    elif fmt in ("salut_mois_date", "salut_mois"):
        mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
                "septembre", "octobre", "novembre", "décembre"][jour.month - 1]
        variables = ["Bonjour" if datetime.now().hour < 12 else "Bonsoir", f"{mois} {jour.year}"]
        if fmt == "salut_mois_date":
            variables.append(jour.strftime("%d/%m/%Y"))
        # salut_mois : modèle à 2 variables (rapport_baisse_dg modifié le 30/11/2026)
    else:
        variables = [jour.strftime("%d/%m/%Y"), str(nb_chutes), _montant(perte)][:max(1, s.whatsapp_variables_dg)]
    resultats = []
    for d in cibles:
        try:
            ident = envoyer_modele(d["telephone"], s.whatsapp_modele_dg, media_id, fichier.name, variables)
            resultat = f"envoyé ({ident})"
        except ErreurWhatsApp as exc:
            resultat = f"échec : {exc}"
        _journaliser(jour, d, fichier.name, resultat)
        log.info("WhatsApp %s %s : %s", d["nom"], d["telephone"], resultat)
        resultats.append({**d, "resultat": resultat})
    return resultats


def envoyer_realisation(fichier: Path, jour: date, variables: list[str],
                        numero_test: str | None = None) -> list[dict]:
    """Envoie la réalisation des objectifs aux destinataires DG (ou au seul `numero_test`)."""
    s = get_settings()
    if not s.whatsapp_configure:
        raise ErreurWhatsApp("WHATSAPP_TOKEN et WHATSAPP_PHONE_NUMBER_ID manquent dans backend/.env")
    if not s.whatsapp_modele_realisation:
        raise ErreurWhatsApp("WHATSAPP_MODELE_REALISATION vide dans backend/.env")
    cibles = ([{"type": "TEST", "centre": "", "nom": "Test", "telephone": numero_test}] if numero_test
              else [d for d in destinataires() if d["type"] == "DG"])
    if not cibles:
        raise ErreurWhatsApp(f"Aucun destinataire DG dans {FICHIER_DESTINATAIRES}")
    media_id = televerser(fichier)
    resultats = []
    for d in cibles:
        try:
            ident = envoyer_modele(d["telephone"], s.whatsapp_modele_realisation, media_id, fichier.name,
                                   variables, s.whatsapp_langue_realisation or None)
            resultat = f"envoyé ({ident})"
        except ErreurWhatsApp as exc:
            resultat = f"échec : {exc}"
        _journaliser(jour, d, fichier.name, resultat)
        log.info("WhatsApp réalisation %s %s : %s", d["nom"], d["telephone"], resultat)
        resultats.append({**d, "resultat": resultat})
    return resultats


def envoyer_document(fichier: Path, concerne: str, numero_test: str | None = None) -> list[dict]:
    """Envoie un document scanné (demande d'explication…) aux destinataires DG
    (ou au seul `numero_test`) avec le modèle WHATSAPP_MODELE_DEMANDE :
    {{1}} = personne concernée."""
    s = get_settings()
    if not s.whatsapp_configure:
        raise ErreurWhatsApp("WHATSAPP_TOKEN et WHATSAPP_PHONE_NUMBER_ID manquent dans backend/.env")
    cibles = ([{"type": "TEST", "centre": "", "nom": "Test", "telephone": numero_test}] if numero_test
              else [d for d in destinataires() if d["type"] == "DG"])
    if not cibles:
        raise ErreurWhatsApp(f"Aucun destinataire DG dans {FICHIER_DESTINATAIRES}")
    media_id = televerser(fichier)
    resultats = []
    for d in cibles:
        try:
            ident = envoyer_modele(d["telephone"], s.whatsapp_modele_demande, media_id, fichier.name,
                                   [concerne])
            resultat = f"envoyé ({ident})"
        except ErreurWhatsApp as exc:
            resultat = f"échec : {exc}"
        _journaliser(date.today(), d, fichier.name, resultat)
        log.info("WhatsApp document %s %s %s : %s", fichier.name, d["nom"], d["telephone"], resultat)
        resultats.append({**d, "resultat": resultat})
    return resultats


def envoyer_rapports_centres(dossier: Path, jour: date) -> list[dict]:
    """Envoie à chaque centre son fichier (centre_<code>_…xlsx) avec le modèle des centres."""
    s = get_settings()
    if not s.whatsapp_modele_centre:
        log.info("WhatsApp : pas de modèle centre (WHATSAPP_MODELE_CENTRE vide), envoi aux centres ignoré")
        return []
    fichiers = {p.name.split("_")[1]: p for p in dossier.glob("centre_*.xlsx")}
    resultats = []
    for d in destinataires():
        if d["type"] != "CENTRE" or d["centre"] not in fichiers:
            continue
        fichier = fichiers[d["centre"]]
        try:
            from openpyxl import load_workbook
            ws = load_workbook(fichier, read_only=True).worksheets[0]
            nb = max(0, ws.max_row - 6)  # titre, sous-titre, critère, vide, en-tête, TOTAL
            media_id = televerser(fichier)
            ident = envoyer_modele(d["telephone"], s.whatsapp_modele_centre, media_id, fichier.name,
                                   [jour.strftime("%d/%m/%Y"), str(nb)])
            resultat = f"envoyé ({ident})"
        except ErreurWhatsApp as exc:
            resultat = f"échec : {exc}"
        _journaliser(jour, d, fichier.name, resultat)
        resultats.append({**d, "resultat": resultat})
    return resultats
