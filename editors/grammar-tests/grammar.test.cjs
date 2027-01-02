"use strict";
const {test, before}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const tm=require("vscode-textmate");
const onig=require("vscode-oniguruma");
const root=path.resolve(__dirname,"../..");
const grammarPath=path.join(root,"editors/rivet.tmLanguage.json");
let grammar;
before(async()=>{
  await onig.loadWASM(fs.readFileSync(require.resolve("vscode-oniguruma/release/onig.wasm")));
  const registry=new tm.Registry({
    onigLib: Promise.resolve({
      createOnigScanner: patterns=>new onig.OnigScanner(patterns),
      createOnigString: input=>new onig.OnigString(input)
    }),
    loadGrammar: async scope=>scope==="source.rivet"
      ?tm.parseRawGrammar(fs.readFileSync(grammarPath,"utf8"),grammarPath):null
  });
  grammar=await registry.loadGrammar("source.rivet");
  assert.ok(grammar);
});
function scan(lines){
  let stack=tm.INITIAL;
  return lines.map(line=>{
    const result=grammar.tokenizeLine(line,stack,1000);
    assert.equal(result.stoppedEarly,false,"tokenization timed out");
    stack=result.ruleStack;
    return result.tokens;
  });
}
function scope(line,tokens,fragment,expected,offset=0){
  const start=line.indexOf(fragment,offset);
  assert.ok(start>=0,fragment);
  for(let i=start;i<start+fragment.length;i++){
    const token=tokens.find(t=>t.startIndex<=i && t.endIndex>i);
    assert.ok(token?.scopes.includes(expected),`${fragment} at ${i}: ${token?.scopes}`);
  }
}
test("canonical grammar equals extension grammar and .rvt registration",()=>{
  assert.deepEqual(fs.readFileSync(grammarPath),fs.readFileSync(path.join(root,"editors/vscode/syntaxes/rivet.tmLanguage.json")));
  const pkg=require("../vscode/package.json");
  assert.ok(pkg.contributes.languages[0].extensions.includes(".rvt"));
  assert.equal(pkg.contributes.grammars[0].scopeName,"source.rivet");
});
test("native handles and status types receive type scope",()=>{
  const types=["FileHandle","SocketHandle","ListenerHandle","AtomicI64","ChannelI64","ChannelStatus","FileStatus","HandleStatus","FilePositionStatus","SocketStatus","ListenerStatus","NetStatus","ResolveStatus","ServerStatus","EnvStatus", "RandomStatus","Utf8Status","IntParseStatus","ProcessStatus","ProcessHandle","ProcessState", "PathStatus", "DirStatus"];
  const lines=types.map(t=>`let value: ${t}`);
  scan(lines).forEach((tokens,i)=>scope(lines[i],tokens,types[i],"storage.type.rivet"));
});
test("nested map and quoted strings do not close interpolation prematurely",()=>{
  const line='say "count {len({"x": 1}) + 2} tail"';
  const [tokens]=scan([line]);
  scope(line,tokens,"2","meta.embedded.expression.rivet");
  scope(line,tokens,"tail","string.quoted.double.rivet");
  const last=line.lastIndexOf("}");
  scope(line,tokens,"}","punctuation.section.interpolation.end.rivet",last);
});
test("raw unterminated string does not swallow next statement",()=>{
  const lines=['say "unfinished','let value: i64 = 42'];
  const tokens=scan(lines);
  scope(lines[1],tokens[1],"let","keyword.control.rivet");
  scope(lines[1],tokens[1],"42","constant.numeric.integer.rivet");
});
test("Unicode function and type definitions follow lexer identifiers",()=>{
  const lines=["fn café(x: i64): i64 = x","struct Résumé"];
  const tokens=scan(lines);
  scope(lines[0],tokens[0],"café","entity.name.function.rivet");
  scope(lines[1],tokens[1],"Résumé","entity.name.type.rivet");
});
test("numbers, ranges, escapes and comments preserve boundaries",()=>{
  const lines=['for i in 0..10','say 3.5e-2 # comment','say "literal \\{brace\\}"'];
  const t=scan(lines);
  scope(lines[0],t[0],"0","constant.numeric.integer.rivet");
  scope(lines[0],t[0],"..","keyword.operator.rivet");
  scope(lines[1],t[1],"3.5e-2","constant.numeric.float.rivet");
  scope(lines[1],t[1],"# comment","comment.line.number-sign.rivet");
  scope(lines[2],t[2],"\\{","constant.character.escape.rivet");
});
test("nested interpolations, maps and invalid escapes recover correctly",()=>{
  const line='say "nested {len({"x": {"y": 2}}) + 3} end"';
  const [tokens]=scan([line]);
  scope(line,tokens,"3","meta.embedded.expression.rivet");
  scope(line,tokens,"end","string.quoted.double.rivet");
  const bad='say "bad \\q"';
  scope(bad,scan([bad])[0],"\\q","invalid.illegal.escape.rivet");
});
test("all checked-in example programs tokenize within the per-line budget",()=>{
  let files=0;
  function visit(dir){
    for(const entry of fs.readdirSync(dir,{withFileTypes:true})){
      const p=path.join(dir,entry.name);
      if(entry.isDirectory())visit(p);
      else if(entry.isFile() && p.endsWith(".rvt")){
        const lines=fs.readFileSync(p,"utf8").split(/\r?\n/);
        const sentinel="let sentinel = 42";
        const tokens=scan([...lines,sentinel]);
        scope(sentinel,tokens.at(-1),"let","keyword.control.rivet");
        files++;
      }
    }
  }
  visit(path.join(root,"examples"));
  assert.ok(files>=40,"representative source corpus missing");
});
