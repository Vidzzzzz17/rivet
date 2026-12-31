# Rivet website

Editorial static site with 14 pages, 95 indexed documentation entries and the original RGB wordmark. The core content snapshot corresponds to Rivet 1.2 alpha 10 at commit `2944fa4bbd4fb1161b5044ccaa72cee33374f690`. The separate Project quickstart documents the Alpha 11 source workflow, not the older Alpha 10 artifacts. No runtime framework, keys, network search or analytics.

Run from the repository root:

```sh
python -m http.server 8000 --directory website
```

Rebuild the HTML and client-side search index from the pinned content snapshots:

```sh
python website/build.py
```

Motion patterns are original CSS/JS adaptations of the free Skiper UI Text Roll (skiper58), Progressive Blur (skiper41) and Text Scroll (skiper31) components, with attribution in the footer. The uploaded logo PNG is preserved unchanged. Examples show expected native output rather than a browser compiler. Preview artifacts remain unsigned and experimental.
