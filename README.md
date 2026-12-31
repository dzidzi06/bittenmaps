# BittenMaps

BittenMaps est un explorateur visuel des détenteurs Alpha de Bittensor. Il présente la répartition des positions par subnet et les relations entre adresses lorsque des transferts on-chain sont effectivement observés.

## Expérience utilisateur

- **Vue générale** : une bulle par subnet. La taille représente le nombre de détenteurs recensés ; les montants Alpha ne sont pas comparés entre subnets.
- **Analyse d'un subnet** : bulles de détenteurs classées par stake Alpha et clusters construits uniquement à partir des transferts Alpha observés. Les relations TAO sont accessibles dans une couche séparée afin de préserver la lisibilité.
- **Panneau d'analyse** : adresse sélectionnée, stake, part du subnet, nombre d'adresses dans le groupe et transferts observés.
- **Liste synchronisée** : recherche locale, tri par stake, part ou adresse, sélection depuis la liste.
- **Navigation** : recherche de subnet et de coldkey, déplacement par glisser, zoom molette/pincement et recentrage.
- **Adresses intermédiaires** : affichées séparément des détenteurs actuels lorsque leur statut est confirmé. Si le snapshot ne permet pas de confirmer leur statut, elles sont explicitement qualifiées d'inconnues.
- **Relations TAO** : masquées par défaut sur la carte Alpha ; un contrôle permet d'afficher toutes les relations TAO et leurs contreparties sans les intégrer aux clusters Alpha.

## Règles d'analyse

1. Une bulle de détenteur représente une adresse présente dans le snapshot de positions du subnet.
2. Un trait est dessiné uniquement pour un transfert présent dans les données collectées et lorsque le manifeste de couverture est accepté par le moteur.
3. Les groupes sont les composantes connexes des transferts observés. Ils ne constituent pas une preuve de propriétaire commun, de contrôle commun ou de coordination.
4. Une adresse observée dans un transfert mais absente de la liste complète des détenteurs est affichée comme contrepartie intermédiaire. Si la liste complète n'est pas disponible, son statut reste inconnu.
5. Les transferts dont la couverture n'est pas vérifiable ne sont pas utilisés pour créer des liens.
6. Les données TaoSwap sont prioritaires. Bittensor.ai est conservé comme source de secours, jamais comme confirmation automatique d'une absence de données.

## Sources et collecte

- **Positions Alpha** : lecture on-chain Bittensor au même bloc, avec contrôle des montants observés par rapport aux totaux attendus des pools.
- **Transferts** : TaoSwap en source principale. Les transferts TAO sont collectés depuis le flux global ; les transferts Alpha `transfer_stake` et `transfer_stake_limit` sont interrogés par subnet, avec découpage récursif des plages de blocs lorsque l'index dépasse la limite de 10 000 lignes.
- **Snapshots statiques** : `public/data/index.json`, un fichier `public/data/{netuid}.json` par subnet et des index coldkey fragmentés dans `public/data/wallet-index/`.
- **Historique des transferts** : `public/data/transfers/index.json` et un fichier par subnet.
- **Pas de base de données ni de requête blockchain côté navigateur** : l'interface lit les fichiers statiques publiés par le Worker.

### Limites de couverture

Le manifeste des transferts indique la plage réellement collectée. Une couverture cumulative depuis le début observé n'est pas équivalente à une couverture depuis le bloc de genèse. BittenMaps ne doit jamais annoncer un historique complet depuis la genèse tant que cette continuité n'est pas explicitement vérifiée. La date de collecte et la plage de blocs doivent être consultées avant toute interprétation.

Le snapshot des positions distingue le nombre total de détenteurs, les positions détaillées et les positions restantes agrégées. Une bulle « Autres » n'est pas une adresse individuelle et ne doit pas être interprétée comme un portefeuille.

Le collecteur Alpha/Root TEST a terminé avec succès le 31 décembre 2026 : collecte des positions, validation de cohérence des snapshots et publication sur la branche `bittenmaps-redesign`.

## Développement et déploiement

- Site servi avec Cloudflare Workers Static Assets.
- Déploiement de test isolé : Worker `bittenmaps-redesign-test`, URL `https://bittenmaps-redesign-test.belgasmiramzi.workers.dev`.
- Collecte Alpha de test : `.github/workflows/collect-alpha-test.yml` met à jour uniquement les données de transfert de la branche `bittenmaps-redesign`, puis déclenche le déploiement TEST.
- Branche de refonte : `bittenmaps-redesign`.
- Le Worker officiel `bittenmaps` n'est pas déployé par le workflow de refonte.
- Le workflow `.github/workflows/deploy-redesign.yml` lance les tests, vérifie le JavaScript embarqué, contrôle les manifestes, puis déploie et vérifie uniquement le Worker TEST.

### Workflows GitHub Actions

| Workflow | Branche cible | Rôle | Statut |
|---|---|---|---|
| `.github/workflows/deploy-redesign.yml` | `bittenmaps-redesign` | Tests Python/JS, tests navigateur, déploiement et vérification du Worker TEST uniquement | Actif |
| `.github/workflows/collect-redesign.yml` | `bittenmaps-redesign` | Collecte des positions Alpha et soldes TAO cohérents sur un même bloc | Actif |
| `.github/workflows/collect-alpha-test.yml` | `bittenmaps-redesign` | Collecte de l'historique des transferts Alpha TaoSwap pour TEST | Actif |
| `.github/workflows/collect-conviction-taoswap.yml` | `bittenmaps-redesign` | Collecte Conviction TaoSwap pour TEST, déclenchable manuellement | Actif |
| `.github/workflows/deploy.yml` | `main` | Déploiement du Worker officiel | Production, conservé hors de cette branche |
| `.github/workflows/collect.yml` | `main` | Collecte planifiée de production | Production, conservé hors de cette branche |

Les anciens outils de diagnostic TaoSwap liés à la branche de migration ne font pas partie du circuit actuel de TEST ou de production et sont retirés de cette branche. Les scripts de collecte historiques non supprimés restent en place tant que leur remplacement complet n'est pas démontré.

Sur TEST, les collecteurs disposent d'un déclenchement manuel (`workflow_dispatch`) et de déclencheurs lors des modifications de leur code. Les événements planifiés GitHub Actions ne s'exécutent que depuis la branche par défaut du dépôt ; comme `main` reste la branche de production et n'est pas modifiée, aucune cadence automatique TEST n'est annoncée ici. Une planification périodique de TEST nécessitera un ordonnanceur externe autorisé.

### Tests locaux

```bash
pip install "requests>=2.31,<3"
python -m py_compile collect.py collect_balances.py collect_conviction_taoswap.py collect_transfers_taoswap.py
python -m unittest discover -s tests -v
```

Le contrôle JavaScript utilisé en CI extrait le script intégré à `public/index.html` puis exécute `node --check`.

## Principes de fiabilité

- Ne jamais inventer une relation entre deux portefeuilles.
- Ne pas confondre transfert, délégation, validateur commun et propriété commune.
- Ne pas assimiler absence de données et solde nul.
- Ne pas masquer les limites de collecte.
- Ne pas déployer en production sans validation explicite.
