# Sécurité : fork RoomMind

Grille de sécurité du fork. Chaque règle a un numéro stable (`S1`, `S2`…), cité dans les briefs et les revues. Ne renumérote pas. La politique de sécurité amont suit, inchangée, à la fin du fichier.

Le dépôt est **public**.

## Secrets

- **S1** : aucun secret (clé, token, mot de passe, URL de webhook, certificat privé) dans le code, les tests, les fixtures, la config ou l'historique. Les workflows lisent les secrets depuis GitHub Actions.

## Entrées

- **S2** : toute entrée externe est validée au point d'entrée. Commandes WebSocket : schéma `voluptuous` avec types, listes bornées, domaine d'entité imposé (`person.`, `sensor.`, `schedule.`, `binary_sensor.`). Horodatages de réveil : avec fuseau, analysables, dans la fenêtre acceptée ; liste `next_alarms` tronquée à une taille fixe. Priorités bornées à 1–100, durées à des bornes explicites. Une valeur invalide est ignorée sans faire échouer le cycle de la pièce.

## Injections

- **S3** : SQL : sans objet. Tout ajout de base exige un ADR et des requêtes paramétrées.
- **S4** : shell : aucune donnée externe interprétée par un shell. Dans les workflows, aucune expression `${{ … }}` venant d'une PR, d'une branche, d'un tag ou de l'amont dans un bloc `run:` ; passage par `env:` et variables entre guillemets.
- **S5** : XSS : le code du fork n'utilise ni `unsafeHTML` ni `innerHTML`.

## Authentification et autorisations

- **S6** : toutes les commandes `roommind/fork/*` sont `@websocket_api.require_admin`, lecture comprise (la config contient des personnes). Les réglages du fork passent uniquement par ces commandes (voir aussi S21).
- **S7** : le fork ne crée aucune vue HTTP, aucun webhook, et n'appelle aucun service sur une entité qui n'est pas configurée pour la pièce. Refus par défaut.

## Dépendances

- **S8** : `manifest.json` garde `"requirements": []`. Toute dépendance ajoutée est justifiée dans un ADR, avec version fixée. Les actions GitHub des workflows `fork-*` sont fixées par SHA.

## Logs et erreurs

- **S9** : aucune heure de réveil, personne, présence ou entity_id de personne dans les logs au niveau `info` ou plus, ni dans les erreurs WebSocket.

## Données personnelles

- **S10** : heures de réveil et présence restent dans Home Assistant : aucun envoi externe. Seule la valeur retenue est stockée, sans historique propre au fork.
- **S11** : aucune donnée réelle du foyer dans le dépôt, les commits, les PR ou les issues : noms, `entity_id`, noms de pièces propres au foyer, horaires, adresses, captures. Tests et exemples utilisent des valeurs factices (`person.alice`, `person.bob`, `climate.piece_exemple`).
- **S12** : `dev/sim/bin/check-private` passe sur le diff indexé avant chaque commit ; les motifs propres au foyer restent hors du dépôt.
- **S13** : l'export de diagnostic ne contient aucune personne, présence, information de vacances, heure de réveil ni liste de sources de réveil. Un test le vérifie.

## Règles propres au projet

- **S14** : chauffage sûr : une panne du fork (exception, source absente) retombe sur le comportement amont. Les accroches H2–H4 attrapent les erreurs du fork et renvoient l'entrée inchangée. Le fork n'élargit jamais les bornes de température et ne contourne ni fenêtre ouverte ni protections appareil.
- **S15** : la synchronisation amont n'exécute aucun code amont dans un job qui a un droit d'écriture ou un secret ; le job qui crée la branche et la PR n'exécute aucun code du dépôt. Le token est limité à ce dépôt.
- **S16** : aucune release automatique. La PR de synchronisation est relue avant fusion (workflows nouveaux ou modifiés, `manifest.json`, appels réseau, nouveaux services). Un nouveau workflow amont est désactivé avant la fusion ou aussitôt après.

## Constats de la revue de sécurité amont

Exigences de durcissement issues de la revue du code amont. Elles s'appliquent à tout le code du fork, amont compris.

- **S17** : toute donnée issue d'un état, d'un attribut ou de la configuration HA (noms, unités, valeurs) est affichée par une API qui échappe (`textContent`, gabarits `lit`). Pas d'`innerHTML` ni d'`unsafeHTML` avec une telle donnée. Un test injecte du balisage dans ces champs et vérifie qu'il reste du texte.
- **S18** : toute valeur de capteur est validée avant usage : nombre fini (rejet `NaN` et infini), bornes physiques plausibles, âge maximal. Sinon la pièce passe en repli sûr. Le modèle appris ne reçoit et ne stocke jamais de valeur non finie, y compris au rechargement.
- **S19** : toute durée de chauffe ou de refroidissement forcée et toute durée d'override ont une borne maximale, vérifiée côté serveur sur tous les chemins d'entrée.
- **S20** : l'exigence de diagnostic S13 vaut pour tous les exports du dépôt (diagnostics HA, commandes, fichiers téléchargés).
- **S21** : deux niveaux d'accès, appliqués côté serveur (accroche H10) :
  - **Admin** (`require_admin`) : lecture des présences, des réglages, de l'historique et des analytics, et de la config des pièces ; toute écriture de configuration ; création ou suppression de pièce ; ajout ou modification d'appareil.
  - **Tout utilisateur HA**, sur les pièces déjà configurées seulement : poser ou annuler un override (durée bornée, S19), changer le mode, activer ou désactiver, annuler l'override des volets.

  La commande ouverte à un non-admin a une liste blanche de champs : tout autre champ, ou une pièce inconnue, fait refuser la requête entière. La vue des pièces servie à un non-admin ne contient que l'état nécessaire à l'affichage et au pilotage. Des tests vérifient pour un non-admin chaque refus et chaque action permise.
- **S22** : CI du fork : actions épinglées par SHA, `permissions` minimales déclarées par job, aucun auto-merge Dependabot, releases non modifiables.
- **S23** : S17 à S22 forment le **premier lot de code** du fork. Aucune fonction nouvelle n'est fusionnée et aucune release n'est publiée tant que ce lot n'est pas fusionné avec ses tests.
- **S24** : dépôt public : aucun détail d'une faiblesse non corrigée en amont (emplacement, scénario, nature précise) dans le code, les commentaires, les tests nommés, les commits, les PR ou les issues. Les libellés restent neutres (« durcissement des entrées »).

---

<!-- fork-hook: H9. Ci-dessous : politique amont, ne pas modifier. -->

# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in RoomMind, please report it responsibly:

1. **Do not** open a public GitHub issue
2. Report it through [GitHub's private vulnerability reporting](https://github.com/snazzybean/roommind/security/advisories/new)
3. Include a description of the vulnerability and steps to reproduce it

We will acknowledge your report within 48 hours and work on a fix as soon as possible.

## Scope

RoomMind runs entirely locally within your Home Assistant instance. It does not connect to any external servers or cloud services. The main security considerations are:

- **WebSocket API** — All endpoints are authenticated through Home Assistant's built-in auth system
- **Store data** — Room configurations and thermal data are stored in HA's `.storage` directory with standard HA file permissions
- **No external dependencies** — The integration has zero Python dependencies beyond Home Assistant itself

## Supported Versions

| Version | Supported |
|---------|-----------|
| 2.x     | Yes       |
| < 2.0   | No        |
