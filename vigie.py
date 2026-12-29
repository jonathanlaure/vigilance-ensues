"""
Vigie Ensuès : surveille la météo d'Ensuès-la-Redonne (13820) plusieurs fois par jour
et prévient par Telegram (alertes modérées) et par SMS Free (alertes sérieuses).

Sources :
  - Open-Meteo (gratuit, sans clé) : prévisions heure par heure.
  - Météo-France, vigilance du département 13 (optionnel, clé API gratuite).

Utilisation :
  python vigie.py             -> vérifie la météo et envoie les alertes
  python vigie.py --dry-run   -> vérifie et affiche, sans rien envoyer ni enregistrer
  python vigie.py --test      -> envoie un message de test sur Telegram et par SMS
  python vigie.py --bulletin  -> envoie tout de suite le bulletin de demain sur Telegram

Chaque soir, au premier passage après 20 h (heure de Paris), le script envoie aussi
le bulletin du lendemain sur Telegram, une seule fois par jour.

Aucune bibliothèque à installer : uniquement la bibliothèque standard de Python.
"""

import json
import os
import sys
import time
import urllib.error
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

PLUIE_AVERSE_MM = 3         # mm en une heure : averse -> SMS + Telegram
PLUIE_TRES_FORTE_MM = 50    # mm en une heure : message « risque d'inondation »
RAFALES_MODEREES_KMH = 60   # km/h -> Telegram
RAFALES_SERIEUSES_KMH = 75  # plus de 75 km/h -> SMS + Telegram
NEIGE_MIN_CM = 0.1          # toute neige prévue -> SMS

DELAI_SILENCE = timedelta(hours=24)  # pas deux fois la même alerte avant 24 h...

# ... sauf dégradation nette par rapport à ce qui a été annoncé : passage au palier
# supérieur (rafales > 75 km/h, pluie >= 50 mm) ou hausse d'au moins :
HAUSSE_NETTE = {"vent": 20, "pluie": 10, "neige": 2}   # km/h, mm en une heure, cm

VIGILANCE_MIN = 4           # couleur Météo-France à partir de laquelle prévenir (4 = rouge)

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

ATTENTES_RETRY = (5, 15, 40)   # secondes entre deux essais (donc 4 essais au total)


def lire_json(url, entetes=None):
    """GET JSON, avec de nouveaux essais sur les erreurs passagères (429, 5xx, réseau)."""
    requete = urllib.request.Request(url, headers=entetes or {})
    hote = urllib.parse.urlsplit(url).netloc
    for attente in (*ATTENTES_RETRY, None):   # None = dernier essai
        try:
            with urllib.request.urlopen(requete, timeout=20) as reponse:
                return json.loads(reponse.read().decode("utf-8"))
        except urllib.error.HTTPError as erreur:
            corps = erreur.read(300).decode("utf-8", "replace")
            print(f"{hote} : HTTP {erreur.code} {corps}")
            if attente is None or (erreur.code != 429 and erreur.code < 500):
                raise
            delai = erreur.headers.get("Retry-After") or ""
            if delai.isdigit():
                attente = min(max(attente, int(delai)), 60)
        except OSError as erreur:             # URLError, timeout, connexion coupée
            print(f"{hote} : {erreur}")
            if attente is None:
                raise
        print(f"Nouvel essai dans {attente} s")
        time.sleep(attente)


def maintenant():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Collecte des dangers
# ---------------------------------------------------------------------------

def dangers_open_meteo():
    """Renvoie un dict {clé: (niveau, message, palier, valeur)} pour les prochaines heures."""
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
    # palier et valeur servent à repérer une dégradation nette (voir HAUSSE_NETTE)
    if pluie >= PLUIE_TRES_FORTE_MM:
        dangers["pluie"] = (SERIEUX, f"🌧️ Pluie TRÈS forte : {pluie:.0f} mm en une heure vers {h}. Risque d'inondation.", 2, pluie)
    elif pluie >= PLUIE_AVERSE_MM:
        dangers["pluie"] = (SERIEUX, f"🌧️ Averse : {pluie:.0f} mm en une heure vers {h}.", 1, pluie)

    rafales, h = maxi("wind_gusts_10m")
    if rafales > RAFALES_SERIEUSES_KMH:
        dangers["vent"] = (SERIEUX, f"💨 Rafales violentes : {rafales:.0f} km/h vers {h}.", 2, rafales)
    elif rafales >= RAFALES_MODEREES_KMH:
        dangers["vent"] = (MODERE, f"💨 Vent fort : rafales à {rafales:.0f} km/h vers {h}.", 1, rafales)

    codes = {donnees["weather_code"][i] for i in indices}
    if codes & CODES_GRELE:
        dangers["grele"] = (SERIEUX, "🧊 Orage avec GRÊLE prévu dans les prochaines heures.", 1, 0)

    neige, h = maxi("snowfall")
    if neige >= NEIGE_MIN_CM or codes & CODES_NEIGE:
        dangers["neige"] = (SERIEUX, f"❄️ Neige prévue ({neige:.1f} cm vers {h}).", 1, neige)

    return dangers


def dangers_vigilance():
    """Vigilance rouge Météo-France du département. Ignorée si aucune clé n'est fournie."""
    cle = os.environ.get("METEOFRANCE_API_KEY")
    if not cle:
        return {}

    url = "https://public-api.meteofrance.fr/public/DPVigilance/v1/cartevigilance/encours"
    donnees = lire_json(url, {"apikey": cle, "accept": "application/json"})

    couleurs = {}                                # {phénomène: pire couleur}
    for periode in donnees["product"]["periods"]:
        if periode.get("echeance") != "J":       # J = aujourd'hui, J1 = demain
            continue
        for domaine in periode["timelaps"]["domain_ids"]:
            if domaine["domain_id"] != DEPARTEMENT:
                continue
            for item in domaine.get("phenomenon_items", []):
                couleur = int(item["phenomenon_max_color_id"])
                nom = PHENOMENES.get(str(item["phenomenon_id"]), "phénomène inconnu")
                couleurs[nom] = max(couleurs.get(nom, 1), couleur)

    # Le journal garde toutes les couleurs, même celles qui ne déclenchent pas de message
    en_cours = [f"{nom} ({COULEURS[c]})" for nom, c in couleurs.items() if c >= 2]
    print(f"Vigilance Météo-France ({DEPARTEMENT}) : {COULEURS[max(couleurs.values(), default=1)]}"
          + (f" — {', '.join(en_cours)}" if en_cours else ""))

    # Une clé par phénomène : un deuxième phénomène rouge est un nouvel événement
    return {
        f"vigilance {nom}": (SERIEUX, f"⚠️ Vigilance {COULEURS[c].upper()} Météo-France "
                                      f"dans les Bouches-du-Rhône : {nom}.", c, 0)
        for nom, c in couleurs.items() if c >= VIGILANCE_MIN
    }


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


def degradation_nette(cle, palier, valeur, ancien):
    """Compare le danger à ce qui a été annoncé dans le dernier message envoyé."""
    if palier > ancien["palier"]:
        return True
    return cle in HAUSSE_NETTE and valeur - ancien["valeur"] >= HAUSSE_NETTE[cle]


def traiter(dangers, etat, a_blanc):
    """Une alerte par danger et par 24 h, sauf dégradation nette.

    La mémoire d'une alerte est gardée 24 h même si le danger disparaît entre-temps :
    un vent qui passe et repasse le seuil ne redéclenche donc pas de message.
    """
    heure = maintenant()
    recentes = {
        cle: ancien for cle, ancien in etat.items()
        if "palier" in ancien             # ignore les entrées de l'ancien format
        and heure - datetime.fromisoformat(ancien["envoye_le"]) < DELAI_SILENCE
    }
    nouvel_etat = dict(recentes)

    for cle, (niveau, message, palier, valeur) in dangers.items():
        ancien = recentes.get(cle)
        if ancien and not degradation_nette(cle, palier, valeur, ancien):
            continue
        prevenir(niveau, ("AGGRAVATION — " if ancien else "") + message, a_blanc)
        nouvel_etat[cle] = {"palier": palier, "valeur": valeur, "envoye_le": heure.isoformat()}

    return nouvel_etat


# ---------------------------------------------------------------------------
# 4. Bulletin du soir : la météo du lendemain, une fois par jour
# ---------------------------------------------------------------------------

HEURE_BULLETIN = 20       # la veille, au premier passage à partir de 20 h (heure de Paris)
HEURE_MAX_RATTRAPAGE = 10  # si aucun passage le soir : envoyé le matin même, avant 10 h

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]

CIEL = {
    0: "☀️ Grand soleil", 1: "🌤️ Plutôt ensoleillé", 2: "⛅ Soleil et nuages",
    3: "☁️ Ciel couvert", 45: "🌫️ Brouillard", 48: "🌫️ Brouillard givrant",
    51: "🌦️ Bruine", 53: "🌦️ Bruine", 55: "🌦️ Bruine soutenue",
    56: "🧊 Bruine verglaçante", 57: "🧊 Bruine verglaçante",
    61: "🌧️ Pluie faible", 63: "🌧️ Pluie", 65: "🌧️ Forte pluie",
    66: "🧊 Pluie verglaçante", 67: "🧊 Pluie verglaçante",
    71: "❄️ Neige faible", 73: "❄️ Neige", 75: "❄️ Forte neige", 77: "❄️ Grains de neige",
    80: "🌦️ Averses", 81: "🌦️ Averses", 82: "⛈️ Fortes averses",
    85: "❄️ Averses de neige", 86: "❄️ Fortes averses de neige",
    95: "⛈️ Orages", 96: "⛈️ Orages avec grêle", 99: "⛈️ Orages avec grêle",
}

DIRECTIONS = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"]


def heure_de_paris():
    """Heure actuelle à Paris, en tenant compte de l'heure d'été (règle européenne)."""
    utc = maintenant()
    def dernier_dimanche(mois):
        jour = datetime(utc.year, mois, 31, 1, tzinfo=timezone.utc)
        return jour - timedelta(days=(jour.weekday() + 1) % 7)
    ete = dernier_dimanche(3) <= utc < dernier_dimanche(10)
    return utc + timedelta(hours=2 if ete else 1)


def date_du_bulletin(paris):
    """Date du bulletin à envoyer à cette heure-ci, ou None si ce n'est pas le moment."""
    if paris.hour >= HEURE_BULLETIN:
        return (paris + timedelta(days=1)).strftime("%Y-%m-%d")
    if paris.hour < HEURE_MAX_RATTRAPAGE:
        return paris.strftime("%Y-%m-%d")
    return None


def texte_bulletin(cible):
    """Construit le texte du bulletin pour la date cible (AAAA-MM-JJ)."""
    parametres = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "daily": "weather_code,temperature_2m_min,temperature_2m_max,precipitation_sum,"
                 "precipitation_probability_max,wind_gusts_10m_max,wind_direction_10m_dominant",
        "hourly": "precipitation",
        "wind_speed_unit": "kmh",
        "timezone": "Europe/Paris",
        "start_date": cible,
        "end_date": cible,
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(parametres)
    reponse = lire_json(url)
    jour = {nom: valeurs[0] for nom, valeurs in reponse["daily"].items()}
    date = datetime.fromisoformat(jour["time"])

    quand = "d'aujourd'hui" if cible == heure_de_paris().strftime("%Y-%m-%d") else "de demain"
    lignes = [f"La météo {quand}, {JOURS[date.weekday()]} {date.day} {MOIS[date.month - 1]} :", ""]

    ciel = CIEL.get(jour["weather_code"], "Temps variable")
    lignes.append(f"{ciel}, de {jour['temperature_2m_min']:.0f} à {jour['temperature_2m_max']:.0f} °C.")

    # Pluie : quantité, probabilité et créneau horaire
    pluie = jour["precipitation_sum"] or 0
    if pluie >= 0.5:
        heures = reponse["hourly"]["time"]
        mouillees = [int(t[11:13]) for t, mm in zip(heures, reponse["hourly"]["precipitation"]) if (mm or 0) >= 0.3]
        creneau = f", surtout entre {mouillees[0]} h et {mouillees[-1] + 1} h" if mouillees else ""
        proba = jour["precipitation_probability_max"]
        proba = f" (risque {proba} %)" if proba is not None else ""
        lignes.append(f"🌧️ Pluie : {pluie:.0f} mm prévus{proba}{creneau}.")

    # Vent : on ne parle que des rafales notables
    rafales = jour["wind_gusts_10m_max"] or 0
    if rafales >= 40:
        angle = jour["wind_direction_10m_dominant"] or 0
        direction = DIRECTIONS[round(angle / 45) % 8]
        mistral = " (mistral)" if direction in ("nord", "nord-ouest") else ""
        lignes.append(f"💨 Vent de {direction}{mistral} : rafales jusqu'à {rafales:.0f} km/h.")

    if pluie < 0.5 and rafales < 40 and jour["weather_code"] <= 3:
        lignes.append("👍 Rien de particulier à signaler, bonne journée !")

    return "\n".join(lignes)


def envoyer_bulletin(cible, a_blanc):
    texte = f"[Vigie {LIEU}]\n{texte_bulletin(cible)}"
    print("BULLETIN".ljust(15), "|", texte.replace("\n", " "))
    if not a_blanc:
        envoyer_telegram(texte)


# ---------------------------------------------------------------------------
# Programme principal
# ---------------------------------------------------------------------------

def main():
    a_blanc = "--dry-run" in sys.argv

    if "--test" in sys.argv:
        prevenir(SERIEUX, "🧪 Message de test : Telegram et SMS fonctionnent !", a_blanc)
        return

    if "--bulletin" in sys.argv:          # forcer l'envoi du bulletin, pour essayer
        demain = (heure_de_paris() + timedelta(days=1)).strftime("%Y-%m-%d")
        envoyer_bulletin(demain, a_blanc)
        return

    etat = charger_etat()
    if "alertes" not in etat:             # ancien format : uniquement les alertes
        etat = {"alertes": etat}
    nouvel_etat = dict(etat)

    # Le bulletin du lendemain, une seule fois ; « bulletin_du » = date du dernier bulletin envoyé
    cible = date_du_bulletin(heure_de_paris())
    if cible and etat.get("bulletin_du") != cible:
        try:
            envoyer_bulletin(cible, a_blanc)
            nouvel_etat["bulletin_du"] = cible
            if not a_blanc:               # tout de suite, au cas où la suite échoue
                sauver_etat(nouvel_etat)
        except Exception as erreur:       # on réessaiera au prochain passage
            print("Bulletin non envoyé :", erreur)

    # Les alertes
    dangers = dangers_open_meteo()
    try:
        dangers.update(dangers_vigilance())
    except Exception as erreur:  # la vigilance est un bonus : on continue sans elle
        print("Vigilance Météo-France indisponible :", erreur)

    print(f"{maintenant():%Y-%m-%d %H:%M} UTC — dangers détectés : {list(dangers) or 'aucun'}")

    nouvel_etat["alertes"] = traiter(dangers, etat["alertes"], a_blanc)
    if not a_blanc and nouvel_etat != etat:
        sauver_etat(nouvel_etat)


if __name__ == "__main__":
    main()
