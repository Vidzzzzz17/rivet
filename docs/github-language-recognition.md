# GitHub language recognition

Rivet source uses the `.rvt` extension. The repository tracks these files as
text, and its [TextMate grammar](../editors/rivet.tmLanguage.json) uses the
scope `source.rivet`.

GitHub's language badge, language search and syntax highlighting depend on
[GitHub Linguist](https://github.com/github-linguist/linguist). As checked on
January 1, 2027, its official
[language table](https://github.com/github-linguist/linguist/blob/main/lib/linguist/languages.yml)
does not register Rivet or `.rvt`. A custom `.gitattributes` language
override cannot register an unrecognized language.

## Path to upstream support

- Maintain a stable, licensed grammar and accurate sample programs covering
  the language's actual syntax; avoid misclassifying other file formats.
- Build genuine adoption by developers using Rivet in public projects.
- After meeting the current
  [Linguist usage requirements](https://github.com/github-linguist/linguist/blob/main/CONTRIBUTING.md#language-extension-and-filename-usage-requirements),
  prepare an upstream contribution with the language metadata, grammar,
  representative licensed samples, detection tests and evidence of usage.

Linguist currently requires at least 2,000 recently indexed source files for
an extension typically occurring multiple times in a project, excluding
forks, distributed among genuine public repositories. The maintainers assess
actual use. Do not generate artificial repositories or label other languages
as Rivet to inflate adoption. Acceptance and rollout to GitHub are decisions
of the upstream project.

The canonical grammar is checked against the packaged VS Code grammar using
the real TextMate/Oniguruma tokenizer. Run
`npm ci --prefix editors/grammar-tests --ignore-scripts --no-audit --no-fund`
and `npm test --prefix editors/grammar-tests` to verify language registration,
native types, interpolation, Unicode names, error recovery and the shipped
example corpus. These checks improve syntax highlighting, not GitHub
registration or language adoption.

Until then, use the Rivet editor grammar. GitHub may display the source as
plain text and will not show a genuine Rivet language statistic.
