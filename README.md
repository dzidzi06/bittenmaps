# BittenMaps

Cartes interactives des détenteurs Alpha de Bittensor, hébergées sur Cloudflare Workers Static Assets.

## Deux niveaux de visualisation

- **Carte générale** : une bulle par subnet, dimensionnée par le nombre de détenteurs recensés. Les montants Alpha ne sont pas comparés entre subnets, car chaque subnet possède son propre token.
- **Carte détaillée** : sélection d'un subnet, avec tous les portefeuilles disponibles affichés individuellement, classés par montant Alpha.

Les portefeuilles sont regroupés par coldkey. Un même portefeuille peut donc apparaître dans plusieurs subnets. Le nombre de détenteurs affiché dans l'index correspond au nombre complet calculé par la collecte.

## Données et collecte

- Source : stockage on-chain Bittensor, lecture au même bloc pour assurer la cohérence.
- Collecte quotidienne via GitHub Actions, avec lancement manuel possible.
- Contrôle de cohérence : la couverture des positions est comparée aux totaux des pools Alpha. Les données d'un subnet dont la couverture n'est pas validée sont écartées.
- Fichiers statiques : `public/data/index.json` et un fichier JSON par subnet.
- Pas de base de données, pas de requête blockchain lors de la visite du site.
- Les relations historiques sont collectées séparément par `collect_transfers.py` depuis l'API Bittensor.ai `/api/v2/transfers`. Le workflow `Collect complete transfer history and deploy BittenMaps TEST` ne publie que sur le Worker de test. Il exige le secret GitHub Actions `BTAI_API_KEY` et refuse de publier si la couverture depuis le bloc de genèse ou la pagination n'est pas confirmée. Pour le lancer depuis cette branche de test, ajouter le fichier déclencheur `.github/trigger-transfer-collection` après avoir configuré le secret ; le workflow collecte alors l'historique complet, enregistre les fichiers et déploie uniquement `bittenmaps-test`.
- Les transferts TAO sont collectés une fois sur tout l'historique, puis reliés uniquement aux paires d'adresses qui sont toutes deux détenteurs actuels d'un même subnet. Les transferts Alpha sont collectés par subnet source ; les transferts inter-subnets peuvent relier les détenteurs des subnets source et destination concernés.
- Le format de données version 5 conserve tous les détenteurs individuellement, ainsi que le nombre complet, le montant total et la concentration du premier portefeuille. Chaque coldkey est enregistrée individuellement dans le fichier de son subnet. L'index de recherche des coldkeys est fragmenté par préfixe de deux caractères pour éviter un fichier global volumineux.
- Les fichiers JSON sont compacts et les données restent séparées par subnet afin de limiter les transferts et les changements inutiles dans Git.

## Développement

La configuration `wrangler.jsonc` publie le dossier `public/` comme assets statiques du Worker `bittenmaps`. Les assets sont servis directement par Cloudflare, sans base de données ni Worker dynamique pour chaque page.

Le site utilise un moteur physique JavaScript natif sur Canvas, sans bibliothèque externe. Les bulles se déplacent en continu, se repoussent et entrent en collision via une grille spatiale. Chaque bulle peut être attrapée et relâchée avec son inertie. Le déplacement de la carte se fait sur le fond ; l'échelle reste fixe. Dans la carte détaillée, seules les relations confirmées par un transfert on-chain entre deux détenteurs du subnet peuvent créer un lien visuel. Les groupes sont déterminés par les composantes de ces transferts directs ; les détenteurs sans relation connue restent isolés. Aucun lien n'est déduit d'un validateur commun, du classement ou de la proximité graphique. Les liens ne sont affichés qu'après validation d'une couverture historique complète depuis le bloc de genèse.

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
