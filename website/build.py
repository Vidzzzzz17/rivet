"""Build the static Rivet reference site from its versioned local docs snapshot."""
from pathlib import Path
import html
import json
import re

ROOT=Path(__file__).resolve().parent
DIST=ROOT
SNAPSHOT="2944fa4bbd4fb1161b5044ccaa72cee33374f690"
GITHUB="https://github.com/Vidzzzzz17/rivet"
CI10=GITHUB+"/actions/runs/52943541719"
SOURCE11="a6a980cf7e64cf3591c1bd5e5de33ab242e3800f"
CI11=GITHUB+"/actions/runs/52954044331"
VERIFIED={
 "version":"1.2.0a25",
 "source":"e2377ade9ae325dd4d0aea8de8a2311f43477cea",
 "run":53114642012,
 "pr_run":53114407270,
 "tests":293,
 "expiry":"January 15, 2027",
 "artifacts":[("Windows","rivet-native-preview-windows-latest-py3.12",18391108887),("Linux","rivet-native-preview-ubuntu-latest-py3.12",18391292488),("macOS","rivet-native-preview-macos-latest-py3.12",18390688796),("Linux · Python 3.9","rivet-native-preview-ubuntu-22.04-py3.9",18392325263)],
}
SOURCE25=VERIFIED["source"]
CI=GITHUB+"/actions/runs/"+str(VERIFIED["run"])
CLONE25="git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\ngit checkout "+SOURCE25+"\npython -m rivet --version"

CLONE11="git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\ngit checkout "+SOURCE11+"\npython -m rivet --version"
PAGES=[
 ("index.html","Home","The Rivet language"),
 ("learn.html","Get started","Install from source and write a first program"),
 ("language.html","Language","The checked native language reference"),
 ("types.html","Types & generics","Enums, payload variants and specialization"),
 ("memory.html","Memory","Ownership, borrowing and UTF-8"),
 ("runtime.html","Runtime","Recursion, integer widths, threads and dynamic memory"),
 ("architecture.html","Architecture","From a .rvt file to a native executable"),
 ("examples.html","Examples","Real, runnable programs and expected output"),
 ("tooling.html","Tooling","Project locks, CLI and language server"),
 ("verification.html","Verification","Contracts and limited affine proof certificates"),
 ("benchmarks.html","Benchmarks","Measured native performance and methodology"),
 ("downloads.html","Downloads","Verified Alpha 25 source and unsigned CI previews"),
 ("roadmap.html","Roadmap","Implemented work and remaining milestones"),
 ("projects.html","Project quickstart","Create and build a locked multi-file native project"),
]
DOC_PAGE={
 "native.md":"language.html","native-generics.md":"types.html","native-enums.md":"types.html",
 "native-borrows.md":"memory.html","native-heap.md":"memory.html","native-strings.md":"memory.html",
 "native-runtime.md":"runtime.html","native-projects.md":"tooling.html","language-server.md":"tooling.html",
 "proof-certificates.md":"verification.html","roadmap.md":"roadmap.html",
 "native-types.md":"language.html","native-modules.md":"tooling.html","native-os.md":"runtime.html"
}
SEARCH=[]
SLUGS=set()
def esc(a):return html.escape(str(a),quote=True)
def slug(s):
 return re.sub(r"[^a-z0-9]+","-",s.lower()).strip("-") or "section"
def url_for(url):
 if url.startswith(("https://","http://","#")):return url
 base=url.partition("#")[0]
 if base in DOC_PAGE:return DOC_PAGE[base]
 if base.endswith(".md"):return GITHUB+"/blob/"+SNAPSHOT+"/docs/"+base
 return GITHUB+"/tree/"+SNAPSHOT+"/"+base.lstrip("./")
def inline(s):
 pieces=re.split(r'(`[^`]+`|\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*)',s)
 out=[]
 for x in pieces:
  if x.startswith("`") and x.endswith("`"):
   out.append("<code>"+esc(x[1:-1])+"</code>")
  elif x.startswith("[") and "](" in x and x.endswith(")"):
   label,href=x[1:-1].split("](",1);out.append(f'<a href="{esc(url_for(href))}">{esc(label)}</a>')
  elif x.startswith("**") and x.endswith("**"):
   out.append("<strong>"+esc(x[2:-2])+"</strong>")
  else:out.append(esc(x))
 return "".join(out)
def codeblock(text,lang="rivet",label=None):
 return f'<div class="code-block"><div class="code-toolbar"><span>{esc(label or (lang if lang else "code"))}</span><button class="copy" data-copy type="button" aria-label="Copy code"><span class="copy-text">Copy</span><svg viewBox="0 0 20 20" aria-hidden="true"><rect x="7" y="6" width="10" height="12" rx="2"/><path d="M13 6V4a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg></button></div><pre><code data-language="{esc(lang)}">{esc(text.rstrip())}</code></pre></div>'
def heading(page,title,level=2,prefix=""):
 ident=slug(prefix+"-"+title if prefix else title)
 while (page,ident) in SLUGS:ident+="-2"
 SLUGS.add((page,ident))
 SEARCH.append({"title":title,"page":page,"url":page+"#"+ident,"detail":"Rivet reference"})
 return f'<h{level} id="{ident}">{inline(title)}</h{level}>'
def md(name,page):
 raw=(ROOT/"content/docs"/name).read_text(encoding="utf-8");lines=raw.splitlines()
 out=[];i=0;paragraph=[];toc=[];prefix=name.rsplit(".",1)[0]
 def flush():
  if paragraph:out.append("<p>"+inline(" ".join(paragraph))+"</p>");paragraph.clear()
 while i<len(lines):
  line=lines[i];trim=line.strip()
  if trim.startswith(("```","~~~")):
   flush();fence=trim[:3];lang=trim[3:].strip();buf=[];i+=1
   while i<len(lines) and not lines[i].strip().startswith(fence):
    buf.append(lines[i]);i+=1
   out.append(codeblock("\n".join(buf),lang or "text"));i+=1;continue
  hm=re.fullmatch(r"(#{1,4})\s+(.+)",trim)
  if hm:
   flush();title=hm[2];lev=min(4,len(hm[1])+1)
   out.append(heading(page,title,lev,prefix));toc.append((SEARCH[-1]["url"].split("#")[1],title,lev));i+=1;continue
  if trim.startswith("|") and i+1<len(lines) and re.fullmatch(r"[|:\-\s]+",lines[i+1].strip()):
   flush();heads=[x.strip() for x in trim.strip("|").split("|")];i+=2;rows=[]
   while i<len(lines) and lines[i].strip().startswith("|"):
    rows.append([x.strip() for x in lines[i].strip().strip("|").split("|")]);i+=1
   out.append('<div class="table-wrap"><table><thead><tr>'+"".join("<th>"+inline(x)+"</th>" for x in heads)+"</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+inline(x)+"</td>" for x in row)+"</tr>" for row in rows)+"</tbody></table></div>");continue
  if re.match(r"^[-*] ",trim) or re.match(r"^\d+\. ",trim):
   flush();ordered=bool(re.match(r"^\d+\. ",trim));tag="ol" if ordered else "ul";buf=[]
   while i<len(lines):
    st=lines[i].strip();match=re.match(r"^(?:[-*]|\d+\.) (.+)",st)
    if not match:break
    item=match[1];i+=1
    while i<len(lines) and lines[i].startswith("  ") and not re.match(r"^(?:[-*]|\d+\.) ",lines[i].strip()) and not lines[i].strip().startswith(("```","~~~","|")):
     item+=" "+lines[i].strip();i+=1
    buf.append("<li>"+inline(item)+"</li>")
   out.append("<"+tag+">"+"".join(buf)+"</"+tag+">");continue
  if not trim:flush();i+=1;continue
  if trim in ("---","***"):flush();out.append("<hr>");i+=1;continue
  if trim.startswith(">"):
   flush();out.append("<blockquote>"+inline(trim.lstrip("> "))+"</blockquote>");i+=1;continue
  paragraph.append(trim);i+=1
 flush()
 out.append(f'<p class="source-note">Source: <a href="{GITHUB}/blob/{SNAPSHOT}/docs/{esc(name)}">{esc(name)}</a> · native Alpha 10 snapshot.</p>')
 return "".join(out),toc
def navlink(path,label,current):
 return f'<a class="roll{" active" if path==current else ""}" href="{path}" aria-label="{esc(label)}"{ " aria-current=\"page\"" if path==current else ""}>{esc(label)}</a>'
def header(current):
 return f'''<header class="site-header"><div class="nav-shell"><a class="brand" href="index.html" aria-label="Rivet home"><img src="assets/rivet-logo.png" width="1392" height="685" alt="Rivet"></a><nav class="top-nav" aria-label="Primary navigation">{''.join(navlink(a,b,current) for a,b in [("learn.html","Learn"),("language.html","Language"),("tooling.html","Tooling"),("verification.html","Research"),("benchmarks.html","Benchmarks")])}</nav><div class="header-end"><button class="search-button" type="button" data-search aria-label="Search Rivet documentation"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5"/><path d="m13 13 4 4"/></svg><span>Search</span><kbd>Ctrl K</kbd></button><a class="button dark header-download" href="downloads.html">Download</a><details class="mobile-nav"><summary aria-label="Open navigation">Menu</summary><div>{''.join(f'<a href="{p}">{l}</a>' for p,l,_ in PAGES)}</div></details></div></div><div class="progressive"></div></header>'''
def footer():
 return f'''<footer class="site-footer"><div class="footer-main"><a class="footer-brand" href="index.html"><img src="assets/rivet-logo.png" width="1392" height="685" alt="Rivet"><span>Substrate · Vidit Sharma</span></a><div class="footer-column"><strong>Language</strong><a href="learn.html">Getting started</a><a href="types.html">Types and generics</a><a href="memory.html">Memory</a><a href="examples.html">Examples</a></div><div class="footer-column"><strong>Project</strong><a href="architecture.html">Architecture</a><a href="verification.html">Verification</a><a href="benchmarks.html">Benchmarks</a><a href="roadmap.html">Roadmap</a></div><div class="footer-column"><strong>Resources</strong><a href="downloads.html">Downloads</a><a href="{GITHUB}">GitHub</a><a href="{CI}">Alpha 25 CI and artifacts</a><a href="tooling.html">Tooling</a><a href="projects.html">Project quickstart</a></div></div><div class="footer-bottom"><span>Rivet 1.2 · Experimental language</span><span>Motion adapted from <a href="https://www.skiper-ui.com/v1/skiper58">Skiper UI Text Roll</a>, <a href="https://www.skiper-ui.com/v1/skiper41">Progressive Blur</a> and <a href="https://skiper-ui.com/v1/skiper31">Text Scroll</a>.</span></div></footer><dialog id="search-dialog"><form method="dialog" class="search-head"><span>Search the reference</span><button value="cancel" aria-label="Close search">Esc</button></form><label class="visually-hidden" for="search-input">Search pages and sections</label><input id="search-input" placeholder="Search memory, contracts, build…" autocomplete="off"><div id="search-results" aria-live="polite"></div></dialog><div id="toast" role="status" aria-live="polite" hidden></div>'''
def shell(page,title,body):
 return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="theme-color" content="#f8f8f8"><meta name="description" content="{esc(title)} — Rivet programming language, experimental native systems compiler and reference."><title>{esc(title)} · Rivet</title><link rel="icon" href="assets/rivet-logo.png"><link rel="stylesheet" href="style.css"><script src="search-index.js" defer></script><script src="site.js" defer></script></head><body><a class="skip" href="#main">Skip to content</a>{header(page)}{body}{footer()}</body></html>'''
def sidebar(current):
 groups=[("Start",["learn.html","projects.html","downloads.html"]),("Language",["language.html","types.html","memory.html","runtime.html","examples.html"]),("Development",["architecture.html","tooling.html","verification.html","benchmarks.html","roadmap.html"])]
 items={p:l for p,l,_ in PAGES}
 content="".join(f'<div class="sidebar-group"><span>{name}</span>'+''.join(f'<a href="{p}"{ " aria-current=\"page\"" if p==current else ""}>{items[p]}</a>' for p in pages)+"</div>" for name,pages in groups)
 return f'<aside class="sidebar"><nav aria-label="Reference navigation">{content}</nav></aside><details class="mobile-sidebar"><summary>Reference navigation</summary><nav>{content}</nav></details>'
def document(page,title,description,content,toc=None,version="Alpha 10"):
 toc=toc or []
 SEARCH.append({"title":title,"page":page,"url":page,"detail":description})
 toc_html='<aside class="toc"><span>On this page</span>'+''.join(f'<a href="#{esc(i)}">{esc(t)}</a>' for i,t,l in toc if l<=3)+'</aside>' if toc else ""
 body=f'''<main id="main" class="doc-main"><div class="doc-ambient" aria-hidden="true"></div><div class="doc-layout">{sidebar(page)}<article class="article"><div class="page-kicker">Rivet reference / {esc(version)}</div><h1>{esc(title)}</h1><p class="lede">{esc(description)}</p><div class="doc-rule"></div>{f'<p class="snapshot-note">Historical reference snapshot · <a href="downloads.html">Verified Alpha 25 source and build</a> · <a href="{GITHUB}/blob/{SOURCE25}/docs/release-readiness.md">Current readiness audit</a></p>' if version=="Alpha 10" else ""}{content}<div class="doc-end"><span>Versioned reference: 1.2 {esc(version.lower())}</span><a href="{GITHUB}/tree/{SNAPSHOT if version=="Alpha 10" else SOURCE11 if version=="Alpha 11" else SOURCE25}/docs">Read the source documentation</a></div></article>{toc_html}</div></main>'''
 (DIST/page).write_text(shell(page,title,body),encoding="utf-8")
def block(title,page,body):
 return heading(page,title)+body
def builtin(page,title,desc,docs,preamble=""):
 content=preamble;toc=[]
 for name in docs:
  a,b=md(name,page);content+=a;toc.extend(b)
 document(page,title,desc,content,toc)
def home():
 page="index.html"
 square="fn square[T](x: T): T\n    return x * x\nend\n\nlet number: i64 = 12\nsay square[i64](number)"
 cards=[
  ("Write","Small programs, real executables","Write a concrete generic function in Rivet, then build it through the checked native backend. The result runs without a Python interpreter.","examples.html","Explore examples","square.rvt",square,"144"),
  ("Memory","Ownership you can read","Explicit moves and bounded indexing make resource ownership visible. This example uses a checked heap buffer; the full current ownership model is documented in the source.","memory.html","Read the memory guide","memory.rvt","let data = buffer(4)\ndata[0] = u8(42)\nsay data[0]","42"),
  ("Contracts","Make assumptions explicit","Preconditions and postconditions are checked during native execution. Static analysis and affine certificates cover a deliberately limited domain.","verification.html","Understand the checks","contracts.rvt","fn double(x: i64): i64\n    requires x >= 0\n    ensures result == x * 2\n    return x * 2\nend\nsay double(21)","42"),
  ("Numerics","Checked binary64, natively","Use finite binary64 values and scientific literals. Explicit conversions and checked operations preserve the intended safety boundary.","downloads.html","Get Alpha 25","numerics.rvt","let distance: f64 = 12.5\nlet time: f64 = 2.0\nsay distance / time","6.25"),
  ("Collections","Own growable collections","Vec values have typed elements; checked mutation operates through explicit exclusive borrows.","memory.html","Explore memory","vector.rvt","let data: Vec[i64] = vec()\npush(&mut data, 12)\npush(&mut data, 30)\nsay data[0] + data[1]","42"),
  ("Tools","Take it into a project","Create a locked offline native starter; inspect it and compile with a locally installed C toolchain. The project guide documents the pinned project workflow.","projects.html","Open the project guide","Terminal","python -m rivet.project --root hello-project init --template hello\npython -m rivet.project --root hello-project status","Inspect the lock"),
 ]
 tabs="".join(f'<button type="button" role="tab" id="showcase-tab-{i}" aria-controls="showcase-panel-{i}" aria-selected="{str(i==0).lower()}" tabindex="{0 if i==0 else -1}" data-showcase="{i}">{esc(label)}</button>' for i,(label,*_) in enumerate(cards))
 panels="".join(f'<div role="tabpanel" id="showcase-panel-{i}" aria-labelledby="showcase-tab-{i}" data-showcase-panel="{i}"'+(' hidden' if i else '')+f'><div class="showcase-card showcase-theme-{i}"><div class="showcase-copy"><span class="section-label">{esc(label)}</span><h3>{esc(title)}</h3><p>{esc(desc)}</p><a class="button outline" href="{link}">{esc(cta)}</a></div><div class="showcase-window">{codeblock(code,"shell" if label=="Tools" else "rivet",filename)}<div class="terminal-output"><span>{"Workflow" if label=="Tools" else "Expected output"}</span><code>{esc(output)}</code></div></div></div></div>' for i,(label,title,desc,link,cta,filename,code,output) in enumerate(cards))
 body=f"""<main id="main" class="editorial-home">
 <section class="intro-hero"><div class="aurora-layer" aria-hidden="true"><i></i><i></i><i></i><i></i></div><div class="intro-content motion-reveal"><img class="intro-mark" src="assets/rivet-logo.png" width="1392" height="685" alt="Rivet"><p class="intro-kicker">A systems language in development</p><h1>Native code.<br>Explicit contracts.</h1><p class="intro-lede">Rivet is a programming language by Vidit Sharma, built for readable source, checked operations and native executables.</p><div class="intro-actions"><a class="button dark" href="learn.html">Get started</a><a class="button outline" href="{GITHUB}">Read the source</a></div><p class="intro-note">Experimental alpha · Windows, Linux and macOS · No stable release claimed</p></div><div class="hero-workbench motion-reveal"><div class="workbench-frame"><div class="workbench-top"><div class="frame-dots" aria-hidden="true"><i></i><i></i><i></i></div><span>hello.rvt</span><span class="frame-status">Native example</span></div><div class="workbench-body"><aside class="workbench-files"><div class="workbench-label">Rivet project</div><div class="workbench-file active-file"><span aria-hidden="true">◇</span> hello.rvt</div><div class="workbench-file"><span aria-hidden="true">▤</span> rivet.toml</div><div class="workbench-file"><span aria-hidden="true">▤</span> rivet.lock</div><div class="workbench-label bottom-label">Source to machine code</div></aside><div class="workbench-editor">{codeblock(square,"rivet","hello.rvt")}<div class="workbench-terminal"><span>Expected output</span><code>144</code><small>Compiled by Rivet’s checked native backend</small></div></div></div></div><div class="workbench-caption"><span>Write in Rivet. Build for your machine.</span><a href="examples.html">See runnable examples</a></div></div><div class="intro-proof"><span>Rivet <code>.rvt</code></span><span>Checked C11 backend</span><span>Native executables</span></div></section>
 <section class="journey-section" id="getting-started"><div class="section-heading motion-reveal"><span class="section-label">Your first program</span><h2>From source to executable.</h2><p>Three steps to build the verified Alpha 25 compiler.</p></div><div class="journey-grid">
 <article class="journey-card"><div class="journey-content"><div class="step-index">1</div><h3>Get the compiler.</h3><p>Clone the pinned source and check your local Python and C toolchain.</p><a class="text-link" href="downloads.html">Source and downloads</a></div><div class="journey-demo">{codeblock("git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\ngit checkout "+SOURCE25[:12],"shell","Terminal")}</div></article>
 <article class="journey-card"><div class="journey-content"><div class="step-index">2</div><h3>Write a Rivet file.</h3><p>The native subset is typed and uses familiar, readable constructs.</p><a class="text-link" href="language.html">Language reference</a></div><div class="journey-demo">{codeblock("let number: i64 = 12\nsay number * number","rivet","hello.rvt")}</div></article>
 <article class="journey-card"><div class="journey-content"><div class="step-index">3</div><h3>Build and run.</h3><p>Check a source file and compile for your own machine.</p><a class="text-link" href="learn.html">Platform instructions</a></div><div class="journey-demo">{codeblock("python -m rivet native-check hello.rvt\npython -m rivet build hello.rvt -o hello","shell","Terminal")}</div></article>
 </div></section>
 <section class="showcase-section" id="language-tour"><div class="section-heading motion-reveal"><span class="section-label">Language tour</span><h2>Get to know Rivet.</h2><p>Explore working language concepts, one small example at a time.</p></div><div class="showcase-stage"><div class="showcase-tabs" role="tablist" aria-label="Language concepts">{tabs}</div><div class="showcase-panels">{panels}</div></div></section>
 <section class="reference-section"><div class="section-heading motion-reveal"><span class="section-label">Reference library</span><h2>Go as deep as you like.</h2><p>Browse the versioned reference. Each chapter explains its own verified scope; the latest development work is in the repository.</p></div><div class="reference-grid">{''.join(f'<a href="{p}"><strong>{esc(l)}</strong><span>{esc(d)}</span></a>' for p,l,d in PAGES if p not in ("index.html", "downloads.html"))}</div></section>
 <section class="evidence-banner"><div class="section-heading motion-reveal"><span class="section-label">Verified build · January 1, 2027</span><h2>Evidence before promises.</h2><p>The Alpha 25 development snapshot passed every platform job. Native checks, ownership tests and comparative benchmarks are part of the same record.</p></div><div class="evidence-metrics"><div><strong>{VERIFIED["tests"]}</strong><span>Tests per platform</span></div><div><strong>4 / 4</strong><span>CI jobs passed</span></div><div><strong>f64</strong><span>Checked binary64</span></div></div><div class="evidence-actions"><a class="button dark" href="downloads.html">Get verified source</a><a class="button outline" href="benchmarks.html">Compare measurements</a></div><p class="evidence-source">Experimental {VERIFIED["version"]} · <a href="{CI}">Inspect the exact build</a></p></section>
 <section class="faq-section"><div class="section-heading motion-reveal"><span class="section-label">Questions</span><h2>Good to know.</h2></div><div class="faq-list"><details><summary>Is Rivet ready for production?</summary><p>No. This is an experimental alpha; general lifetime inference, native types, the operating system runtime and tooling remain under development. Read the <a href="{GITHUB}/blob/main/docs/release-readiness.md">current audit</a>.</p></details><details><summary>Does the resulting executable need Python?</summary><p>Not for the native subset. Python runs the compiler, which emits checked C11 for a local GCC-compatible toolchain. The generated executable may require a platform C runtime.</p></details><details><summary>How do I find a specific reference?</summary><p>Use Search, or press Ctrl K (Command K on macOS). Every chapter remains accessible through the navigation.</p></details><details><summary>Which build should I use?</summary><p>The <a href="downloads.html">Downloads page</a> pins tested Alpha 25 source and unsigned CI previews. The source remains available after the preview ZIPs expire. No stable installer is claimed.</p></details></div></section>
 <section class="editorial-close"><div class="section-heading motion-reveal"><span class="section-label">Rivet · Substrate</span><h2>Make the first build.</h2><p>Start from a small, checked native program.</p></div><a class="button dark" href="learn.html">Start learning</a></section></main>"""
 (DIST/page).write_text(shell(page,"Native code. Explicit contracts.",body),encoding="utf-8")
def build():
 DIST.mkdir(exist_ok=True)
 home()
 p="learn.html"
 c=block("What you need",p,'<p>Python 3.9 or newer, Git, and an installed GCC-compatible C compiler. Confirm <code>python --version</code> and <code>gcc --version</code> or <code>clang --version</code>. Python builds the compiler; the resulting executable does not require Python or Rivet, though a platform C runtime may be needed.</p>')
 c+=block("Clone the canonical project",p,codeblock(CLONE25,"shell","Terminal")+'<p>No registry package is required. An editable install is optional: <code>python -m pip install -e .</code>.</p>')
 c+=block("Write your first .rvt program",p,codeblock("fn square[T](x: T): T\n    return x * x\nend\nsay square[i64](12)","rivet","hello.rvt")+'<p>Save the example as <code>hello.rvt</code> at the repository root. The native compiler checks the concrete i64 specialization and emits a platform executable.</p>')
 c+=block("Compile and run",p,'<div class="os-switch"><div role="tablist" aria-label="Platform"><button role="tab" aria-selected="true" data-platform="windows">Windows</button><button role="tab" aria-selected="false" data-platform="unix">Linux / macOS</button></div><div data-platform-panel="windows">'+codeblock("python -m rivet native-check hello.rvt\npython -m rivet build hello.rvt -o hello.exe\n.\\hello.exe","powershell","PowerShell")+'</div><div data-platform-panel="unix" hidden>'+codeblock("python -m rivet native-check hello.rvt\npython -m rivet build hello.rvt -o hello\n./hello","shell","Terminal")+'</div></div><p>The program prints <code>144</code>. The compiler refuses an existing output path; choose a fresh name.</p>')
 c+=block("Try both execution modes",p,'<p>The VM and interpreter implement the original dynamic language. The statically checked native subset uses <code>build</code>, <code>native-check</code>, and <code>emit-c</code>. Native-only features are not silently interpreted by the VM.</p>'+codeblock("python -m rivet run examples/hello.rvt\npython -m rivet emit-c examples/native.rvt","shell"))
 c+=block("Next steps",p,'<p>Try the <a href="projects.html">project quickstart</a>, or explore <a href="types.html">generic functions and enums</a>, <a href="memory.html">ownership and borrowing</a> and the <a href="examples.html">runnable example library</a>.</p>')
 document(p,"Get started","From an empty terminal to your first native Rivet executable.",c,version="Alpha 25")
 builtin("language.html","Language reference","The native language subset: syntax, type checking, contracts, control flow and limits.",["native.md"])
 builtin("types.html","Types and generics","Explicit type parameters, exhaustive tagged variants and bounded concrete specialization.",["native-generics.md","native-enums.md"])
 builtin("memory.html","Memory and text","Ownership transfers, call-scoped loans, static UTF-8 strings and checked binary operations.",["native-borrows.md","native-heap.md","native-strings.md"])
 builtin("runtime.html","Native runtime","Concrete recursion, checked integer widths, structured OS thread pairs and dynamic byte memory.",["native-runtime.md"])
 p="architecture.html";c=block("Two execution pipelines",p,'''<p>All Rivet source files start with the same lexer and parser. The selected mode determines which capabilities are available. A native program does not secretly fall back to the dynamic VM.</p><div class="pipeline"><div><span>Input</span><strong>.rvt source</strong></div><div><span>Front end</span><strong>Lexer / parser / AST</strong></div><div class="pipeline-split"><div><span>Dynamic mode</span><strong>Bytecode + VM</strong><p>Or AST interpreter</p></div><div><span>Native mode</span><strong>Modules + specialization + type checks</strong><p>C11 emission</p></div></div><div><span>Native toolchain</span><strong>GCC or Clang</strong></div><div><span>Output</span><strong>Platform executable</strong></div></div>''')
 c+=block("Front end",p,'<p>The lexer and recursive-descent parser produce an AST. Native annotations, payload variants and generic applications are parsed in the native mode. The dynamic mode retains its established language behavior, with optimizations and JSON bytecode.</p>')
 c+=block("Modules and specialization",p,'<p>The native project linker loads explicitly authorized, project-local modules, rejects cycles and path escape, and rewrites module-qualified symbols. Explicit generic functions specialize ahead of time into concrete functions. Each instance is checked again against concrete ownership and type rules.</p>')
 c+=block("Checked emission",p,'<p>Native output is portable C11 with checked arithmetic, bounds guards, contract checks and owned-buffer cleanup at lexical exits. Function signatures are collected before concrete definitions to allow forward calls and bounded recursion. Compiler-generated code can be inspected with <code>emit-c</code>.</p>'+codeblock("python -m rivet emit-c examples/systems/parallel.rvt","shell"))
 c+=block("Trust boundary",p,'<p>The installed C compiler and platform runtime are trusted. The certificate checker is a separate, narrow affine-IR verifier; there is no verified source-to-C or C-to-machine-code translation. The native execution process is not a sandbox.</p><p>Read the <a href="verification.html">verification chapter</a> for the precise proof boundary.</p>')
 document(p,"Compiler architecture","A real language front end with a dynamic execution path and a checked C11 native path.",c)
 p="examples.html";c='<p>These are source examples from the Alpha 10 repository. The displayed output is expected from compilation and execution, not a live browser interpreter.</p>'
 for file,label,expected in [
 ("examples/native.rvt","Checked arithmetic","45000\ntrue"),
 ("examples/systems/generics.rvt","Generic specialization","42\ntrue\n255\n12\ntrue\n7\n9\n9\n9\n11\n3"),
 ("examples/systems/parallel.rvt","Real structured thread pair","55\n210\n1\n0\n-32768\n4294967294\n-3"),
 ("examples/systems/payloads.rvt","Payload-carrying enum","42\n-1\n0\nnegative length"),
 ("examples/systems/dynamic_text.rvt","Resizable byte memory","true\nHello, दुनिया\n7\n0\n1"),
 ("examples/systems/copy_cli.rvt","Recoverable binary copy","Requires two path arguments. A successful copy prints 0 and exits 0."),
 ]:
  src=(ROOT/"content"/file).read_text(encoding="utf-8");c+=heading(p,label)+codeblock(src,"rivet",Path(file).name)+f'<div class="sample-output"><span>Expected output</span><pre>{esc(expected)}</pre></div><p><a href="{GITHUB}/blob/{SNAPSHOT}/{file}">Source fixture</a></p>'
 document(p,"Examples","Native code you can build and inspect on your own machine.",c)
 builtin("tooling.html","Developer tooling","Locked offline project builds, installed CLI commands and a local stdio language server.",["native-projects.md","language-server.md"],'<p>For the newer source-based starter workflow, see the <a href="projects.html">project quickstart</a>.</p><p>The compiler wheel exposes <code>rivet</code>, <code>rivet-project</code>, <code>rivet-lsp</code> and <code>rivet-proof</code>. Each can also be invoked through its Python module.</p>')
 builtin("verification.html","Verification","An exact explanation of what Rivet checks and what its independent certificate checker proves.",["proof-certificates.md"],'<div class="note"><strong>Important distinction.</strong> Runtime contracts, advisory static checking and machine-checkable explicit-IR certificates are different mechanisms. Rivet does not claim whole-compiler formal verification or a verified binary backend.</div>')
 p="benchmarks.html";c=block("Latest verified build",p,f'<div class="note"><strong>Alpha 25 · January 1, 2027.</strong> All four Windows, Linux and macOS CI jobs passed {VERIFIED["tests"]} tests each in the <a href="{CI}">post-merge build</a>. Timing measurements below are from Ubuntu only, with equivalent outputs verified before accepting samples.</div>')
 c+=block("Checked binary64 recurrence",p,f'<p>Five million iterations, median of five fresh-process runs. Both the pull-request and post-merge runs reproduced the same binary64 checksum <code>0x1.f0a2684aa1a54p+9</code>. The performance ordering changed between runs; the measurements are comparable, not a general language ranking.</p><div class="table-wrap"><table><thead><tr><th>Implementation</th><th>PR (ms)</th><th>Main (ms)</th></tr></thead><tbody><tr><td>Rivet O3</td><td>7.12</td><td>8.60</td></tr><tr><td>C O2</td><td>7.12</td><td>8.62</td></tr><tr><td>Rust O2</td><td>7.28</td><td>8.38</td></tr></tbody></table></div><p class="source-note">Inspect <a href="{GITHUB}/actions/runs/{VERIFIED["pr_run"]}">PR run</a> and <a href="{CI}">main run</a>. Clang 21.1.8 and rustc 1.100.1. Wall time includes process startup.</p>')
 c+=block("Other workload families",p,'<p>These additional post-merge Ubuntu measurements are not portable speed guarantees.</p><div class="table-wrap"><table><thead><tr><th>Workload</th><th>Rivet</th><th>C</th><th>Rust</th></tr></thead><tbody><tr><td>Bounded narrow-element bulk reduction</td><td>4.72 ms</td><td>4.58 ms</td><td>4.71 ms</td></tr><tr><td>Checked integer recurrence (O3)</td><td>26.40 ms</td><td>22.65 ms</td><td>22.19 ms</td></tr></tbody></table></div><p>Bulk reduction improved over the equivalent Rivet scalar path (22.33 ms). Projected mutation was 1.08 ms versus remove/restore at 0.91 ms. Results vary; see the original CI logs and harness for methodology.</p>')
 c+=block("Historical Alpha 10 checksum",p,'<p>The Alpha 10 Linux CI runner compiled each implementation with optimization level 2 and measured fresh-process wall time for the same bounded 1 MiB file-read and weighted checksum workload. All three implementations returned the same exact checksum: <code>17227626840</code>.</p><div class="benchmark"><div><strong>Rivet</strong><b>3.16 ms</b><i class="rgb-bar" style="--w:100%"></i></div><div><strong>C</strong><b>2.85 ms</b><i style="--w:90.2%"></i></div><div><strong>Rust</strong><b>2.95 ms</b><i style="--w:93.4%"></i></div></div><p class="source-note">Historical median of three process runs. Lower is better; elapsed time includes file I/O and process startup. <a href="'+CI10+'">Alpha 10 CI run</a>.</p>')
 c+=block("Reproduce the historical checksum",p,codeblock("python -m benchmarks.compare --size 1048576 --runs 5 --require-rust","shell","Local benchmark")+'<p>The harness validates the checksum before accepting timings. Use installed local tools and the exact source commit.</p>')
 c+=block("What the numbers do not prove",p,'<p>No individual process or numerical workload establishes general language superiority, whole-compiler correctness or Rust-level production readiness. Further profiling, compilation-speed measurements and independent benchmarks remain important.</p>')
 document(p,"Benchmarks","Verified current and historical performance, with matching outputs and clear limits.",c,version="Alpha 25")
 p="downloads.html";c=block("Get verified Alpha 25 source",p,f'<div class="verified-card"><div><p>Verified development snapshot</p><h2>{VERIFIED["version"]}</h2><span>{VERIFIED["tests"]} tests × 4 CI jobs passed · January 1, 2027</span></div><div><a class="button dark" href="{GITHUB}/tree/{SOURCE25}">Get tested source</a><a class="text-link" href="{CI}">Inspect build record</a></div></div><p>This is the durable build route. Install Python 3.9+, Git and a GCC-compatible C compiler such as Clang or GCC. Clone into a new folder and select the tested commit:</p>'+codeblock(CLONE25,"shell","Terminal")+'<p>Expected version: <code>1.2.0a25</code>. Then follow the <a href="projects.html">project quickstart</a> to create, check and build a two-file native project that prints 42.</p>')
 c+=block("Optional CI previews",p,f'<p>All four jobs of the <a href="{CI}">post-merge Alpha 25 build</a> passed. These optional CI downloads require GitHub sign-in and expire on {VERIFIED["expiry"]}. They are unsigned ZIP artifacts, not installers. Each contains a compiler wheel, native demos, a manifest and SHA-256 checksums; the C toolchain is not bundled.</p><div class="download-list">'+''.join(f'<a href="{CI}/artifacts/{artifact}"><div><strong>{name}</strong><span>{asset}</span></div><span>CI artifact</span></a>' for name,asset,artifact in VERIFIED["artifacts"])+'</div><p>After expiry or if you cannot sign in, use the pinned source above. GitHub Actions retention does not affect that source.</p>')
 c+=block("Try native numerics",p,codeblock("python -m rivet native-check examples/systems/numerics.rvt\npython -m rivet build examples/systems/numerics.rvt -o numerics.exe\n.\\numerics.exe","powershell","Windows · PowerShell")+'<p>On Linux/macOS use <code>-o numerics</code> then <code>./numerics</code>. Expected output: 3, 4.5, 20.25, -4, 0.125, true (one value per line).</p><p><a href="'+GITHUB+'/blob/'+SOURCE25+'/docs/native-numerics.md">Read checked binary64 semantics</a>.</p>')
 c+=block("Integrity and packaging",p,codeblock("python -m scripts.package_preview --output dist --offline","shell")+'<p>The package script requires installed build tools in offline mode. It creates a new output directory and records each file size and SHA-256. Compiler build tools remain necessary for creating new user programs; the compiled demos run without Python, although a platform C runtime may be needed. Native binaries are not claimed bit-identical across different C compilers.</p>')
 c+=block("Historical reference snapshots",p,f'<p>The core reference chapters are pinned <a href="{GITHUB}/tree/{SNAPSHOT}">Alpha 10</a> documentation. <a href="{CI10}">Alpha 10 CI</a> and <a href="{CI11}">Alpha 11 CI</a> remain historical evidence, not current preview downloads. The newer <a href="{GITHUB}/blob/{SOURCE25}/docs/release-readiness.md">release readiness audit</a> documents implemented features and remaining gates.</p>')
 document(p,"Download and build","Pinned Alpha 25 source, prerequisites and optional unsigned CI previews.",c,version="Alpha 25")
 builtin("roadmap.html","Roadmap","The implementation stages, acceptance gates and the work still ahead.",["roadmap.md"])

 p="projects.html"
 c='<div class="note"><strong>Alpha 25 source workflow.</strong> These commands build from the exact tested source. Use the pinned source from the <a href="downloads.html">Downloads page</a>; Alpha 10 does not support init, check, or status. Build with an installed GCC-compatible compiler; this page is a guide, not a browser compiler.</div>'
 c+=block("Start a native project",p,'<p>Clone the pinned Alpha 25 source, then choose a starter below. Each creates a new directory, a portable manifest, source files, a deterministic lock and a build ignore rule. Existing folders are never overwritten.</p>'+codeblock(CLONE25,"shell","Terminal")+'<p>Expected version: <code>1.2.0a25</code>.</p>')
 c+=heading(p,"Choose a starter")
 for template, title, description, source, second, output in [
  ("hello","Hello world","One source file. Compile your first native Rivet executable.",'say "Hello, Rivet!"',None,"Hello, Rivet!"),
  ("module","Two-file module","A real local import, a checked i64 function and a reproducible source lock.",'import "math.rvt" as math\nsay math.double(21)',"fn double(value: i64): i64\n    return value * 2\nend","42"),
 ]:
  root="hello-project" if template=="hello" else "module-project"
  cmd=f"python -m rivet.project --root {root} init --template {template}\npython -m rivet.project --root {root} check\npython -m rivet.project --root {root} status --json\npython -m rivet.project --root {root} build"
  c+=f'<details class="starter" {"open" if template=="hello" else ""}><summary><span><strong>{esc(title)}</strong><small>{esc(description)}</small></span><span class="starter-expand" aria-hidden="true">+</span></summary><div class="starter-content">'+codeblock(cmd,"shell","Create, inspect and build")+codeblock(source,"rivet","src/main.rvt")
  if second:c+=codeblock(second,"rivet","src/math.rvt")
  windows_cmd=codeblock(".\\"+root+"\\build\\"+root+".exe","powershell","Run")
  unix_cmd=codeblock("./"+root+"/build/"+root,"shell","Run")
  c+=f'<div class="starter-run"><div><span>Windows</span>{windows_cmd}</div><div><span>Linux / macOS</span>{unix_cmd}</div></div>'
  c+=f'<div class="sample-output"><span>Expected native program output</span><pre>{esc(output)}</pre></div></div></details>'
 c+=block("Inspect the lock without editing",p,codeblock("python -m rivet.project --root module-project status --json\npython -m rivet.project --root module-project check\npython -m rivet.project --root module-project verify","shell","Inspect and validate")+'<div class="pipeline"><div><span>missing</span><strong>No source lock</strong><p>Check source, then create a lock.</p></div><div><span>current</span><strong>Exact source bytes match</strong><p>Verify native semantics before build. Output presence is not binary integrity.</p></div><div><span>stale</span><strong>Source or compiler changed</strong><p>Review your edits; check, then explicitly refresh the lock.</p></div></div>')
 c+=block("Make and review a change",p,'<p>Edit <code>module-project/src/math.rvt</code> to return <code>value * 3</code>. <code>check</code> validates native semantics without changing any file. <code>status</code> will show a stale lock. The explicit refresh below records the reviewed source.</p>'+codeblock("python -m rivet.project --root module-project check\npython -m rivet.project --root module-project status\npython -m rivet.project --root module-project lock --update\npython -m rivet.project --root module-project verify","shell","Review and refresh")+'<p>Build refuses to overwrite your existing executable. Change the manifest output name and refresh the lock again, or intentionally remove the old output yourself before rebuilding. The changed program should print 63.</p>')
 c+=block("Read more",p,f'<p><a href="{GITHUB}/blob/{SOURCE25}/docs/native-projects.md">Project manifest and lock rules</a> · <a href="tooling.html">Language server and tooling</a> · <a href="language.html">Native syntax reference</a>.</p>')
 document(p,"Your first project","Create a real native executable with Rivet’s offline, manifest-driven workflow.",c,version="Alpha 25")

 for p,t,d in PAGES:SEARCH.append({"title":t,"page":p,"url":p,"detail":d})
 (DIST/"search-index.js").write_text("window.RIVET_INDEX="+json.dumps(SEARCH,ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf-8")
 print(f"Built {len(PAGES)} pages and {len(SEARCH)} searchable entries")
if __name__=="__main__":build()
