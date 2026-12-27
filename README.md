# BittenMaps

Cartes interactives des détenteurs Alpha de Bittensor, hébergées sur Cloudflare Workers Static Assets.

## Deux niveaux de visualisation

- **Carte générale** : une bulle par subnet, dimensionnée par le nombre de détenteurs recensés. Les montants Alpha ne sont pas comparés entre subnets, car chaque subnet possède son propre token.
- **Carte détaillée** : sélection d'un subnet, avec les 250 plus gros portefeuilles affichés individuellement et le solde de tous les autres regroupé dans une bulle « Autres détenteurs ».

Les portefeuilles sont regroupés par coldkey. Un même portefeuille peut donc apparaître dans plusieurs subnets. Le nombre de détenteurs affiché dans l'index correspond au nombre complet calculé par la collecte, pas uniquement aux 250 lignes détaillées.

## Données et collecte

- Source : stockage on-chain Bittensor, lecture au même bloc pour assurer la cohérence.
- Collecte quotidienne via GitHub Actions, avec lancement manuel possible.
- Contrôle de cohérence : la couverture des positions est comparée aux totaux des pools Alpha. Les données d'un subnet dont la couverture n'est pas validée sont écartées.
- Fichiers statiques : `public/data/index.json` et un fichier JSON par subnet.
- Pas de base de données, pas de requête blockchain lors de la visite du site.
- Le format de données version 4 conserve le nombre complet de détenteurs, le montant total et la concentration du premier portefeuille. Chaque subnet affiche au plus 250 adresses individuellement ; tous les autres détenteurs sont réunis dans une bulle agrégée avec leur nombre et leur montant cumulés.
- Les fichiers JSON sont compacts et les données restent séparées par subnet afin de limiter les transferts et les changements inutiles dans Git.

## Développement

La configuration `wrangler.jsonc` publie le dossier `public/` comme assets statiques du Worker `bittenmaps`. Les assets sont servis directement par Cloudflare, sans base de données ni Worker dynamique pour chaque page.

Le site utilise un moteur JavaScript natif, sans bibliothèque cartographique externe. Le placement limite les comparaisons de collisions grâce à une grille spatiale. Le zoom à la molette ou avec les boutons, ainsi que le déplacement tactile ou à la souris, permettent d'explorer les détenteurs ; à faible zoom, les bulles proches sont regroupées en clusters cliquables. Les montants Alpha et les parts restent calculés à partir des données d'origine. Les pages et données restent des assets statiques ; la logique d'affichage s'exécute dans le navigateur.

## Déploiement

Déployer depuis la racine du dépôt avec Wrangler, après authentification Cloudflare et sélection du compte approprié :

```bash
npx wrangler deploy
```

Le Worker et les assets statiques doivent rester sur l'offre gratuite. Surveiller les quotas Workers du compte avant d'ajouter des fonctions dynamiques ou des services de stockage payants.

### Déploiement automatique quotidien

Le workflow `Collecte` actualise les données chaque jour et publie les assets sur Cloudflare. Le workflow `Deploy BittenMaps to Cloudflare` publie les changements du site lors des mises à jour du dossier `public/`. Pour activer cette étape, ajouter ces deux secrets dans **GitHub > Settings > Secrets and variables > Actions** :

- `CLOUDFLARE_API_TOKEN` : jeton Cloudflare limité au compte concerné, avec la permission Workers Scripts:Edit.
- `CLOUDFLARE_ACCOUNT_ID` : identifiant du compte Cloudflare.

Si ces secrets sont absents, le déploiement échoue volontairement avec un message explicite afin d'éviter de croire à tort que le site a été publié. La collecte et la mise à jour des données restent distinctes du déploiement Cloudflare. Aucun service payant supplémentaire n'est requis pour les assets statiques.
