"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const path=require("node:path");
const fs=require("node:fs");
const {FrameParser,frame,launchSpec,LspClient,MAX_FRAME}=require("../client");
const ROOT=path.resolve(__dirname,"../../..");
const PYTHON=process.env.RIVET_TEST_PYTHON || (process.platform==="win32"?"python":"python3");
function options(mode="native") {return {mode,pythonPath:PYTHON,sourceDirectory:ROOT,workingDirectory:__dirname};}
function diag(client, action) {
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error("No diagnostics received")),4000);
    client.once("diagnostics",p=>{clearTimeout(timer);resolve(p)});
    action();
  });
}
const URI="file:///rivet-editor-test.rvt";
const open=(client,text,version=1)=>client.notify("textDocument/didOpen",{textDocument:{uri:URI,languageId:"rivet",version,text}});
const change=(client,text,version)=>client.notify("textDocument/didChange",{textDocument:{uri:URI,version},contentChanges:[{text}]});

test("fragmented and concatenated UTF-8 Content-Length frames",()=>{
  const seen=[];
  const parser=new FrameParser(x=>seen.push(x));
  const message={jsonrpc:"2.0",id:1,result:"नमस्ते 😀"};
  const all=Buffer.concat([frame(message),frame({jsonrpc:"2.0",id:2,result:null})]);
  for (let i=0;i<all.length;i+=3)parser.push(all.subarray(i,i+3));
  assert.deepEqual(seen,[message,{jsonrpc:"2.0",id:2,result:null}]);
  assert.throws(()=>frame({jsonrpc:"2.0",text:"x".repeat(MAX_FRAME)}),/limit/);
});
test("malformed frames fail closed",()=>{
  for(const raw of ["Content-Length: -1\r\n\r\n","Content-Length: 9999999\r\n\r\n","Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}","Content-Length: 2\r\n\r\n{}","x".repeat(4097)]) {
    const p=new FrameParser(()=>assert.fail("unexpected frame"));
    assert.throws(()=>p.push(Buffer.from(raw)));
  }
});
test("launch uses trusted paths and no shell",()=>{
  const spec=launchSpec(options());
  assert.equal(spec.options.shell,false);
  assert.equal(spec.args[0],"-I");
  assert.equal(spec.args.at(-1),ROOT);
  assert.deepEqual(launchSpec({...options(),sourceDirectory:""}).args,["-I","-m","rivet.lsp"]);
  assert.throws(()=>launchSpec({...options(),sourceDirectory:"./workspace"}),/absolute/);
  assert.throws(()=>launchSpec({...options(),pythonPath:"./python"}),/absolute/);
  assert.throws(()=>launchSpec({...options(),pythonPath:""}),/Python executable/);
});
test("existing grammar and package contributions retained",()=>{
  const p=path.resolve(__dirname,"..");
  const pkg=JSON.parse(fs.readFileSync(path.join(p,"package.json"),"utf8"));
  const grammar=fs.readFileSync(path.join(p,pkg.contributes.grammars[0].path));
  assert.deepEqual(grammar,fs.readFileSync(path.join(ROOT,"editors/rivet.tmLanguage.json")));
  assert.deepEqual(pkg.contributes.languages[0].extensions,[".rvt"]);
  assert.equal(pkg.capabilities.untrustedWorkspaces.supported,false);
  assert.equal(pkg.contributes.configuration.properties["rivet.pythonPath"].scope,"machine");
  assert.equal(pkg.contributes.configuration.properties["rivet.sourceDirectory"].scope,"machine");
  assert.equal(pkg.dependencies,undefined);
});
test("real native server diagnostics, correction, symbols and shutdown",async()=>{
  const client=new LspClient(options());
  try {
    const result=await client.start();
    assert.equal(result.capabilities.positionEncoding,"utf-16");
    const bad=await diag(client,()=>open(client,"let wrong: i64 = true\n"));
    assert.equal(bad.version,1);
    assert.ok(bad.diagnostics.length && bad.diagnostics[0].severity===1);
    const fixed=await diag(client,()=>change(client,"fn square(x: i64): i64\n    return x * x\nend\nlet value: i64 = 12\nsay square(value)\n",2));
    assert.equal(fixed.version,2);
    assert.deepEqual(fixed.diagnostics,[]);
    const symbols=await client.request("textDocument/documentSymbol",{textDocument:{uri:URI}});
    assert.deepEqual(symbols.map(s=>s.name),["square","value"]);
    const closed=await diag(client,()=>client.notify("textDocument/didClose",{textDocument:{uri:URI}}));
    assert.deepEqual(closed.diagnostics,[]);
    assert.deepEqual(await client.request("textDocument/documentSymbol",{textDocument:{uri:URI}}),[]);
  } finally {await client.stop()}
  assert.equal(client.closed,true);
  assert.equal(await client.ended,0);
});
test("real legacy syntax, native import isolation, UTF-16 and recovery",async()=>{
  const legacy=new LspClient(options("legacy"));
  try {
    await legacy.start();
    const fixed=await diag(legacy,()=>open(legacy,"let value = 42\nsay value\n"));
    assert.deepEqual(fixed.diagnostics,[]);
    const error=await diag(legacy,()=>change(legacy,"let =",2));
    assert.ok(error.diagnostics.length);
  } finally {await legacy.stop()}
  const native=new LspClient(options());
  try {
    await native.start();
    const imports=await diag(native,()=>open(native,'import "missing.rvt" as m\nsay 1\n'));
    assert.equal(imports.diagnostics[0].code,"ModuleResolutionDisabled");
    assert.equal(imports.diagnostics[0].severity,3);
    const fixed=await diag(native,()=>change(native,'let message: str = "😀"\nsay message\n',2));
    assert.deepEqual(fixed.diagnostics,[]);
    const large=await diag(native,()=>change(native,"# ".repeat(33000),3));
    assert.equal(large.diagnostics[0].code,"Limits");
    const recovered=await diag(native,()=>change(native,"say 42\n",4));
    assert.deepEqual(recovered.diagnostics,[]);
  } finally {await native.stop()}
});
test("missing interpreter reports error and stops rather than hanging",async()=>{
  const client=new LspClient({...options(),pythonPath:path.resolve(__dirname,"not-a-python-binary")});
  const failures=[];client.on("failure",error=>failures.push(error.message));
  await assert.rejects(client.start(),/ENOENT/);
  await client.stop();
  assert.ok(failures.length>=1);
  assert.equal(client.closed,true);
});
