# Vigie Ensuès

Petit script Python qui surveille la météo d'Ensuès-la-Redonne (13820) plusieurs fois par jour
et te prévient en cas de danger :

| Danger | Telegram (modéré) | SMS Free + Telegram (sérieux) |
|---|---|---|
| Pluie (averse) | — | ≥ 3 mm en une heure |
| Rafales de vent | ≥ 60 km/h | plus de 75 km/h |
| Grêle | | dès qu'un orage de grêle est prévu |
| Neige | | dès que de la neige est prévue |
| Vigilance Météo-France (13) | — | rouge uniquement |

Le script regarde les **3 prochaines heures**. Tous les seuils se règlent en haut de `vigie.py`.

**Pas de doublons** : une même alerte n'est pas renvoyée avant **24 heures**, même si le danger
disparaît puis revient, sauf dégradation nette par rapport au dernier message :

- passage au palier supérieur : rafales au-delà de 75 km/h, pluie à partir de 50 mm en une heure ;
- ou hausse d'au moins 20 km/h de rafales, 10 mm de pluie en une heure ou 2 cm de neige.

Un danger d'un autre type (pluie après du vent, par exemple) est signalé tout de suite.
Il n'y a pas de message de fin d'alerte.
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
4. Programme le passage horaire, voir ci-dessous.

## Déclenchement toutes les heures (cron-job.org)

Le workflow n'a pas de cron GitHub (trop irrégulier) : c'est <https://cron-job.org> qui le lance.

1. Sur GitHub, crée un token *fine-grained* limité à ce dépôt, avec la seule permission
   **Actions : Read and write**.
2. Sur cron-job.org, crée une tâche `7 * * * *`, fuseau Europe/Paris, méthode **POST** :
   - URL : `https://api.github.com/repos/jonathanlaure/vigilance-ensues/actions/workflows/vigie.yml/dispatches`
   - En-têtes : `Authorization: Bearer <TOKEN>`, `Accept: application/vnd.github+json`,
     `Content-Type: application/json`
   - Corps : `{"ref":"main"}`
3. Active la notification d'échec de la tâche.

Ne mets jamais le token dans ce dépôt : il est public.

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

- **Quand le token expire, la surveillance s'arrête** : renouvelle-le et mets à jour la tâche cron-job.org.
- Si un passage manque, regarde d'abord l'historique de la tâche sur cron-job.org.
