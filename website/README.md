# Rivet website

Static 14-page editorial reference and interactive language showcase with Rivet's original RGB wordmark. The homepage adapts the visual structure of the Arc Profiles page: dark centered hero, three illustrated setup steps, sticky chapter selector, paired product demos and persistent download action. All code previews are original Rivet examples with expected native results, not a browser compiler.

The historical core content corresponds to Rivet Alpha 10 at commit `2944fa4bbd4fb1161b5044ccaa72cee33374f690`. Current onboarding, downloads and project guide pin published unsigned Alpha 30 source `e85a75a8b1bb28caad6aa008f7d510d25ae8e6a6`, CI run 53130129550 (350 tests per platform). Durable GitHub prerelease v1.2.0a30 assets include four platform archives, the universal Python wheel, SHA256SUMS and RELEASE-MANIFEST.json. Release-validation run 53133222609 verified the publication. These are unsigned files, not installers. The site retains its owner-private audience; the GitHub prerelease is public. Benchmark tables are explicitly attributed to Alpha 10/25/27 and not evidence of general performance superiority. No stable release is claimed.

Run from the repository root:

```sh
python website/build.py
python -m http.server 8000 --directory website
```

Motion patterns retain the original site’s CSS/JS adaptations of Skiper UI Text Roll, Progressive Blur and Text Scroll (footer attribution). The supplied logo PNG remains unchanged; source and docs search are local, and no code or personal data is sent to a server.
