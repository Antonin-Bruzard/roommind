# Architecture : fork RoomMind

Grille d'architecture du fork `Antonin-Bruzard/roommind` de [`snazzybean/roommind`](https://github.com/snazzybean/roommind). Chaque règle a un numéro stable (`A1`, `A2`…), cité dans les briefs et les revues. Ne renumérote pas.

Le code amont garde ses propres conventions (`CONTRIBUTING.md`). Cette grille ne contraint que les ajouts du fork.

## Couches

| Couche | Dossier | Responsabilité |
|---|---|---|
| Logique pure | `custom_components/roommind/fork/logic/` | Calculs : réveil retenu, plages ajustées, priorité horaire, demande. Aucun import `homeassistant`. |
| Adaptateurs HA | `custom_components/roommind/fork/{wake,guest,ep_bridge}/` | Lire les états HA, appeler la logique, fournir les entités. |
| Façade | `custom_components/roommind/fork/__init__.py` | Seul module du fork importé par le code amont. |
| Config et persistance | `custom_components/roommind/fork/{store,websocket}.py` | Store HA `roommind_fork`, commandes `roommind/fork/*`. |
| Interface | `frontend/src/fork/` | Écrans de configuration des ajouts et leurs traductions (`en`, `fr`). |
| Tests | `tests/fork/` | Tests des ajouts. |

- **A1** : tout code ajouté par le fork vit dans les dossiers ci-dessus. Les seuls autres fichiers ajoutés sont `ARCHITECTURE.md` et `.github/workflows/fork-*.yml`.

## Sens des dépendances

`code amont → fork/__init__.py → adaptateurs → fork/logic`

- **A2** : le code amont n'importe que `fork` (la façade). `fork/logic` n'importe ni `homeassistant` ni un adaptateur. `wake`, `guest` et `ep_bridge` ne s'importent pas entre eux.
- **A3** : aucun import Python d'`energy_priority`, aucun appel à ses services, aucune lecture de son stockage. Le couplage passe uniquement par des entités HA (A11). RoomMind reste installable et fonctionnel sans Energy Priority.

## Points d'accroche dans le code amont

- **A4** : seules les modifications ci-dessous sont permises dans les fichiers amont. Chacune tient en 10 lignes au plus, porte le commentaire `# fork-hook: Hn` (`//` en TypeScript) et n'a aucun effet quand la fonction est désactivée. Une nouvelle accroche exige un ADR.

| Id | Fichier | Rôle |
|---|---|---|
| H1 | `__init__.py` (`async_setup_entry`) | Démarrer la façade avant le premier rafraîchissement ; arrêt via `entry.async_on_unload`. |
| H2 | `coordinator.py` (début de `_async_process_room`) | Ajuster la copie en mémoire de la pièce (mode invité). Jamais persistée. |
| H3 | `coordinator.py` (après `read_schedule_blocks`) | Ajuster les blocs de planning (réveil, anticipation solaire). |
| H4 | `coordinator.py` (`_resolve_schedule_targets`) | Déduire on/off des blocs ajustés, et non de l'état de l'entité `schedule`. |
| H5 | `switch.py`, `sensor.py`, `binary_sensor.py` (`async_setup_entry`) | Ajouter les entités du fork. |
| H6 | `const.py` (`PLATFORMS`) | Seulement si une nouvelle plateforme devient nécessaire. |
| H7 | `services/analytics_service.py` (après `read_schedule_blocks`) | Afficher les blocs ajustés dans les graphiques. |
| H8 | `frontend/src/roommind-panel.ts` | Importer et afficher la section du fork. |
| H9 | `SECURITY.md` | Grille du fork placée **avant** le texte amont, conservé intact. |

- **A5** : aucun fichier amont n'est reformaté, renommé ou déplacé. `manifest.json` et `const.VERSION` gardent la version amont dans git (voir A19).

## Conventions de nommage

- **A6** : Python en `snake_case`, classes en `PascalCase`, préfixe `async_` pour les coroutines, types sur toutes les signatures. `mypy` et `ruff` du projet passent.
- **A7** : le `unique_id` de toute entité du fork commence par `roommindfork_`. Jamais par `roommind_` : `cleanup_orphaned_entities()` amont supprime au démarrage les identifiants `roommind_*` qu'il ne connaît pas.

## Comportements

- **A8** : tout ajout est opt-in. Sans configuration du fork, les consignes, les commandes envoyées aux appareils et la liste des entités sont identiques à l'amont. Un test le vérifie.

### Réveil (`fork/wake/`)

- **A9** : par pièce, l'utilisateur choisit les personnes et, par personne, les sources : capteurs `next_alarm` (état = horodatage ; app compagnon) et capteur Garmin Connect (état et attribut `next_alarms`). Le créneau confort du matin démarre au réveil valide le plus tôt parmi les personnes **présentes** (présence inconnue = présente, comme l'amont). La fin reste celle du planning. Sans réveil valide : heure du planning. Le préchauffage reste celui appris par RoomMind : aucun préchauffage codé dans le fork.
- **A10** : le réveil retenu pour un jour est mémorisé et survit au redémarrage, car les capteurs passent au réveil suivant dès que l'alarme sonne. Il est exposé par personne dans `sensor.roommind_wake_<id_personne>` (`device_class: timestamp`, `unknown` sans réveil), `unique_id` `roommindfork_wake_<id_personne>`.

### Interface avec Energy Priority (`fork/ep_bridge/`)

- **A11** : contrat d'entités, identique dans la grille du fork Energy Priority. Changer un nom, une unité ou un sens exige un ADR dans les deux dépôts.

| Sens | Entité | Valeur | Signification |
|---|---|---|---|
| RoomMind → EP | `sensor.roommind_<area_id>_energy_priority` | entier 1–100, sans unité | Priorité courante ; **1 = la plus critique**, comme EP. |
| RoomMind → EP | `binary_sensor.roommind_<area_id>_energy_demand` | on/off | La pièce peut utiliser du surplus maintenant (créneau confort ou fenêtre d'anticipation, et température sous la consigne visée). |
| RoomMind → EP | `binary_sensor.roommind_<area_id>_energy_active` | on/off | La pièce chauffe réellement. |
| EP → RoomMind | entité « surplus accordé » de la pièce (choisie par l'utilisateur) | on/off | EP réserve la puissance de la pièce. |

- **A12** : par pièce, l'utilisateur règle une priorité de base, une priorité à l'approche et une durée d'approche (minutes). La priorité va de la première vers la seconde à mesure que le prochain créneau confort approche et garde la seconde pendant le créneau. Calcul dans une fonction pure de `fork/logic`.
- **A13** : un « surplus accordé » permet seulement d'avancer le chauffage vers la consigne confort du prochain créneau, sans la dépasser. Un refus, une entité absente ou `unavailable` ne retarde, ne baisse et ne coupe jamais le confort prévu : RoomMind se comporte alors comme sans EP.

### Mode invité (`fork/guest/`)

- **A14** : `switch.roommind_guest_mode` (global), liste configurable de pièces « chambre d'amis », un planning invité (`schedule.*`) par pièce, date de fin facultative qui éteint l'interrupteur. Activé : ces pièces ignorent l'absence (présence et occupation) et suivent le planning invité, sans ajustement par réveil. Ordre : consigne manuelle > vacances > invité > présence. Désactivé : la configuration d'origine s'applique, rien n'a été réécrit dans le store amont.

## Où va quoi

| Je veux ajouter | Il va dans |
|---|---|
| Un calcul ou une règle métier | `custom_components/roommind/fork/logic/` |
| Une lecture d'état ou une entité | `custom_components/roommind/fork/<wake\|guest\|ep_bridge>/` |
| Un réglage | `fork/store.py`, `fork/websocket.py`, `frontend/src/fork/` |
| Un test | `tests/fork/` |

- **A15** : tout nouveau code est placé selon ce tableau.

## Tests et livraison

- **A16** : chaque règle de comportement (A8–A14) a au moins un test. Cas obligatoires : réveil absent, passé, après la fin du créneau, plusieurs personnes dont une absente, redémarrage après la sonnerie, changement d'heure ; invité avec date de fin ; EP absent, refus, `unavailable` ; fork non configuré = amont. L'heure est figée dans les tests.
- **A17** : une PR par changement. CI verte obligatoire (pytest avec couverture ≥ 95 %, ruff, mypy, contrôles frontend), `dev/check` en local. Review par un agent d'une autre famille que l'auteur.
- **A18** : l'amont est fusionné chaque jour par `.github/workflows/fork-sync-upstream.yml` depuis `snazzybean/roommind:main`. Fusion propre **et** tests verts : `main` avance. Conflit ou tests rouges : une PR est ouverte, rien n'est poussé sur `main`. C'est la seule exception à « une PR par changement ».
- **A19** : releases manuelles par `.github/workflows/fork-release.yml`, tag `v<version amont>-antonin.<n>`. La version suffixée est écrite dans `manifest.json` et `const.VERSION` pendant le build seulement. Installation par HACS en dépôt personnalisé. Les workflows amont inutiles au fork (release, stale, reopen, auto-merge Dependabot) sont désactivés dans les réglages GitHub, pas modifiés.
- **A20** : bascule pièce par pièce. RoomMind pilote directement l'entité `climate` de la pièce en Full Control avec la sonde de température externe actuelle. Une pièce pilote d'abord ; ses automatisations calendrier sont désactivées (pas supprimées) pendant la validation.
- **A21** : aucune PR, issue ou commentaire vers l'amont sans demande explicite de l'utilisateur.

## Décisions (ADR)

| ADR | Date | Décision | Raison |
|---|---|---|---|
| ADR-001 | 2026-12-08 | Couplage avec EP uniquement par entités HA (A3, A11). | Chaque intégration reste installable seule. |
| ADR-002 | 2026-12-08 | Priorité solaire par pièce, variable selon le planning (A12). | Servir d'abord la pièce dont le créneau approche. |
| ADR-003 | 2026-12-08 | Début du créneau du matin = réveil le plus tôt des présents (A9). | Chauffer quand on se lève. |
| ADR-004 | 2026-12-08 | Mode invité global avec liste de pièces (A14). | Une chambre d'amis ne dépend pas de la présence du foyer. |
| ADR-005 | 2026-12-08 | Fork qui suit l'amont : modules séparés, accroches minimales, fusion quotidienne (A1, A4, A18). | Limiter les conflits. |
| ADR-006 | 2026-12-08 | Entité de réveil retenu par personne (A10). | Débogage, accepté par l'utilisateur. |
| ADR-007 | 2026-12-08 | RoomMind pilote les clims en direct, bascule progressive (A20). | Retour arrière simple. |

- **A22** : le code respecte les décisions ci-dessus ; un changement de décision passe par un nouvel ADR.
