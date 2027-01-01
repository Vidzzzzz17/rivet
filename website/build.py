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
CURRENT={
 "version":"1.2.0a30",
 "source":"e85a75a8b1bb28caad6aa008f7d510d25ae8e6a6",
 "run":53130129550,
 "release_run":53133222609,
 "tests":350,
 "tag":"v1.2.0a30",
 "assets":[
   ("Windows · AMD64 (x86_64)","rivet-1.2.0a30-windows-latest-py3.12.zip",1208803),
   ("Linux · x86_64 · Ubuntu latest","rivet-1.2.0a30-ubuntu-latest-py3.12.zip",185434),
   ("Linux · x86_64 · Ubuntu 22.04","rivet-1.2.0a30-ubuntu-22.04-py3.9.zip",185407),
   ("macOS · Apple silicon (arm64)","rivet-1.2.0a30-macos-latest-py3.12.zip",168867),
   ("Compiler wheel · Python ≥3.9","rivet_lang-1.2.0a30-py3-none-any.whl",136384),
 ]
}
CURRENT_CI=GITHUB+"/actions/runs/"+str(CURRENT["run"])
RELEASE_CI=GITHUB+"/actions/runs/"+str(CURRENT["release_run"])
RELEASE=GITHUB+"/releases/tag/"+CURRENT["tag"]
RELEASE_ASSET=GITHUB+"/releases/download/"+CURRENT["tag"]+"/"
CLONE_CURRENT="git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\ngit checkout "+CURRENT["source"]+"\npython -m rivet --version"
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
 ("downloads.html","Downloads","Published Alpha 30 source and unsigned release downloads"),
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
 return f'''<footer class="site-footer"><div class="footer-main"><a class="footer-brand" href="index.html"><img src="assets/rivet-logo.png" width="1392" height="685" alt="Rivet"><span>Substrate · Vidit Sharma</span></a><div class="footer-column"><strong>Language</strong><a href="learn.html">Getting started</a><a href="types.html">Types and generics</a><a href="memory.html">Memory</a><a href="examples.html">Examples</a></div><div class="footer-column"><strong>Project</strong><a href="architecture.html">Architecture</a><a href="verification.html">Verification</a><a href="benchmarks.html">Benchmarks</a><a href="roadmap.html">Roadmap</a></div><div class="footer-column"><strong>Resources</strong><a href="downloads.html">Downloads</a><a href="{GITHUB}">GitHub</a><a href="{CURRENT_CI}">Alpha 30 CI evidence</a><a href="tooling.html">Tooling</a><a href="projects.html">Project quickstart</a></div></div><div class="footer-bottom"><span>Rivet 1.2 · Experimental language</span><span>Motion adapted from <a href="https://www.skiper-ui.com/v1/skiper58">Skiper UI Text Roll</a>, <a href="https://www.skiper-ui.com/v1/skiper41">Progressive Blur</a> and <a href="https://skiper-ui.com/v1/skiper31">Text Scroll</a>.</span></div></footer><dialog id="search-dialog"><form method="dialog" class="search-head"><span>Search the reference</span><button value="cancel" aria-label="Close search">Esc</button></form><label class="visually-hidden" for="search-input">Search pages and sections</label><input id="search-input" placeholder="Search memory, contracts, build…" autocomplete="off"><div id="search-results" aria-live="polite"></div></dialog><div id="toast" role="status" aria-live="polite" hidden></div>'''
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
 body=f'''<main id="main" class="doc-main"><div class="doc-ambient" aria-hidden="true"></div><div class="doc-layout">{sidebar(page)}<article class="article"><div class="page-kicker">Rivet reference / {esc(version)}</div><h1>{esc(title)}</h1><p class="lede">{esc(description)}</p><div class="doc-rule"></div>{f'<p class="snapshot-note">Historical reference snapshot · <a href="downloads.html">Published Alpha 30 release and source</a> · <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/release-readiness.md">Release-snapshot readiness audit</a></p>' if version=="Alpha 10" else ""}{content}<div class="doc-end"><span>Versioned reference: 1.2 {esc(version.lower())}</span><a href="{GITHUB}/tree/{SNAPSHOT if version=="Alpha 10" else SOURCE11 if version=="Alpha 11" else CURRENT["source"] if version=="Alpha 30" else SOURCE25}/docs">Read the source documentation</a></div></article>{toc_html}</div></main>'''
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
 square="fn square[T](x: T): T\n    return x * x\nend\n\nsay square[i64](12)"
 quick="let number: i64 = 12\nsay number * number"
 geometry="let distance = f64_hypot(3.0, 4.0)\nsay distance\nsay f64_sqrt(81.0)"
 memory="let data = buffer(4)\ndata[0] = u8(42)\nlet window = view(&data, 0, 2)\nsay i64(window[0])"
 contract="fn double(x: i64): i64\n    requires x >= 0\n    ensures result == x * 2\n    return x * 2\nend\nsay double(21)"
 collection="let scores: Vec[i64] = vec()\npush(&mut scores, 12)\npush(&mut scores, 30)\nsay scores[0] + scores[1]"
 server='fn echo(request:&bytes, reply:&mut bytes):bool\n    append_bytes(&mut reply, &request)\n    return true\nend\nlet host = bytes_from("127.0.0.1")\nsay tcp_serve(&host, 12345, echo, 1, 65536, 65536, 5000) == ServerStatus.Ok'
 client='let host = bytes_from("127.0.0.1")\nlet request = bytes_from("hello")\nlet reply = buffer(0)\nsay tcp_exchange(&host, 12345, &request, &mut reply, 65536, 5000) == NetStatus.Ok\nsay_utf8(&reply)'
 shell_cmd="python -m rivet native-check hello.rvt\npython -m rivet build hello.rvt -o hello"
 def dots():return '<span class="mini-dots" aria-hidden="true"><i></i><i></i><i></i></span>'
 def frame(name,code,out,side="",lang="rivet",extra=""):
  return f'<div class="arc-window"><div class="mini-title">{dots()}<span>{esc(name)}</span>{extra}</div><div class="mini-body">{side}<div class="mini-editor">{codeblock(code,lang,name)}<div class="mini-output"><span>{"Expected native output" if lang=="rivet" else "Build result"}</span><code>{esc(out)}</code></div></div></div></div>'
 def side(name,items):
  return f'<aside class="mini-sidebar"><strong>{esc(name)}</strong>'+''.join(f'<span class="mini-file{" selected-file" if i==0 else ""}"><span aria-hidden="true">◇</span>{esc(item)}</span>' for i,item in enumerate(items))+'</aside>'
 def split(group,labels):
  return f'<div class="arc-segment" role="group" aria-label="{esc(group)}">'+''.join(f'<button type="button" data-profile="{i}" aria-pressed="{str(i==0).lower()}">{esc(label)}</button>' for i,label in enumerate(labels))+'</div>'
 def panel(i,body):return f'<div data-profile-panel="{i}"'+(' hidden' if i else '')+'>'+body+'</div>'
 def card(ident,visual,title,desc,link,label,controls="",wide=False):
  SEARCH.append({"title":title,"page":page,"url":page+"#"+ident,"detail":label+" · "+desc})
  return f'<article class="arc-feature{" feature-wide" if wide else ""}" id="{ident}" data-chapter><div class="arc-visual theme-{ident}">{visual}</div><h3>{esc(title)}</h3>{controls}<p>{esc(desc)}</p><a class="arc-text-link" href="{esc(link)}">{esc(label)}</a></article>'
 profile_side=side("Project",["square.rvt","rivet.toml","rivet.lock"])
 simple_side=side("Project",["hello.rvt","rivet.toml","rivet.lock"])
 profiles=panel(0,frame("square.rvt",square,"144",profile_side))+panel(1,frame("hello.rvt",quick,"144",simple_side))
 themes=frame("geometry.rvt",geometry,"5 · 9",side("Math",["geometry.rvt","vectors.rvt","tests.rvt"]))
 themes+='<div class="theme-toolbar" role="group" aria-label="Preview colors">'+''.join(f'<button type="button" data-hue="{h}" aria-label="{label}" aria-pressed="{str(i==0).lower()}" style="--swatch:hsl({h} 62% 69%)"></button>' for i,(h,label) in enumerate([(330,"Rose"),(146,"Mint"),(211,"Blue"),(258,"Violet"),(41,"Amber"),(5,"Coral")]))+'</div><div class="theme-dial"><label for="theme-strength">Ambience</label><div class="theme-knob" aria-hidden="true"><i></i></div><input id="theme-strength" type="range" min="0" max="100" value="65"><output for="theme-strength">65%</output></div>'
 folderside='<aside class="mini-sidebar"><strong>Project</strong><details open><summary>▾ src</summary><span class="mini-file selected-file">◇ memory.rvt</span><details open><summary>▾ collections</summary><span class="mini-file">◇ vector.rvt</span></details></details><span class="mini-file">▤ rivet.toml</span></aside>'
 contracts=frame("contracts.rvt",contract,"42",side("Checks",["contracts.rvt","bounds.rvt","ownership.rvt"]),extra='<button class="mini-icon" type="button" data-side-toggle aria-label="Toggle example sidebar" aria-expanded="true">▤</button>')
 vector=frame("vector.rvt",collection,"42",'<aside class="mini-sidebar"><strong>Favorites</strong><span class="mini-file selected-file" data-pin-row>◆ vector.rvt</span><span class="mini-file">◇ memory.rvt</span><span class="mini-file">▤ rivet.toml</span></aside>',extra='<button class="mini-icon" type="button" data-pin aria-label="Pin vector example" aria-pressed="true">◆</button>')
 net=panel(0,frame("server.rvt",server,"true after one client",side("Connection",["server.rvt","tcp_client.rvt","127.0.0.1"])))+panel(1,frame("client.rvt",client,"true · hello",side("Connection",["client.rvt","tcp_server.rvt","127.0.0.1"])))
 tooling=frame("Terminal",shell_cmd,"Executable: hello",side("Build",["hello.rvt","rivet.toml","rivet.lock"]),lang="shell",extra='<button class="mini-icon" data-peek type="button" aria-label="Preview project guide">◫</button>')+'<div class="peek-preview"><b>Project quickstart</b><span>Source. Manifest. Verified lock.</span><button type="button" data-peek>Open preview</button></div>'
 cards=[
 card("profiles",profiles,"Write your way into systems code.","Choose a concise program or a concrete generic function. Both examples compile to a native executable using Rivet’s checked backend.","language.html","Language reference",split("Syntax examples",["Generic function","Simple program"])),
 card("themes",themes,"Make numbers precise.","Finite binary64, explicit conversions and 22 checked mathematical operations. Change the preview’s color and ambience without changing the example.","runtime.html","Explore the runtime"),
 card("folders",frame("memory.rvt",memory,"42",folderside),"Keep ownership visible.","Scoped borrows, owned buffers and zero-copy slice views make resource boundaries explicit. Collapse the example project tree to focus on the source.","memory.html","Memory and borrowing"),
 card("sidebar",contracts,"Keep correctness close.","State preconditions and postconditions in the function. Toggle the example sidebar to focus on the code; checks are enforced by native execution.","verification.html","Read about verification"),
 card("pinned-tabs",vector,"Build useful collections.","Typed growable vectors support explicit, checked mutation. Pin or unpin this example in the local preview.","types.html","Types and generics"),
 card("air-traffic-control",net,"Connect real native programs.","Alpha 28 adds a real scoped TCP listener and programmable request/response handler. Switch between server and client examples; build and run them locally.","runtime.html","Networking reference",split("Networking examples",["Server","Client"])),
 card("peek",tooling,"Peek at the next step.","Explore a locked project, check its source, and build using a locally installed C compiler. Open the guide preview without leaving this page.","projects.html","Project quickstart",wide=True),
 ]
 nav=[("profiles","Syntax"),("themes","Numerics"),("folders","Memory"),("sidebar","Contracts"),("pinned-tabs","Collections"),("air-traffic-control","Networking"),("peek","Tooling")]
 pill="".join(f'<a href="#{i}"'+(' aria-current="location"' if n==0 else '')+f'>{label}</a>' for n,(i,label) in enumerate(nav))
 motifs=["fn square[T](x: T)","requires x >= 0","let owner = buffer(4)","&mut data","Vec[i64]","f64_hypot(3.0, 4.0)","return view(&items, 0, 2)","ensures result >= 0","rivet build","match status","say 42","ServerStatus.Ok"]
 backdrop="".join(f'<span style="--m:{i}">{esc(x)}</span>' for i,x in enumerate(motifs))
 clone_visual=codeblock("git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\ngit checkout "+CURRENT["source"][:12],"shell","Terminal")
 intro_visual=frame("hello.rvt",quick,"144")
 build_visual=frame("Terminal",shell_cmd,"Executable: hello",lang="shell")
 body=f"""<main id="main" class="arc-home">
 <section class="arc-hero"><div class="arc-hero-glow" aria-hidden="true"></div><div class="hero-motifs" aria-hidden="true">{backdrop}</div><div class="arc-hero-content"><div class="arc-brandplate"><img src="assets/rivet-logo.png" width="1392" height="685" alt="Rivet"></div><h1>Make it native.<br>Make it precise.</h1><p>A systems programming language by Vidit Sharma. Readable code, explicit contracts, checked operations, and native executables.</p><a class="button arc-hero-button" href="downloads.html">Get Rivet</a><p class="arc-small">Public Alpha 30 preview · Windows, Linux, macOS</p></div></section>
 <section class="arc-section arc-setup" id="getting-started"><div class="arc-section-heading"><h2>Build your first<br>Rivet program.</h2><p>Start with the verified compiler. Write a small program, check it, and build a native executable on your own machine.</p></div>
 <div class="arc-steps"><article><div class="arc-step-copy"><span class="arc-step-number">1</span><h3>Get the compiler</h3><a class="button outline" href="downloads.html">Get verified source</a></div><div class="step-preview step-blue">{clone_visual}</div></article>
 <article><div class="arc-step-copy"><span class="arc-step-number">2</span><h3>Write your first program</h3><p>Save it as hello.rvt.</p></div><div class="step-preview step-pink">{intro_visual}</div></article>
 <article class="step-wide"><div class="arc-step-copy"><span class="arc-step-number">3</span><h3>Check, build, run</h3><p>Native output does not need the Python interpreter.</p><a class="arc-text-link" href="learn.html">Platform instructions</a></div><div class="step-preview step-mint">{build_visual}<div class="build-result"><span>Expected result</span><b>144</b></div></div></article></div></section>
 <section class="arc-section arc-tour" id="language-tour"><div class="arc-section-heading"><h2>Meet the language.</h2><p>Explore its building blocks through interactive, precompiled examples. The previews show expected native results, not a browser compiler.</p></div><nav class="arc-pill-nav" aria-label="Language chapters">{pill}</nav><div class="arc-grid">{''.join(cards)}</div></section>
 <section class="arc-evidence"><div class="arc-section-heading"><h2>Evidence before promises.</h2><p>Alpha 30 passed every Windows, Linux and macOS CI job, including native TCP, memory and numerical tests. Production readiness remains under development.</p></div><div class="arc-stats"><div><strong>{CURRENT["tests"]}</strong><span>Tests per platform</span></div><div><strong>4/4</strong><span>CI jobs passed</span></div><div><strong>30</strong><span>Published alpha milestone</span></div></div><div class="arc-evidence-actions"><a class="button dark" href="downloads.html">Download preview</a><a class="button outline" href="{CURRENT_CI}">Inspect test results</a></div></section>
 <section class="arc-section arc-reference"><div class="arc-section-heading"><h2>Read the reference.</h2><p>All 14 pages remain available, with versioned documentation, working examples and the exact current source.</p></div><div class="reference-grid">{''.join(f'<a href="{p}"><strong>{esc(l)}</strong><span>{esc(d)}</span></a>' for p,l,d in PAGES if p not in ("index.html","downloads.html"))}</div></section>
 <section class="arc-section arc-faq"><div class="arc-section-heading"><h2>Questions.</h2></div><div class="faq-list"><details><summary>Is Rivet ready for production?</summary><p>Not yet. Alpha 30 is a working experimental native compiler with a public unsigned prerelease. Broader language soundness, compatibility, security, signed distribution and clean-machine testing remain open. Read the <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/release-readiness.md">current readiness audit</a>.</p></details><details><summary>Does the resulting executable need Python?</summary><p>For the native subset, no. Python runs the compiler, which emits C11 for a local GCC-compatible compiler. The resulting executable may need the operating system C runtime.</p></details><details><summary>Can I compile the samples on this website?</summary><p>The interactive panels are demonstrations of checked native examples, not a live browser compiler. Copy the source and follow the <a href="learn.html">getting-started guide</a>.</p></details><details><summary>Which build should I use?</summary><p>The <a href="downloads.html">Downloads page</a> links to the published Alpha 30 unsigned release and exact source. Download files are not installers. No stable release is claimed.</p></details><details><summary>Where is the source code?</summary><p><a href="{GITHUB}">GitHub</a> contains the full code, tests, documentation, development history and current roadmap.</p></details></div></section>
 <dialog id="arc-peek-dialog" class="arc-peek"><form method="dialog"><div class="peek-title"><strong>Project quickstart</strong><button value="cancel" aria-label="Close preview">×</button></div></form><div class="peek-content"><p>Build a native project from a verified local compiler.</p>{codeblock("python -m rivet.project --root hello-project init --template hello\npython -m rivet.project --root hello-project check\npython -m rivet.project --root hello-project build","shell","Terminal")}<a class="button dark" href="projects.html">Open full project guide</a></div></dialog>
 <div class="arc-bottom"><div class="arc-bottom-inner"><span>Build with Rivet</span><div><a class="bottom-learn" href="learn.html">Learn more</a><a class="button dark" href="downloads.html">Get Rivet</a></div></div></div>
 </main>"""
 (DIST/page).write_text(shell(page,"Make it native. Make it precise.",body),encoding="utf-8")
def build():
 DIST.mkdir(exist_ok=True)
 home()
 p="learn.html"
 c=block("What you need",p,'<p>Python 3.9 or newer, Git, and an installed GCC-compatible C compiler. Confirm <code>python --version</code> and <code>gcc --version</code> or <code>clang --version</code>. Python builds the compiler; the resulting executable does not require Python or Rivet, though a platform C runtime may be needed.</p>')
 c+=block("Clone the canonical project",p,codeblock(CLONE_CURRENT,"shell","Terminal")+'<p>No registry package is required. An editable install is optional: <code>python -m pip install -e .</code>.</p>')
 c+=block("Write your first .rvt program",p,codeblock("fn square[T](x: T): T\n    return x * x\nend\nsay square[i64](12)","rivet","hello.rvt")+'<p>Save the example as <code>hello.rvt</code> at the repository root. The native compiler checks the concrete i64 specialization and emits a platform executable.</p>')
 c+=block("Compile and run",p,'<div class="os-switch"><div role="tablist" aria-label="Platform"><button role="tab" aria-selected="true" data-platform="windows">Windows</button><button role="tab" aria-selected="false" data-platform="unix">Linux / macOS</button></div><div data-platform-panel="windows">'+codeblock("python -m rivet native-check hello.rvt\npython -m rivet build hello.rvt -o hello.exe\n.\\hello.exe","powershell","PowerShell")+'</div><div data-platform-panel="unix" hidden>'+codeblock("python -m rivet native-check hello.rvt\npython -m rivet build hello.rvt -o hello\n./hello","shell","Terminal")+'</div></div><p>The program prints <code>144</code>. The compiler refuses an existing output path; choose a fresh name.</p>')
 c+=block("Try both execution modes",p,'<p>The VM and interpreter implement the original dynamic language. The statically checked native subset uses <code>build</code>, <code>native-check</code>, and <code>emit-c</code>. Native-only features are not silently interpreted by the VM.</p>'+codeblock("python -m rivet run examples/hello.rvt\npython -m rivet emit-c examples/native.rvt","shell"))
 c+=block("Next steps",p,'<p>Try the <a href="projects.html">project quickstart</a>, or explore <a href="types.html">generic functions and enums</a>, <a href="memory.html">ownership and borrowing</a> and the <a href="examples.html">runnable example library</a>.</p>')
 document(p,"Get started","From an empty terminal to your first native Rivet executable.",c,version="Alpha 30")
 builtin("language.html","Language reference","The native language subset: syntax, type checking, contracts, control flow and limits.",["native.md"])
 builtin("types.html","Types and generics","Explicit type parameters, exhaustive tagged variants and bounded concrete specialization.",["native-generics.md","native-enums.md"])
 builtin("memory.html","Memory and text","Ownership transfers, call-scoped loans, static UTF-8 strings and checked binary operations.",["native-borrows.md","native-heap.md","native-strings.md"],f'<div class="note"><strong>Ownership in the release snapshot.</strong> See <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/native-views.md#alpha-26-return-borrowed-subranges">input-derived zero-copy slice returns</a> and <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/native-owned-enums.md">owned enum payloads</a>. Historical Alpha 10 reference follows.</div>')
 builtin("runtime.html","Native runtime","Concrete recursion, checked integer widths, structured OS thread pairs and dynamic byte memory.",["native-runtime.md"],f'<div class="note"><strong>Runtime in the release snapshot.</strong> See <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/native-io.md#alpha-28-scoped-tcp-listeners">native TCP server and client documentation</a> and <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/native-numerics.md">22 checked math operations</a>. The chapter below retains the versioned Alpha 10 runtime reference.</div>')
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
 p="benchmarks.html";c=block("Published release build",p,f'<div class="note"><strong>Alpha 30 · January 1, 2027.</strong> All four Windows, Linux and macOS CI jobs passed {CURRENT["tests"]} tests each in the <a href="{CURRENT_CI}">post-merge build</a>. The timing measurements below are explicitly historical Alpha 25 or Alpha 27 Ubuntu measurements, not Alpha 30 performance claims.</div>')
 c+=block("Checked square-root recurrence (Alpha 27)",p,f'<p>Two million iterations, median of five fresh-process samples: Rivet O3 15.460 ms, C O2 15.131 ms, Rust O2 15.569 ms. Exact binary64 checksum <code>0x1.00417878e5b06p+0</code>. <a href="{GITHUB}/actions/runs/53121546941">Alpha 27 main CI record</a>; one workload, not a general speed ranking.</p>')
 c+=block("Checked binary64 recurrence",p,f'<p>Five million iterations, median of five fresh-process runs. Both the pull-request and post-merge runs reproduced the same binary64 checksum <code>0x1.f0a2684aa1a54p+9</code>. The performance ordering changed between runs; the measurements are comparable, not a general language ranking.</p><div class="table-wrap"><table><thead><tr><th>Implementation</th><th>PR (ms)</th><th>Main (ms)</th></tr></thead><tbody><tr><td>Rivet O3</td><td>7.12</td><td>8.60</td></tr><tr><td>C O2</td><td>7.12</td><td>8.62</td></tr><tr><td>Rust O2</td><td>7.28</td><td>8.38</td></tr></tbody></table></div><p class="source-note">Inspect <a href="{GITHUB}/actions/runs/{VERIFIED["pr_run"]}">PR run</a> and <a href="{CI}">main run</a>. Clang 21.1.8 and rustc 1.100.1. Wall time includes process startup.</p>')
 c+=block("Other workload families",p,'<p>These additional post-merge Ubuntu measurements are not portable speed guarantees.</p><div class="table-wrap"><table><thead><tr><th>Workload</th><th>Rivet</th><th>C</th><th>Rust</th></tr></thead><tbody><tr><td>Bounded narrow-element bulk reduction</td><td>4.72 ms</td><td>4.58 ms</td><td>4.71 ms</td></tr><tr><td>Checked integer recurrence (O3)</td><td>26.40 ms</td><td>22.65 ms</td><td>22.19 ms</td></tr></tbody></table></div><p>Bulk reduction improved over the equivalent Rivet scalar path (22.33 ms). Projected mutation was 1.08 ms versus remove/restore at 0.91 ms. Results vary; see the original CI logs and harness for methodology.</p>')
 c+=block("Historical Alpha 10 checksum",p,'<p>The Alpha 10 Linux CI runner compiled each implementation with optimization level 2 and measured fresh-process wall time for the same bounded 1 MiB file-read and weighted checksum workload. All three implementations returned the same exact checksum: <code>17227626840</code>.</p><div class="benchmark"><div><strong>Rivet</strong><b>3.16 ms</b><i class="rgb-bar" style="--w:100%"></i></div><div><strong>C</strong><b>2.85 ms</b><i style="--w:90.2%"></i></div><div><strong>Rust</strong><b>2.95 ms</b><i style="--w:93.4%"></i></div></div><p class="source-note">Historical median of three process runs. Lower is better; elapsed time includes file I/O and process startup. <a href="'+CI10+'">Alpha 10 CI run</a>.</p>')
 c+=block("Reproduce the historical checksum",p,codeblock("python -m benchmarks.compare --size 1048576 --runs 5 --require-rust","shell","Local benchmark")+'<p>The harness validates the checksum before accepting timings. Use installed local tools and the exact source commit.</p>')
 c+=block("What the numbers do not prove",p,'<p>No individual process or numerical workload establishes general language superiority, whole-compiler correctness or Rust-level production readiness. Further profiling, compilation-speed measurements and independent benchmarks remain important.</p>')
 document(p,"Benchmarks","Verified current and historical performance, with matching outputs and clear limits.",c,version="Alpha 25")
 p="downloads.html";c=block("Download the published Alpha 30 preview",p,f'<div class="verified-card"><div><p>Published unsigned prerelease</p><h2>{CURRENT["version"]}</h2><span>{CURRENT["tests"]} tests × 4 CI jobs passed · January 1, 2027</span></div><div><a class="button dark" href="{RELEASE}">View GitHub release</a><a class="text-link" href="{CURRENT_CI}">Inspect test record</a></div></div><p>These are durable public GitHub release assets, not expiring CI artifact links. They are unsigned archives, not installers or a production toolchain. Choose the matching platform and architecture. The ZIPs contain native example executables, checked library and header, compiler wheel and build checksums.</p><div class="download-list">'+''.join(f'<a href="{RELEASE_ASSET}{asset}"><div><strong>{esc(name)}</strong><span>{esc(asset)}</span></div><span>{size/1024:,.0f} KiB</span></a>' for name,asset,size in CURRENT["assets"])+'</div><p>The wheel requires Python 3.9 or newer; native compilation also requires an installed GCC-compatible C compiler such as GCC or Clang. Precompiled native examples do not require Python at runtime, although platform runtime libraries may be needed. Windows ARM64 and Intel macOS archives are not provided; use tested source and an appropriate local toolchain instead.</p>')
 c+=block("Verify the release bytes and provenance",p,f'<div class="download-list"><a href="{RELEASE_ASSET}SHA256SUMS"><div><strong>SHA256SUMS</strong><span>Published asset checksum list</span></div><span>Text file</span></a><a href="{RELEASE_ASSET}RELEASE-MANIFEST.json"><div><strong>RELEASE-MANIFEST.json</strong><span>Commit, CI run, platform and asset hashes</span></div><span>JSON file</span></a></div><p>Exact release source: <a href="{GITHUB}/tree/{CURRENT["source"]}"><code>{CURRENT["source"]}</code></a>. Verify the <a href="{CURRENT_CI}">four-platform CI run</a>, the <a href="{RELEASE_CI}">release-validation workflow</a> and the <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/RELEASE-ALPHA30.md">release documentation</a>.</p><p>Verify each downloaded file against SHA256SUMS before use. For example, on Linux or macOS, run <code>sha256sum -c SHA256SUMS</code> where that tool is available and all listed files are present; on Windows use <code>Get-FileHash -Algorithm SHA256</code> for each file and compare the listed hash. Checksums verify integrity, not publisher identity. Do not disable OS protections to run unsigned files.</p>')
 c+=block("Build the exact published source",p,f'<p><a class="button outline" href="{GITHUB}/tree/{CURRENT["source"]}">Get tested source</a></p><p>Install Python 3.9+, Git and a compatible C compiler. Clone into a new folder and select the release source commit:</p>'+codeblock(CLONE_CURRENT,"shell","Terminal")+'<p>Expected version: <code>1.2.0a30</code>. Then follow the <a href="projects.html">project quickstart</a> to create, check and build a two-file native project that prints 42. Newer development work may exist on main; this page deliberately pins the published release.</p>')
 c+=block("Try native numerics",p,codeblock("python -m rivet native-check examples/systems/numerics.rvt\npython -m rivet build examples/systems/numerics.rvt -o numerics.exe\n.\\numerics.exe","powershell","Windows · PowerShell")+'<p>On Linux/macOS use <code>-o numerics</code> then <code>./numerics</code>. Expected output: 3, 4.5, 20.25, -4, 0.125, true (one value per line).</p><p><a href="'+GITHUB+'/blob/'+CURRENT['source']+'/docs/native-numerics.md">Read checked binary64 semantics</a>.</p>')
 c+=block("Integrity and packaging",p,codeblock("python -m scripts.package_preview --output dist --offline","shell")+'<p>The package script requires installed build tools in offline mode. It creates a new output directory and records each file size and SHA-256. Compiler build tools remain necessary for creating new user programs; the compiled demos run without Python, although a platform C runtime may be needed. Native binaries are not claimed bit-identical across different C compilers.</p>')
 c+=block("Historical reference snapshots",p,f'<p>The core reference chapters are pinned <a href="{GITHUB}/tree/{SNAPSHOT}">Alpha 10</a> documentation. <a href="{CI10}">Alpha 10 CI</a> and <a href="{CI11}">Alpha 11 CI</a> remain historical evidence, not current preview downloads. The newer <a href="{GITHUB}/blob/{CURRENT["source"]}/docs/release-readiness.md">release readiness audit</a> documents implemented features and remaining gates.</p>')
 document(p,"Download and build","Published Alpha 30 unsigned release, exact source, and verification.",c,version="Alpha 30")
 builtin("roadmap.html","Roadmap","The implementation stages, acceptance gates and the work still ahead.",["roadmap.md"])

 p="projects.html"
 c='<div class="note"><strong>Alpha 30 release source workflow.</strong> These commands build from the exact tested source. Use the pinned source from the <a href="downloads.html">Downloads page</a>; Alpha 10 does not support init, check, or status. Build with an installed GCC-compatible compiler; this page is a guide, not a browser compiler.</div>'
 c+=block("Start a native project",p,'<p>Clone the pinned Alpha 30 source, then choose a starter below. Each creates a new directory, a portable manifest, source files, a deterministic lock and a build ignore rule. Existing folders are never overwritten.</p>'+codeblock(CLONE_CURRENT,"shell","Terminal")+'<p>Expected version: <code>1.2.0a30</code>.</p>')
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
 c+=block("Read more",p,f'<p><a href="{GITHUB}/blob/{CURRENT["source"]}/docs/native-projects.md">Project manifest and lock rules</a> · <a href="tooling.html">Language server and tooling</a> · <a href="language.html">Native syntax reference</a>.</p>')
 document(p,"Your first project","Create a real native executable with Rivet’s offline, manifest-driven workflow.",c,version="Alpha 30")

 for p,t,d in PAGES:SEARCH.append({"title":t,"page":p,"url":p,"detail":d})
 (DIST/"search-index.js").write_text("window.RIVET_INDEX="+json.dumps(SEARCH,ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf-8")
 print(f"Built {len(PAGES)} pages and {len(SEARCH)} searchable entries")
if __name__=="__main__":build()
