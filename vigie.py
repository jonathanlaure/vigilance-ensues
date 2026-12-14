"""
Vigie Ensuès : surveille la météo d'Ensuès-la-Redonne (13820) toutes les heures
et prévient par Telegram (alertes modérées) et par SMS Free (alertes sérieuses).

Sources :
  - Open-Meteo (gratuit, sans clé) : prévisions heure par heure.
  - Météo-France, vigilance du département 13 (optionnel, clé API gratuite).

Utilisation :
  python vigie.py             -> vérifie la météo et envoie les alertes
  python vigie.py --dry-run   -> vérifie et affiche, sans rien envoyer ni enregistrer
  python vigie.py --test      -> envoie un message de test sur Telegram et par SMS

Aucune bibliothèque à installer : uniquement la bibliothèque standard de Python.
"""

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Réglages : tout ce que tu peux modifier facilement est ici.
# ---------------------------------------------------------------------------

LIEU = "Ensuès-la-Redonne"
LATITUDE = 43.356
LONGITUDE = 5.203
DEPARTEMENT = "13"          # pour la vigilance Météo-France

HEURES_SURVEILLEES = 3      # on regarde les 3 prochaines heures

PLUIE_MODEREE_MM = 20       # mm en une heure -> Telegram
PLUIE_SERIEUSE_MM = 50      # mm en une heure -> SMS (5 cm)
RAFALES_MODEREES_KMH = 60   # km/h -> Telegram
RAFALES_SERIEUSES_KMH = 80  # km/h -> SMS
NEIGE_MIN_CM = 0.1          # toute neige prévue -> SMS

DELAI_SILENCE = timedelta(hours=6)  # pas deux fois la même alerte avant 6 h

FICHIER_ETAT = Path(__file__).parent / "state" / "state.json"

# Niveaux : 1 = modéré (Telegram), 2 = sérieux (Telegram + SMS)
MODERE, SERIEUX = 1, 2

# Codes météo WMO utilisés par Open-Meteo
CODES_GRELE = {96, 99}                       # orage avec grêle
CODES_NEIGE = {71, 73, 75, 77, 85, 86}       # neige, averses de neige

# Couleurs et phénomènes de la vigilance Météo-France
COULEURS = {1: "verte", 2: "jaune", 3: "orange", 4: "rouge"}
PHENOMENES = {
    "1": "vent violent", "2": "pluie-inondation", "3": "orages", "4": "crues",
    "5": "neige-verglas", "6": "canicule", "7": "grand froid",
    "8": "avalanches", "9": "vagues-submersion",
}


# ---------------------------------------------------------------------------
# Petits outils
# ---------------------------------------------------------------------------

def lire_json(url, entetes=None):
    requete = urllib.request.Request(url, headers=entetes or {})
    with urllib.request.urlopen(requete, timeout=30) as reponse:
        return json.loads(reponse.read().decode("utf-8"))


def maintenant():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Collecte des dangers
# ---------------------------------------------------------------------------

def dangers_open_meteo():
    """Renvoie un dict {clé: (niveau, message)} pour les prochaines heures."""
    parametres = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "hourly": "precipitation,snowfall,wind_gusts_10m,weather_code",
        "wind_speed_unit": "kmh",
        "timezone": "Europe/Paris",
        "forecast_days": 2,
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(parametres)
    reponse = lire_json(url)
    donnees = reponse["hourly"]

    # Les heures sont à l'heure de Paris : on calcule l'heure actuelle là-bas
    heure_paris = maintenant() + timedelta(seconds=reponse["utc_offset_seconds"])
    debut = heure_paris.strftime("%Y-%m-%dT%H:00")
    indices = [i for i, t in enumerate(donnees["time"]) if t >= debut][:HEURES_SURVEILLEES]

    def maxi(nom):
        valeurs = [donnees[nom][i] or 0 for i in indices]
        meilleur = max(range(len(valeurs)), key=lambda k: valeurs[k])
        return valeurs[meilleur], donnees["time"][indices[meilleur]][11:16]

    dangers = {}

    pluie, h = maxi("precipitation")
    if pluie >= PLUIE_SERIEUSE_MM:
        dangers["pluie"] = (SERIEUX, f"🌧️ Pluie TRÈS forte : {pluie:.0f} mm en une heure vers {h}. Risque d'inondation.")
    elif pluie >= PLUIE_MODEREE_MM:
        dangers["pluie"] = (MODERE, f"🌧️ Forte pluie : {pluie:.0f} mm en une heure vers {h}.")

    rafales, h = maxi("wind_gusts_10m")
    if rafales >= RAFALES_SERIEUSES_KMH:
        dangers["vent"] = (SERIEUX, f"💨 Rafales violentes : {rafales:.0f} km/h vers {h}.")
    elif rafales >= RAFALES_MODEREES_KMH:
        dangers["vent"] = (MODERE, f"💨 Vent fort : rafales à {rafales:.0f} km/h vers {h}.")

    codes = {donnees["weather_code"][i] for i in indices}
    if codes & CODES_GRELE:
        dangers["grele"] = (SERIEUX, "🧊 Orage avec GRÊLE prévu dans les prochaines heures.")

    neige, h = maxi("snowfall")
    if neige >= NEIGE_MIN_CM or codes & CODES_NEIGE:
        dangers["neige"] = (SERIEUX, f"❄️ Neige prévue ({neige:.1f} cm vers {h}).")

    return dangers


def dangers_vigilance():
    """Vigilance Météo-France du département. Ignorée si aucune clé n'est fournie."""
    cle = os.environ.get("METEOFRANCE_API_KEY")
    if not cle:
        return {}

    url = "https://public-api.meteofrance.fr/public/DPVigilance/v1/cartevigilance/encours"
    donnees = lire_json(url, {"apikey": cle, "accept": "application/json"})

    pire_couleur, phenomenes = 1, []
    for periode in donnees["product"]["periods"]:
        if periode.get("echeance") != "J":       # J = aujourd'hui, J1 = demain
            continue
        for domaine in periode["timelaps"]["domain_ids"]:
            if domaine["domain_id"] != DEPARTEMENT:
                continue
            for item in domaine.get("phenomenon_items", []):
                couleur = int(item["phenomenon_max_color_id"])
                if couleur >= 2:
                    nom = PHENOMENES.get(str(item["phenomenon_id"]), "phénomène inconnu")
                    phenomenes.append(f"{nom} ({COULEURS[couleur]})")
                pire_couleur = max(pire_couleur, couleur)

    if pire_couleur < 2:
        return {}
    niveau = SERIEUX if pire_couleur >= 3 else MODERE
    message = (f"⚠️ Vigilance {COULEURS[pire_couleur].upper()} Météo-France "
               f"dans les Bouches-du-Rhône : {', '.join(phenomenes)}.")
    # 3e valeur = la gravité : la couleur, pour que jaune -> orange compte comme aggravation
    return {"vigilance": (niveau, message, pire_couleur)}


# ---------------------------------------------------------------------------
# 2. Envoi des messages
# ---------------------------------------------------------------------------

def envoyer_telegram(texte):
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    corps = urllib.parse.urlencode({"chat_id": chat_id, "text": texte}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", corps, timeout=30)


def envoyer_sms(texte):
    parametres = urllib.parse.urlencode({
        "user": os.environ["FREE_USER"],
        "pass": os.environ["FREE_API_KEY"],
        "msg": texte,
    })
    urllib.request.urlopen(f"https://smsapi.free-mobile.fr/sendmsg?{parametres}", timeout=30)


def prevenir(niveau, texte, a_blanc):
    texte = f"[Vigie {LIEU}]\n{texte}"
    print(("SMS + TELEGRAM" if niveau >= SERIEUX else "TELEGRAM").ljust(15), "|", texte.replace("\n", " "))
    if a_blanc:
        return
    envoyer_telegram(texte)
    if niveau >= SERIEUX:
        envoyer_sms(texte)


# ---------------------------------------------------------------------------
# 3. Mémoire : éviter de recevoir dix fois la même alerte
# ---------------------------------------------------------------------------

def charger_etat():
    if FICHIER_ETAT.exists():
        return json.loads(FICHIER_ETAT.read_text(encoding="utf-8"))
    return {}


def sauver_etat(etat):
    FICHIER_ETAT.parent.mkdir(exist_ok=True)
    FICHIER_ETAT.write_text(json.dumps(etat, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def traiter(dangers, etat, a_blanc):
    """Applique les trois règles : silence de 6 h, sauf aggravation, et fin d'alerte."""
    heure = maintenant()
    nouvel_etat = {}

    for cle, (niveau, message, *gravite) in dangers.items():
        gravite = gravite[0] if gravite else niveau   # pour la vigilance : la couleur
        ancien = etat.get(cle)
        if ancien is None:
            raison = "nouvelle"
        elif gravite > ancien["gravite"]:
            raison = "aggravation"
        elif heure - datetime.fromisoformat(ancien["envoye_le"]) >= DELAI_SILENCE:
            raison = "rappel"
        else:
            raison = None

        if raison:
            prefixe = "AGGRAVATION — " if raison == "aggravation" else ("Toujours en cours — " if raison == "rappel" else "")
            prevenir(niveau, prefixe + message, a_blanc)
            nouvel_etat[cle] = {"niveau": niveau, "gravite": gravite, "envoye_le": heure.isoformat()}
        else:
            # Même alerte, envoyée il y a moins de 6 h : on garde la date d'origine,
            # mais on retient une éventuelle baisse de gravité.
            nouvel_etat[cle] = {**ancien, "gravite": min(ancien["gravite"], gravite)}

    for cle, ancien in etat.items():
        if cle not in dangers:
            prevenir(MODERE, f"✅ Fin d'alerte « {cle} » : le danger est passé.", a_blanc)

    return nouvel_etat


# ---------------------------------------------------------------------------
# Programme principal
# ---------------------------------------------------------------------------

def main():
    a_blanc = "--dry-run" in sys.argv

    if "--test" in sys.argv:
        prevenir(SERIEUX, "🧪 Message de test : Telegram et SMS fonctionnent !", a_blanc)
        return

    dangers = dangers_open_meteo()
    try:
        dangers.update(dangers_vigilance())
    except Exception as erreur:  # la vigilance est un bonus : on continue sans elle
        print("Vigilance Météo-France indisponible :", erreur)

    print(f"{maintenant():%Y-%m-%d %H:%M} UTC — dangers détectés : {list(dangers) or 'aucun'}")

    etat = charger_etat()
    nouvel_etat = traiter(dangers, etat, a_blanc)
    if not a_blanc and nouvel_etat != etat:
        sauver_etat(nouvel_etat)


if __name__ == "__main__":
    main()
