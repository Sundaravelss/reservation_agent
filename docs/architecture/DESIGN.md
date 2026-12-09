# Présentation des schémas

La référence est la section architecture du [portfolio AImetier](https://svelselvaraj.github.io/aimetier-portfolio/#architecture). La capture de la page, sa feuille de style et le SVG des composants ont été inspectés le 9 décembre 2026. La référence présente un bandeau sombre, des planches blanches, des nœuds de couleur douce et une lecture guidée sous le dessin. [Feuille de style de référence](https://svelselvaraj.github.io/aimetier-portfolio/assets/style.css) · [Schéma de référence](https://svelselvaraj.github.io/aimetier-portfolio/assets/instance.svg)

Les couleurs reprises de la feuille de style sont le fond sombre `#101724`, le texte `#152032`, le texte secondaire `#48576a`, les liens `#214dac`, les séparateurs `#ccd4df` et le fond de page `#f6f7fa`. La pile de polices est Inter, Segoe UI et Arial. Le document utilise les polices disponibles sur le poste, sans télécharger de ressource.

Les trois vues, leur grille, les couleurs des rôles et les mentions « Exercé », « Partiel » et « Cible » sont propres au projet événementiel. Les états sont écrits dans chaque nœud. Un trait discontinu sur un connecteur indique un retour, de la télémétrie ou un lien proposé, selon son libellé et sa vue. La navigation par clavier donne accès aux mêmes explications que le clic. Le PDF utilise les règles d’impression A3 paysage du HTML.

## Régénérer les exports

Les deux sources sont `index.html` (français) et `en.html` (anglais). Dans chaque page, `plates` définit textes, sources et géométrie. La vue interactive appelle `buildSvg` et les téléchargements utilisent `exportedSvg`. Modifier les deux langues avant de régénérer les six SVG et le PDF français. Le concepteur peut ouvrir les deux pages directement depuis le système de fichiers.

Depuis la racine du dépôt, ces commandes installent Playwright dans un répertoire temporaire, hors des dépendances du projet. Elles nécessitent Node.js, npm et l’accès au registre et au téléchargement du navigateur.

```sh
export DIAGRAM_TOOLS="$(mktemp -d)"
npm install --prefix "$DIAGRAM_TOOLS" playwright@1.62.1
"$DIAGRAM_TOOLS/node_modules/.bin/playwright" install chromium
export PLAYWRIGHT_MODULE="$DIAGRAM_TOOLS/node_modules/playwright"
node docs/architecture/export.cjs
node docs/architecture/export.cjs --check
```

Avec une installation Playwright existante, renseigner directement `PLAYWRIGHT_MODULE`. La variable facultative `CHROMIUM_PATH` permet d’utiliser un exécutable Chromium ou Google Chrome déjà installé. Le script ouvre les deux pages, vérifie la référence au logo hébergé par Accor et l’interactivité de chaque composant et exporte les dessins avec la fonction de la page. L’option `--check` compare le texte des six SVG aux fichiers enregistrés, sans écrire. Le PDF utilise les règles d’impression françaises. Ses métadonnées peuvent changer entre deux impressions.
