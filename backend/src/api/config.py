"""Lecture de la configuration depuis backend/.env."""
import re
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/.env (ce fichier est dans backend/src/api)
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

_CHAMPS_ENTIERS = (
    "oracle_port",
    "oracle_pool_min",
    "oracle_pool_max",
    "oracle_pool_increment",
    "app_port",
    "refresh_interval_minutes",
    "whatsapp_variables_dg",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Connexion Oracle ---
    oracle_user: str = ""
    oracle_password: str = ""
    oracle_host: str = ""
    oracle_port: int = 1521
    oracle_service_name: str = ""

    # --- Pool ---
    oracle_pool_min: int = 1
    oracle_pool_max: int = 4
    oracle_pool_increment: int = 1

    # --- App ---
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: str = "http://localhost:5174"
    log_level: str = "INFO"

    # --- Schéma Oracle source ---
    oracle_schema: str = "CRM_SNDE"

    refresh_interval_minutes: int = 5

    # --- Base locale DuckDB (chemin relatif au dossier backend) ---
    duckdb_path: str = "data/controle_versements.duckdb"

    # --- WhatsApp (API Cloud de Meta) : envoi des rapports des chutes ---
    # Les noms WA_… (fichier .env du bot existant) sont aussi lus : voir get_settings.
    whatsapp_token: str = ""              # jeton d'accès (utilisateur système, permanent)
    whatsapp_phone_number_id: str = ""    # identifiant du numéro d'envoi (pas le numéro lui-même)
    whatsapp_api_version: str = "v21.0"
    whatsapp_modele_dg: str = "rapport_quotidien_encaissements_dg"
    whatsapp_modele_centre: str = ""      # modèle des centres, quand il sera approuvé
    # Réalisation des objectifs (onglet Objectifs) : {{1}} Bonjour/Bonsoir, {{2}} mois,
    # {{3}} date d'arrêté, {{4}} taux SNDE, {{5}} encaissé, {{6}} objectif.
    whatsapp_modele_realisation: str = "realisation_objectifs"
    whatsapp_langue_realisation: str = ""  # vide : même langue que WHATSAPP_LANGUE
    # Journal du webhook partagé (snde-bot) : chaque message envoyé y est noté
    # pour apparaître dans « Conversations ». Vide : rien n'est noté.
    whatsapp_journal_url: str = ""
    whatsapp_journal_cle: str = ""
    whatsapp_journal_auteur: str = "mamiye"
    whatsapp_langue: str = "en"           # code langue du modèle dans le Gestionnaire WhatsApp
    whatsapp_envoi_auto: bool = False     # true : envoi automatique après le rapport de 23 h
    # Nombre de variables du texte du modèle DG : 1 = {{1}} date ; 3 = date, secteurs en chute, perte.
    whatsapp_variables_dg: int = 1
    # Forme des variables du modèle DG : « date » (ci-dessus) ou « salut_mois_date »
    # = {{1}} Bonjour/Bonsoir, {{2}} mois (novembre 2026), {{3}} date (22/11/2026).
    whatsapp_format_dg: str = "date"
    # Demande d'explication scannée (PDF) envoyée au DG : {{1}} = personne concernée
    whatsapp_modele_demande: str = "demande_explication_dg"

    @property
    def whatsapp_configure(self) -> bool:
        return bool(self.whatsapp_token and self.whatsapp_phone_number_id)

    @field_validator(*_CHAMPS_ENTIERS, mode="before")
    @classmethod
    def _vide_vers_defaut(cls, valeur, info):
        """Une ligne laissée vide dans le .env reprend la valeur par défaut."""
        if valeur is None or str(valeur).strip() == "":
            return cls.model_fields[info.field_name].default
        return valeur

    @field_validator("oracle_schema")
    @classmethod
    def _schema_valide(cls, valeur):
        valeur = (valeur or "CRM_SNDE").strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$#]*", valeur):
            raise ValueError("ORACLE_SCHEMA doit être un nom de schéma Oracle simple")
        return valeur

    @property
    def dsn(self) -> str:
        return f"{self.oracle_host}:{self.oracle_port}/{self.oracle_service_name}"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def refresh_seconds(self) -> int:
        return max(1, self.refresh_interval_minutes) * 60

    @property
    def oracle_configure(self) -> bool:
        return bool(self.oracle_user and self.oracle_host and self.oracle_service_name)


# Noms du .env du bot WhatsApp existant -> champs de l'application.
_NOMS_WA = {
    "WA_TOKEN": "whatsapp_token",
    "WA_PHONE_NUMBER_ID": "whatsapp_phone_number_id",
    "WA_API_VERSION": "whatsapp_api_version",
    "WA_TEMPLATE_LANGUE": "whatsapp_langue",
    "WA_JOURNAL_URL": "whatsapp_journal_url",
    "WA_JOURNAL_CLE": "whatsapp_journal_cle",
    "WA_JOURNAL_AUTEUR": "whatsapp_journal_auteur",
}


def _valeurs_wa() -> dict:
    """Lit les lignes WA_…=valeur du .env (sans guillemets ni commentaire)."""
    valeurs = {}
    if not ENV_FILE.exists():
        return valeurs
    for ligne in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        cle = cle.strip().upper()
        if cle in _NOMS_WA:
            valeurs[_NOMS_WA[cle]] = valeur.strip().strip('"').strip("'")
    return valeurs


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    # Un champ WHATSAPP_… vide reprend la valeur WA_… correspondante.
    for champ, valeur in _valeurs_wa().items():
        if valeur and (not getattr(s, champ) or getattr(s, champ) == Settings.model_fields[champ].default):
            object.__setattr__(s, champ, valeur)
    return s
