# Vigie Ensuès

Petit script Python qui surveille la météo d'Ensuès-la-Redonne (13820) plusieurs fois par jour
et te prévient en cas de danger :

| Danger | Telegram (modéré) | SMS Free + Telegram (sérieux) |
|---|---|---|
| Pluie (averse) | — | ≥ 3 mm en une heure |
| Rafales de vent | ≥ 60 km/h | plus de 75 km/h |
| Grêle | | dès qu'un orage de grêle est prévu |
| Neige | | dès que de la neige est prévue |
| Vigilance Météo-France (13) | jaune | orange ou rouge |

Le script regarde les **3 prochaines heures**. Tous les seuils se règlent en haut de `vigie.py`.

**Pas de doublons** : une même alerte n'est pas renvoyée avant 6 heures, sauf si elle
s'aggrave. Quand le danger est passé, tu reçois un message « Fin d'alerte ».
La mémoire est gardée dans `state/state.json`.

## Bulletin du soir

Chaque soir, au premier passage après **20 h** (heure de Paris), tu reçois sur Telegram un
court bulletin du lendemain : temps, températures mini et maxi, pluie prévue (avec le
créneau horaire) et vent notable (rafales de 40 km/h et plus). Il n'est envoyé **qu'une fois par jour**.
S'il n'y a eu aucun passage entre 20 h et minuit, il part le matin même, avant 10 h.
L'heure se règle avec `HEURE_BULLETIN` dans `vigie.py`.

Pour le recevoir tout de suite : **Actions → Vigie météo → Run workflow**, coche
« Envoyer le bulletin de demain ».

## Mise en place sur GitHub

1. Crée un dépôt **public** sur GitHub (minutes GitHub Actions illimitées) et envoie-y ces fichiers.
2. Dans le dépôt : **Settings → Secrets and variables → Actions → New repository secret**,
   et ajoute :

   | Nom du secret | Valeur |
   |---|---|
   | `TELEGRAM_TOKEN` | le token donné par BotFather |
   | `TELEGRAM_CHAT_ID` | ton identifiant donné par userinfobot |
   | `FREE_USER` | ton identifiant Free Mobile (8 chiffres) |
   | `FREE_API_KEY` | la clé de l'option « Notifications par SMS » |
   | `METEOFRANCE_API_KEY` | *(facultatif)* clé de l'API Vigilance, voir plus bas |

   Les secrets sont chiffrés : ils n'apparaissent ni dans le code ni dans les journaux,
   même avec un dépôt public.
3. Onglet **Actions → Vigie météo → Run workflow**, coche « Envoyer un message de test » :
   tu dois recevoir un message Telegram **et** un SMS.
4. C'est tout : le script tourne ensuite tout seul (4 passages demandés par heure).

## Vigilance Météo-France (facultatif)

1. Crée un compte gratuit sur <https://portail-api.meteofrance.fr>.
2. Abonne-toi à l'API **« Données Publiques Vigilance »**.
3. Génère une clé API (choisis « API Key ») et mets-la dans le secret `METEOFRANCE_API_KEY`.

Sans cette clé, le script fonctionne quand même, uniquement avec Open-Meteo.

## Tester sur ton ordinateur

```powershell
python vigie.py --dry-run
```

Affiche ce qui serait envoyé, sans rien envoyer ni enregistrer.

## Bon à savoir

- Les horaires de GitHub Actions sont approximatifs : des passages sont retardés
  ou sautés, parfois pendant plusieurs heures.
- GitHub met en pause les tâches programmées d'un dépôt public sans activité depuis 60 jours.
  Il te préviendra par e-mail ; un clic sur « Enable workflow » dans l'onglet Actions suffit à relancer.
