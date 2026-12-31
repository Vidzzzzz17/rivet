# Rivet website

Editorial static site with 14 pages, 95 indexed documentation entries and the original RGB wordmark. The core content snapshot corresponds to Rivet 1.2 alpha 10 at commit `2944fa4bbd4fb1161b5044ccaa72cee33374f690`. The Project quickstart and Downloads page use pinned Alpha 11 source at commit `a6a980cf7e64cf3591c1bd5e5de33ab242e3800f` and its verified post-merge CI run 52954044331. Optional unsigned CI ZIPs require sign-in and expire January 14, 2027; the source remains the durable route. Alpha 10 measurements remain historical. No runtime framework, keys, network search or analytics.

Run from the repository root:

```sh
python -m http.server 8000 --directory website
```

Rebuild the HTML and client-side search index from the pinned content snapshots:

```sh
python website/build.py
```

Motion patterns are original CSS/JS adaptations of the free Skiper UI Text Roll (skiper58), Progressive Blur (skiper41) and Text Scroll (skiper31) components, with attribution in the footer. The uploaded logo PNG is preserved unchanged. Examples show expected native output rather than a browser compiler. Preview artifacts remain unsigned and experimental.
