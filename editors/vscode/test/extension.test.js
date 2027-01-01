"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const path=require("node:path");
const {Controller,eligible}=require("../extension");
const ROOT=path.resolve(__dirname,"../../..");
const PYTHON=process.env.RIVET_TEST_PYTHON || (process.platform==="win32"?"python":"python3");
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function waitFor(fn,ms=4000) {
  const end=Date.now()+ms;
  while(!fn()) {if(Date.now()>end)assert.fail("Timed out waiting for editor state");await sleep(20)}
}
class Range {
  constructor(line,char,endLine,endChar){this.start={line,character:char};this.end={line:endLine,character:endChar};}
}
class Diagnostic {constructor(range,message,severity){Object.assign(this,{range,message,severity});}}
class Location {constructor(uri,range){Object.assign(this,{uri,range});}}
class SymbolInformation {constructor(name,kind,containerName,location){Object.assign(this,{name,kind,containerName,location});}}
function fake() {
  const map=new Map(),warnings=[],output=[];
  const vals={enabled:true,mode:"native",pythonPath:PYTHON,sourceDirectory:ROOT};
  const diagnosticCollection={set:(u,v)=>map.set(u.toString(),v),delete:(u)=>map.delete(u.toString()),clear:()=>map.clear(),dispose(){}};
  const vscode={
    workspace:{isTrusted:true,textDocuments:[],getConfiguration:()=>({get:(k,fallback)=>vals[k]??fallback})},
    window:{activeTextEditor:null,createOutputChannel:()=>({appendLine:x=>output.push(x),append:x=>output.push(x),show(){},dispose(){}}),
      showWarningMessage:async m=>{warnings.push(m)},createStatusBarItem:()=>({show(){},hide(){},dispose(){}})},
    languages:{createDiagnosticCollection:()=>diagnosticCollection},
    StatusBarAlignment:{Left:1},DiagnosticSeverity:{Error:0,Warning:1,Information:2,Hint:3},
    Range,Diagnostic,Location,SymbolInformation
  };
  const controller=new Controller(vscode,{extensionPath:__dirname,subscriptions:[]});
  return {vscode,controller,map,warnings,output,vals};
}
let counter=0;
function document(text,languageId="rivet") {
  const name=`file:///fixture-${++counter}.rvt`;
  return {languageId,uri:{scheme:"file",toString:()=>name},version:1,text,isClosed:false,getText(){return this.text},validateRange:r=>r};
}
test("editor diagnostics and symbols backed by real server; mode resets",async()=>{
  const {controller,vscode,map,vals}=fake();
  const doc=document("let wrong: i64 = true\n");
  vscode.workspace.textDocuments=[doc];vscode.window.activeTextEditor={document:doc};
  try {
    await controller.sync(doc);
    const key=doc.uri.toString();
    await waitFor(()=>map.get(key)?.length>0);
    assert.equal(map.get(key)[0].severity,0);
    doc.text="fn double(x: i64): i64\n    return x + x\nend\nlet number: i64 = 21\n";
    doc.version++;
    controller.schedule(doc);
    await waitFor(()=>Array.isArray(map.get(key)) && map.get(key).length===0);
    const symbols=await controller.symbols(doc,{isCancellationRequested:false});
    assert.deepEqual(symbols.map(s=>s.name),["double","number"]);
    assert.deepEqual(await controller.symbols(doc,{isCancellationRequested:true}),[]);
    // Switch to legacy; re-open with the fresh server's initialization mode.
    vals.mode="legacy";doc.text="let number = 21\nsay number\n";doc.version++;
    await controller.restart();
    await waitFor(()=>map.get(key)?.length===0);
    assert.equal(controller.client.options.mode,"legacy");
    controller.close(doc);
    await sleep(30);
    assert.ok(!map.has(key));
  } finally {await controller.dispose()}
});
test("stale diagnostics ignored, max buffers bounded, oversized edits recover",async()=>{
  const {controller,vscode,map}=fake();
  const doc=document("let number: i64 = 1\n");
  vscode.workspace.textDocuments=[doc];
  try {
    await controller.sync(doc);
    await waitFor(()=>map.has(doc.uri.toString()));
    doc.version=2;
    controller.publish({uri:doc.uri.toString(),version:1,diagnostics:[{range:{start:{line:0,character:0},end:{line:0,character:1}},message:"stale",severity:1}]});
    assert.deepEqual(map.get(doc.uri.toString()),[]);
    doc.text="#".repeat(65537);await controller.sync(doc);
    assert.match(map.get(doc.uri.toString())[0].message,/skipped/);
    doc.text="say 42\n";doc.version++;
    await controller.sync(doc);
    await waitFor(()=>map.get(doc.uri.toString())?.length===0);
    const docs=Array.from({length:18},()=>document("say 42\n"));
    for(const d of docs)await controller.sync(d);
    assert.equal(controller.opened.size,16);
    assert.deepEqual(await controller.symbols(docs[0],{}),[]);
    assert.equal(controller.opened.size,16);
  } finally {await controller.dispose()}
});
test("untrusted/disabled workspace does not launch Python; unavailable CLI gracefully blocks",async()=>{
  const {controller,vscode,vals,warnings}=fake();
  const doc=document("say 42\n");
  vscode.workspace.isTrusted=false;
  assert.equal(await controller.sync(doc),null);
  assert.equal(controller.client,null);
  vscode.workspace.isTrusted=true; vals.enabled=false;
  assert.equal(await controller.sync(doc),null);
  assert.equal(controller.client,null);
  vals.enabled=true;vals.pythonPath=path.resolve(__dirname,"missing-rivet-python");
  assert.equal(await controller.sync(doc),null);
  await waitFor(()=>warnings.length===1);
  assert.equal(await controller.sync(doc),null);
  assert.equal(warnings.length,1);
  vals.pythonPath=PYTHON;vscode.workspace.textDocuments=[doc];await controller.restart();
  await waitFor(()=>controller.client?.ready===true);
  assert.ok(eligible(doc));
  assert.ok(!eligible(document("say 1","python")));
  await controller.dispose();
});
