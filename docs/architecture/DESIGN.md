# Présentation des schémas

La référence est la section architecture du [portfolio AImetier](https://svelselvaraj.github.io/aimetier-portfolio/#architecture). La capture de la page, sa feuille de style et le SVG des composants ont été inspectés le 9 décembre 2026. La référence présente un bandeau sombre, des planches blanches, des nœuds de couleur douce et une lecture guidée sous le dessin. [Feuille de style de référence](https://svelselvaraj.github.io/aimetier-portfolio/assets/style.css) · [Schéma de référence](https://svelselvaraj.github.io/aimetier-portfolio/assets/instance.svg)

Les couleurs reprises de la feuille de style sont le fond sombre `#101724`, le texte `#152032`, le texte secondaire `#48576a`, les liens `#214dac`, les séparateurs `#ccd4df` et le fond de page `#f6f7fa`. La pile de polices est Inter, Segoe UI et Arial. Le document utilise les polices disponibles sur le poste, sans télécharger de ressource.

Les trois vues, leur grille, les couleurs des rôles et les mentions « Exercé », « Partiel » et « Cible » sont propres au projet événementiel. Les états sont écrits dans chaque nœud. Un trait discontinu sur un connecteur indique un retour, de la télémétrie ou un lien proposé, selon son libellé et sa vue. Les trois schémas interactifs et leurs commentaires se consultent dans le guide principal en [français](../fr.html#runtime) ou en [anglais](../index.html#runtime). Les anciennes adresses `architecture/index.html` et `architecture/en.html` redirigent vers les sections correspondantes du guide. Les liens de secours restent utilisables lorsque JavaScript est désactivé.

## Modifier puis régénérer les exports

### Architecture AWS et pilote Outlook

Les deux vues AWS du guide présentent la qualification définie en Terraform et le pilote de messagerie proposé. Le guide affiche les SVG dans la page, avec des composants sélectionnables et un lien vers chaque dessin en taille réelle. Les explications se trouvent dans `aws-definition.{en,fr}.json` et `pilot-definition.{en,fr}.json`. Les dessins AWS utilisent des identifiants de nœuds identiques dans les deux langues. [Icônes de services et provenance](aws-icons/SOURCE.md)

Depuis la racine du dépôt, régénérer les quatre SVG et les deux pages HTML avec `python3 scripts/build_guide.py`. La CI appelle `python3 scripts/build_guide.py --check` pour détecter les écarts entre les définitions, les SVG et le HTML. [Architecture AWS](../fr.html#aws-architecture) · [Pilote Outlook](../fr.html#aws-pilot)

### Parcours, dossier et évaluations

Les sources sont [plates.fr.json](plates.fr.json) et [plates.en.json](plates.en.json). Les clés `systeme`, `parcours` et `qualite` correspondent aux sections `runtime`, `workflow` et `quality` du guide. Chaque planche conserve sa géométrie, ses arêtes, son titre, son résumé, ses notes et sa légende. Chaque nœud contient un identifiant stable, son statut, son texte visible, son explication détaillée et ses références dans le dépôt. Conserver les mêmes identifiants dans les deux langues. Le guide relie les commentaires aux attributs SVG `data-node`.

Le moteur de rendu commun [render.js](render.js) produit les SVG à partir du JSON. Le script [export.cjs](export.cjs) imprime les trois dessins français, leurs résumés et leurs notes sur des pages A3 paysage. Modifier les sources puis régénérer les téléchargements avant de reconstruire le guide.

Depuis la racine du dépôt, ces commandes installent Playwright dans un répertoire temporaire, hors des dépendances du projet. Elles nécessitent Node.js, npm et l’accès au registre et au téléchargement du navigateur.

```sh
export DIAGRAM_TOOLS="$(mktemp -d)"
npm install --prefix "$DIAGRAM_TOOLS" playwright@1.62.1
"$DIAGRAM_TOOLS/node_modules/.bin/playwright" install chromium
export PLAYWRIGHT_MODULE="$DIAGRAM_TOOLS/node_modules/playwright"
node docs/architecture/export.cjs
node docs/architecture/export.cjs --check
```

Avec une installation Playwright existante, renseigner directement `PLAYWRIGHT_MODULE`. La variable facultative `CHROMIUM_PATH` permet d’utiliser un exécutable Chromium ou Google Chrome déjà installé. Une fois les outils installés, le rendu se fait dans un document Chromium vide et les requêtes réseau sont bloquées. L’option `--check` compare le texte des six SVG aux fichiers enregistrés, puis vérifie l’empreinte des sources et les trois pages du PDF français, sans modifier les fichiers.
