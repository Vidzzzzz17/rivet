# Rivet website

Static 14-page editorial reference and interactive language showcase with Rivet's original RGB wordmark. The homepage adapts the visual structure of the Arc Profiles page: dark centered hero, three illustrated setup steps, sticky chapter selector, paired product demos and persistent download action. All code previews are original Rivet examples with expected native results, not a browser compiler.

The historical core content corresponds to Rivet Alpha 10 at commit `2944fa4bbd4fb1161b5044ccaa72cee33374f690`. Current onboarding, downloads and project guide pin verified Alpha 28 source `9927d52ef462115a386c02bb590fdfb1a810c6c5`, main CI run 53124288956 (324 tests per platform). Optional unsigned GitHub CI ZIPs require sign-in and expire January 15, 2027; the source remains durable. Benchmark tables are explicitly attributed to Alpha 10/25/27 and not evidence of general performance superiority. No stable release is claimed.

Run from the repository root:

```sh
python website/build.py
python -m http.server 8000 --directory website
```

Motion patterns retain the original site’s CSS/JS adaptations of Skiper UI Text Roll, Progressive Blur and Text Scroll (footer attribution). The supplied logo PNG remains unchanged; source and docs search are local, and no code or personal data is sent to a server.
