# Architecture : fork RoomMind

Grille d'architecture du fork `Antonin-Bruzard/roommind` de [`snazzybean/roommind`](https://github.com/snazzybean/roommind). Chaque règle a un numéro stable (`A1`, `A2`…), cité dans les briefs et les revues. Ne renumérote pas.

Base du fork : release amont **v2.1.0** (`a56683c`). Elle n'avance que par releases amont (A18).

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

- **A4** : seules les modifications ci-dessous sont permises dans les fichiers amont. Chacune porte le commentaire neutre `# fork-hook: Hn` (`//` en TypeScript). H1 à H9 et H12 tiennent en 10 lignes au plus par fichier et n'ont aucun effet quand la fonction est désactivée ; H10 et H11 sont des durcissements toujours actifs. Une nouvelle accroche exige un ADR.

| Id | Fichier | Rôle |
|---|---|---|
| H1 | `__init__.py` (`async_setup_entry`) | Démarrer la façade avant le premier rafraîchissement ; arrêt via `entry.async_on_unload`. |
| H2 | `coordinator.py` (début de `_async_process_room`) | Ajuster des **copies** en mémoire de la pièce et des réglages (mode invité). Jamais persistées, jamais partagées entre pièces. |
| H3 | `coordinator.py` (après `read_schedule_blocks`) | Ajuster les blocs de planning (réveil, anticipation solaire). |
| H4 | `coordinator.py` (`_resolve_schedule_targets`) | Déduire on/off des blocs ajustés, et non de l'état de l'entité `schedule`. |
| H5 | `switch.py`, `sensor.py`, `binary_sensor.py` (`async_setup_entry`) | Ajouter les entités du fork. |
| H6 | `const.py` (`PLATFORMS`) | Seulement si une nouvelle plateforme devient nécessaire. |
| H7 | `services/analytics_service.py` (après `read_schedule_blocks`) | Afficher les blocs ajustés dans les graphiques. |
| H8 | `frontend/src/roommind-panel.ts` | Importer et afficher la section du fork. |
| H9 | `SECURITY.md` | Grille du fork placée **avant** le texte amont, conservé intact. |
| H10 | `websocket_api.py` | Appliquer les niveaux d'accès de S21. |
| H11 | Fichiers amont concernés par S17 à S21 | Durcissement minimal, testé, sans changement de comportement pour des entrées valides. S20 pour `diagnostics.py` (ADR-018), S21 pour `switch.py` (ADR-019). |
| H12 | `frontend/src/components/rs-room-detail.ts`, `components/room-detail/rs-room-hero.ts`, `card/roommind-room-card.ts`, `components/settings/settings-categories.ts`, `components/rs-settings.ts` | Insérer la carte réveil, les pastilles et la section invité du fork (ADR-020). Une insertion d'au plus 10 lignes par fichier, sans effet sans configuration. |

- **A5** : aucun fichier amont n'est reformaté, renommé ou déplacé. `manifest.json` et `const.VERSION` gardent la version amont dans git (voir A19).

## Conventions de nommage

- **A6** : Python en `snake_case`, classes en `PascalCase`, préfixe `async_` pour les coroutines, types sur toutes les signatures. `mypy` et `ruff` du projet passent.
- **A7** : le `unique_id` de toute entité du fork commence par `roommindfork_`. Jamais par `roommind_` : `cleanup_orphaned_entities()` amont supprime au démarrage les identifiants `roommind_*` qu'il ne connaît pas.

## Comportements

- **A8** : toute fonction ajoutée est opt-in. Sans configuration du fork, les consignes, les commandes envoyées aux appareils et la liste des entités sont identiques à l'amont, aux durcissements de sécurité près (S17–S22). Un test le vérifie.

### Réveil (`fork/wake/`)

- **A9** : par pièce, l'utilisateur choisit les personnes et, par personne, les sources : capteurs `next_alarm` (état = horodatage ; app compagnon) et capteur Garmin Connect (état et attribut `next_alarms`). Réglages par pièce : fenêtre du matin (défaut 04:00–11:00) et durée minimale de confort après le réveil (défaut 60 min). Seuls comptent les réveils dans la fenêtre, des personnes **présentes** (présence inconnue = présente, comme l'amont) ; le plus tôt gagne. Le créneau du matin (premier bloc du jour qui commence dans la fenêtre) démarre à ce réveil et finit au plus tard de : fin prévue, réveil + durée minimale. Il vaut même si le réveil tombe après la fin prévue. Sans réveil valide : planning inchangé. Le préchauffage ou pré-refroidissement reste celui appris par RoomMind.

  Retour en éco au départ (ADR-021) : si aucune personne présente n'a de réveil du jour, mais qu'au moins une personne configurée et **absente** a un réveil retenu pour aujourd'hui dans la fenêtre de la pièce, le créneau du matin est **retiré** du planning du jour. La pièce repasse donc en éco, ou s'éteint selon `schedule_off_action`, même si l'entité `schedule` est encore « on » ; les autres blocs du jour et les autres jours ne changent pas, et le préchauffage vers le bloc retiré n'a pas lieu. Une personne qui revient réactive la règle du réveil des présents. Sans réveil retenu ni valide aujourd'hui (réveil d'hier, hors fenêtre, ou aucune personne), le planning reste inchangé. La même décision est appliquée par H3 (blocs) et H4 (on/off).
- **A10** : le réveil retenu pour un jour est mémorisé et survit au redémarrage, car les capteurs passent au réveil suivant dès que l'alarme sonne. Il est exposé par personne dans `sensor.roommind_wake_<id_personne>` (`device_class: timestamp`, `unknown` sans réveil), `unique_id` `roommindfork_wake_<id_personne>`.

### Interface avec Energy Priority (`fork/ep_bridge/`)

- **A11** : contrat d'entités, identique dans la grille du fork Energy Priority. Changer un nom, une unité ou un sens exige un ADR dans les deux dépôts.

| Sens | Entité | Valeur | Signification |
|---|---|---|---|
| RoomMind → EP | `sensor.roommind_<area_id>_energy_priority` | entier 1–100, sans unité | Priorité courante ; **1 = la plus critique**, comme EP. |
| RoomMind → EP | `binary_sensor.roommind_<area_id>_energy_demand` | on/off | La pièce peut utiliser du surplus maintenant : la consigne confort (chaud ou froid) du créneau en cours ou du prochain créneau n'est pas atteinte. |
| RoomMind → EP | `binary_sensor.roommind_<area_id>_energy_active` | on/off | La pièce chauffe ou refroidit réellement. |
| EP → RoomMind | entité « surplus accordé » de la pièce (choisie par l'utilisateur) | on/off | EP réserve la puissance de la pièce. |

- **A12** : la priorité d'une pièce dépend de l'écart de température que le modèle RoomMind **prévoit** au début du prochain créneau confort (chaud : consigne − température prévue ; froid : température prévue − consigne ; jamais négatif). Plus l'écart est grand, plus la priorité monte (valeur plus petite), de façon continue et monotone : ni paliers, ni rampe en fonction de l'heure. Réglages par pièce : priorité de base, priorité maximale (valeur ≤ base) et écart qui donne la priorité maximale. Pendant un créneau : écart mesuré à la consigne en cours. Sans prévision fiable : écart actuel ; sans température : priorité de base. Fonction pure dans `fork/logic`.
- **A13** : pour une pièce couplée à EP :
  - Le préchauffage ou pré-refroidissement appris **tourne toujours, même sans surplus**, pour que la pièce soit à la consigne au début du créneau confort.
  - **Pendant un créneau confort, le planning gagne**, avec ou sans surplus.
  - Hors créneau et hors préchauffage appris, sans surplus accordé (refus, entité absente ou `unavailable`), la pièce reste en éco.
  - Avec surplus accordé : le démarrage peut avoir lieu plus tôt et stocker de la chaleur (ou du froid), **plafonné à la consigne confort** du prochain créneau.

  Une pièce non couplée se comporte comme sans EP.
- **A25** : le couplage EP est **désactivé par défaut**. Il reste désactivé tant que la fonction « pièces » d'Energy Priority n'est pas publiée dans une release de l'amont `guillian77/ha-energy-priority`.

### Mode invité (`fork/guest/`)

- **A14** : `switch.roommind_guest_mode` (global), liste configurable de pièces « chambre d'amis », un planning invité (`schedule.*`) par pièce, date de fin facultative qui éteint l'interrupteur. Activé : ces pièces suivent le planning invité, sans ajustement par réveil, ignorent l'absence **et les détecteurs « pièce vide »**. Ordre pour elles : consigne manuelle > invité > vacances > présence. Les autres pièces gardent l'ordre amont et passent en vacances si le mode vacances est actif. Désactivé : la configuration d'origine s'applique, rien n'a été réécrit dans le store amont.

## Où va quoi

| Je veux ajouter | Il va dans |
|---|---|
| Un calcul ou une règle métier | `custom_components/roommind/fork/logic/` |
| Une lecture d'état ou une entité | `custom_components/roommind/fork/<wake\|guest\|ep_bridge>/` |
| Un réglage | `fork/store.py`, `fork/websocket.py`, `frontend/src/fork/` |
| Un test | `tests/fork/` |

- **A15** : tout nouveau code est placé selon ce tableau.

## Tests et livraison

- **A16** : chaque règle de comportement (A8–A14, A23–A25) a au moins un test. Cas obligatoires : réveil absent, passé, hors fenêtre, après la fin du créneau, plusieurs personnes dont une absente, redémarrage après la sonnerie, changement d'heure ; retour en éco au départ de la personne réveillée (présente sans réveil + absente avec réveil retenu, retour de la personne, réveil retenu d'hier ou hors fenêtre, `unknown`/`unavailable` = présente, redémarrage, aucune configuration) ; invité avec vacances actives, pièce vide et date de fin ; couplage désactivé par défaut ; EP absent, refus, `unavailable`, accord ; préchauffage sans surplus ; stockage plafonné ; chaud et froid ; priorité sans prévision ; fork non configuré = amont. L'heure est figée dans les tests.
- **A17** : une PR par changement. CI verte obligatoire (pytest avec couverture ≥ 95 %, ruff, mypy, contrôles frontend), `dev/check` en local. Review par un agent d'une autre famille que l'auteur.
- **A18** : le fork suit **uniquement les releases publiées** par l'amont (ni `main`, ni pré-release). Un workflow quotidien `.github/workflows/fork-sync-upstream.yml` détecte une nouvelle release et ouvre **toujours** une PR à relire, même sans conflit. Rien n'est poussé directement sur `main` ni fusionné automatiquement. La PR est fusionnée par commit de merge (pas de squash), pour garder l'historique amont.
- **A19** : releases manuelles par `.github/workflows/fork-release.yml`, tag `v<version amont>-antonin.<n>`. La version suffixée est écrite dans `manifest.json` et `const.VERSION` pendant le build seulement. L'archive est jointe **avant** publication (release non modifiable ensuite). Installation par HACS en dépôt personnalisé. Les workflows amont sont désactivés dans les réglages GitHub, pas modifiés. Seuls `CI` et `Release` amont restent actifs, jusqu'à leur remplacement par `fork-ci.yml` (mêmes contrôles) et `fork-release.yml` ; ils sont alors désactivés. `Release` amont, qui joint l'archive après publication, est désactivé avant la première release du fork.
- **A20** : bascule pièce par pièce. RoomMind pilote directement l'entité `climate` de la pièce en Full Control avec la sonde de température externe actuelle, **chaud et froid dès le début** (mode Auto, consignes chaud et froid séparées). Une pièce pilote d'abord ; ses automatisations calendrier sont désactivées (pas supprimées) pendant la validation.
- **A21** : aucune PR, issue ou commentaire vers l'amont sans demande explicite de l'utilisateur.
- **A23** : les réglages des ajouts (réveil, invité, priorité) se font dans le panneau RoomMind, réservé aux admins.
- **A24** : réveil, invité et surplus s'appliquent au chaud **et** au froid, avec leurs consignes séparées.

## Prérequis (utilisateur ou orchestrateur)

- Fait : workflows GitHub Actions activés, workflows amont inutiles désactivés (A19).
- **À faire (utilisateur)** : créer un token limité à ce dépôt avec le droit « workflows » (en plus de contenu et PR) et l'enregistrer comme secret Actions, avant la synchronisation amont.
- Fait : releases non modifiables activées.
- Avant d'activer le couplage EP : fonction publiée dans une release de l'amont `guillian77/ha-energy-priority` (A25).

## Décisions (ADR)

| ADR | Date | Décision | Raison |
|---|---|---|---|
| ADR-001 | 2026-12-08 | Couplage avec EP uniquement par entités HA (A3, A11). | Chaque intégration reste installable seule. |
| ADR-002 | 2026-12-08 | Priorité solaire par pièce. Mode de calcul remplacé par ADR-008. | Servir d'abord la pièce qui en a le plus besoin. |
| ADR-003 | 2026-12-08 | Début du créneau du matin = réveil le plus tôt des présents (A9). | Chauffer quand on se lève. |
| ADR-004 | 2026-12-08 | Mode invité global avec liste de pièces (A14). | Une chambre d'amis ne dépend pas de la présence du foyer. |
| ADR-005 | 2026-12-08 | Fork qui suit l'amont : modules séparés, accroches minimales (A1, A4). Rythme de fusion remplacé par ADR-013. | Limiter les conflits. |
| ADR-006 | 2026-12-08 | Entité de réveil retenu par personne (A10). | Débogage, accepté par l'utilisateur. |
| ADR-007 | 2026-12-08 | RoomMind pilote les clims en direct, bascule progressive (A20). | Retour arrière simple. |
| ADR-008 | 2026-12-09 | Priorité selon l'écart prévu au prochain créneau (A12). | La pièce la plus loin de sa consigne passe devant. |
| ADR-009 | 2026-12-09 | Sans surplus : éco hors créneau ; le planning gagne pendant le créneau (A13). Remplace « avance seulement ». | Consommer le solaire sans sacrifier le confort. |
| ADR-010 | 2026-12-09 | Fenêtre du matin par pièce et durée minimale après réveil (A9). | Garder du confort même après un réveil tardif. |
| ADR-011 | 2026-12-09 | Invité prioritaire sur vacances dans les chambres d'amis (A14). | L'invité est là même si le foyer est parti. |
| ADR-012 | 2026-12-09 | Chaud et froid dès le début (A20, A24). | Même système été comme hiver. |
| ADR-013 | 2026-12-09 | Amont : releases publiées seulement, toujours par PR (A18). Remplace la fusion quotidienne de `main`. | Tout code amont est relu avant d'entrer. |
| ADR-014 | 2026-12-09 | Réglages des ajouts dans le panneau, admins seulement (A23). | Un seul endroit de configuration. |
| ADR-015 | 2026-12-09 | Base du fork = release v2.1.0 (`a56683c`), pas le `main` amont (A18). | Partir d'un code publié. |
| ADR-016 | 2026-12-09 | Configuration et données sensibles réservées aux admins ; pilotage des pièces existantes ouvert à tous les utilisateurs HA (S21). | Tout le foyer règle son confort sans pouvoir reconfigurer. |
| ADR-017 | 2026-12-09 | Couplage EP désactivé par défaut jusqu'à sa publication par l'amont EP (A25). | Le fork EP n'est pas installé. |
| ADR-018 | 2026-12-09 | H11 couvre aussi S20 pour `diagnostics.py` : l'export amont est durci sur place. | Les diagnostics HA sont un export public au même titre que S13. |
| ADR-019 | 2026-12-09 | H11 couvre aussi S21 pour `switch.py` : vacances, contrôle global et automatisme des volets refusent un utilisateur non admin ; le switch d'activation d'une pièce reste ouvert. | Ces trois switches écrivent des réglages réservés aux admins (S21). |
| ADR-020 | 2026-12-09 | H12 : le frontend du fork s'insère dans cinq fichiers amont (détail pièce, en-tête de pièce, carte, catégories et rendu des réglages), une insertion d'au plus 10 lignes par fichier, sans effet sans configuration. | H8 seul ne peut pas placer la carte réveil, les pastilles et la section invité aux endroits prévus par le design. |
| ADR-021 | 2026-12-10 | Retour en éco au départ de la personne réveillée : sans réveil des présents, un réveil retenu d'une personne absente aujourd'hui dans la fenêtre retire le créneau du matin ; H3 et H4 partagent la décision (A9). | Ne pas chauffer une pièce vide jusqu'à la fin du créneau quand le réveil qui a lancé le confort a quitté la maison. |

- **A22** : le code respecte les décisions ci-dessus ; un changement de décision passe par un nouvel ADR.
