"use strict";
const prefersReduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
if(!prefersReduced){
 document.querySelectorAll(".roll").forEach(link=>{
  const text=link.textContent;
  const wrapper=document.createElement("span");wrapper.setAttribute("aria-hidden","true");
  [...text].forEach((char,i)=>{
   const cell=document.createElement("span");cell.className="roll-char";cell.style.setProperty("--i",i);
   for(let j=0;j<2;j++){const span=document.createElement("span");span.textContent=char;cell.append(span)}
   wrapper.append(cell);
  });
  link.replaceChildren(wrapper);
 });
 if("IntersectionObserver"in window){
  const io=new IntersectionObserver(entries=>{for(const e of entries)if(e.isIntersecting){e.target.classList.remove("pending");e.target.classList.add("shown");io.unobserve(e.target)}},{threshold:.12});
  document.querySelectorAll(".motion-reveal").forEach(el=>{el.classList.add("pending");io.observe(el)});
 }
}
const header=document.querySelector(".site-header");
let scheduled=false;
function scrollState(){header?.classList.toggle("scrolled",window.scrollY>10);scheduled=false}
window.addEventListener("scroll",()=>{if(!scheduled){scheduled=true;requestAnimationFrame(scrollState)}},{passive:true});scrollState();

function highlight(target){
 const value=target.textContent;
 const re=/(#[^\n]*|"[^"\n]*"|\b(?:fn|return|end|let|say|mut|match|case|enum|struct|field|if|elif|else|for|in|while|requires|ensures|import|from|as|true|false)\b|\b(?:i64|i32|i16|u8|u16|u32|bool|str|bytes|f64|Vec)\b|\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g;
 let pos=0;const frag=document.createDocumentFragment();
 for(const m of value.matchAll(re)){
  frag.append(document.createTextNode(value.slice(pos,m.index)));
  const span=document.createElement("span");span.textContent=m[0];
  span.className=m[0].startsWith("#")?"tok-comment":m[0].startsWith('"')?"tok-string":/^\d/.test(m[0])?"tok-number":/^(i64|i32|i16|u8|u16|u32|bool|str|bytes|f64|Vec)$/.test(m[0])?"tok-type":"tok-keyword";
  frag.append(span);pos=m.index+m[0].length;
 }
 frag.append(document.createTextNode(value.slice(pos)));target.replaceChildren(frag);
}
document.querySelectorAll('code[data-language="rivet"]').forEach(highlight);
let toastTimer;
function toast(message){const el=document.getElementById("toast");el.textContent=message;el.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,2500)}
async function copy(value){
 if(navigator.clipboard&&window.isSecureContext)try{await navigator.clipboard.writeText(value);return true}catch{}
 const ta=document.createElement("textarea");ta.value=value;ta.style.cssText="position:fixed;left:-10000px;top:0";document.body.append(ta);const old=document.activeElement;ta.select();let ok=false;try{ok=document.execCommand("copy")}catch{}ta.remove();old?.focus();return ok;
}
document.querySelectorAll("[data-copy]").forEach(b=>b.addEventListener("click",async()=>{const text=b.closest(".code-block")?.querySelector("code")?.textContent;if(text===undefined)return;const ok=await copy(text);toast(ok?"Copied to clipboard":"Copy unavailable. Select the code to copy manually.");if(ok){const label=b.querySelector(".copy-text");label.textContent="Copied";setTimeout(()=>label.textContent="Copy",1500)}}));
const platforms=Array.from(document.querySelectorAll("[data-platform]"));
function setPlatform(button){platforms.forEach(b=>{const active=b===button;b.setAttribute("aria-selected",String(active));b.tabIndex=active?0:-1});document.querySelectorAll("[data-platform-panel]").forEach(p=>p.hidden=p.dataset.platformPanel!==button.dataset.platform)}
platforms.forEach((b,i)=>{b.addEventListener("click",()=>setPlatform(b));b.addEventListener("keydown",e=>{if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();const other=platforms[(i+1)%platforms.length];other.focus();setPlatform(other)}})});
const dialog=document.getElementById("search-dialog"),input=document.getElementById("search-input"),results=document.getElementById("search-results");
let active=-1, source=window.RIVET_INDEX||[];
function renderSearch(){
 const q=input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
 const matches=q.length?source.filter(x=>q.every(term=>(x.title+" "+x.detail+" "+x.page).toLowerCase().includes(term))).slice(0,12):source.filter(x=>!x.url.includes("#")).slice(1,8);
 results.replaceChildren();active=-1;
 if(!matches.length){const p=document.createElement("p");p.textContent="No matching reference entries.";results.append(p);return}
 for(const item of matches){const a=document.createElement("a");a.href=item.url;const title=document.createElement("strong");title.textContent=item.title;const detail=document.createElement("span");detail.textContent=item.url.includes("#")?item.page.replace(".html",""):"Rivet reference · "+item.detail;a.append(title,detail);results.append(a)}
}
function showSearch(){if(!dialog.open){dialog.showModal();input.value="";renderSearch();input.focus()}}
document.querySelectorAll("[data-search]").forEach(b=>b.addEventListener("click",showSearch));
document.addEventListener("keydown",e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"){e.preventDefault();showSearch()}});
input?.addEventListener("input",renderSearch);
input?.addEventListener("keydown",e=>{const links=[...results.querySelectorAll("a")];if(!links.length)return;if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();active=e.key==="ArrowDown"?(active+1)%links.length:(active<=0?links.length-1:active-1);links.forEach((a,i)=>a.classList.toggle("selected",i===active));links[active].scrollIntoView({block:"nearest"})}else if(e.key==="Enter"){e.preventDefault();links[Math.max(active,0)].click()}});
dialog?.addEventListener("click",e=>{if(e.target===dialog)dialog.close()});
// Font/token rendering can shift a heading after initial hash navigation.
if(location.hash){
 const anchor=document.getElementById(location.hash.slice(1));
 if(anchor)requestAnimationFrame(()=>anchor.scrollIntoView({block:"start",behavior:"instant"}));
}

// Accessible chapter switcher; no changes to documentation search/platform tabs.
const showcaseTabs=[...document.querySelectorAll("[data-showcase]")];
function selectShowcase(tab, focus=false){
 showcaseTabs.forEach(item=>{
  const selected=item===tab;
  item.setAttribute("aria-selected",String(selected));
  item.tabIndex=selected?0:-1;
 });
 document.querySelectorAll("[data-showcase-panel]").forEach(panel=>panel.hidden=panel.dataset.showcasePanel!==tab.dataset.showcase);
 if(focus)tab.focus();
}
showcaseTabs.forEach((tab,index)=>{
 tab.addEventListener("click",()=>selectShowcase(tab));
 tab.addEventListener("keydown",event=>{
  const offsets={ArrowRight:1,ArrowLeft:-1,Home:-index,End:showcaseTabs.length-1-index};
  if(!Object.hasOwn(offsets,event.key))return;
  event.preventDefault();
  selectShowcase(showcaseTabs[(index+offsets[event.key]+showcaseTabs.length)%showcaseTabs.length],true);
 });
});
