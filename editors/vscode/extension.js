"use strict";
const { LspClient, MAX_SOURCE } = require("./client");
const MAX_OPEN = 16;
const DEBOUNCE_MS = 200;

function eligible(doc) {
  return !!doc && !doc.isClosed && doc.languageId === "rivet" &&
    ["file","untitled","vscode-remote"].includes(doc.uri.scheme);
}
function settings(vscode, workingDirectory) {
  const c=vscode.workspace.getConfiguration("rivet");
  return {
    enabled: c.get("enabled",true),
    mode: c.get("mode","native") === "legacy" ? "legacy" : "native",
    pythonPath:c.get("pythonPath","python"),
    sourceDirectory:c.get("sourceDirectory",""),
    workingDirectory
  };
}
function validPosition(p) {
  return !!p && Number.isSafeInteger(p.line) && Number.isSafeInteger(p.character)
    && p.line >= 0 && p.character >= 0;
}
function range(vscode,doc,r) {
  if (!r || !validPosition(r.start) || !validPosition(r.end)) return null;
  return doc.validateRange(new vscode.Range(r.start.line,r.start.character,r.end.line,r.end.character));
}
class Controller {
  constructor(vscode, context) {
    this.vscode=vscode;
    this.context=context;
    this.client=null;
    this.starting=null;
    this.blocked=false;
    this.generation=0;
    this.opened=new Map(); // insertion order is the local LRU
    this.timers=new Map();
    this.output=vscode.window.createOutputChannel("Rivet Language Server");
    this.diagnostics=vscode.languages.createDiagnosticCollection("rivet");
    this.status=vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left,0);
    this.status.command="rivet.showServerOutput";
    this.status.tooltip="Rivet language server (local)";
    context.subscriptions.push(this.output,this.diagnostics,this.status);
    this.statusText("idle");
  }
  statusText(text) {
    this.status.text=`Rivet: ${text}`;
    if (eligible(this.vscode.window.activeTextEditor?.document)) this.status.show();
    else this.status.hide();
  }
  config() { return settings(this.vscode,this.context.extensionPath); }
  report(error,generation) {
    if (generation !== this.generation || this.blocked) return;
    this.blocked=true;
    this.diagnostics.clear();
    this.opened.clear();
    this.statusText("unavailable");
    this.output.appendLine(String(error?.message ?? error));
    this.output.appendLine("Ensure Python 3.9+ is installed with rivet-lang, or configure Rivet: Source Directory to an absolute trusted checkout; set Rivet: Python Path to the correct interpreter. Then run Rivet: Restart Language Server.");
    this.vscode.window.showWarningMessage("Rivet language server is unavailable. Check Python / compiler settings and the Rivet output.","Show Output")
      .then(choice=>{if(choice==="Show Output")this.output.show(true);});
  }
  async ensure() {
    if (this.blocked || !this.config().enabled || !this.vscode.workspace.isTrusted) return null;
    if (this.client?.ready && !this.client.closed) return this.client;
    if (this.starting) return this.starting;
    const generation=this.generation;
    const config=this.config();
    const client=new LspClient(config);
    this.client=client;
    client.on("stderr",line=>this.output.append(line.slice(0,4096)));
    client.on("diagnostics",params=>{if (generation===this.generation) this.publish(params);});
    client.on("failure",error=>this.report(error,generation));
    this.statusText("starting");
    this.output.appendLine(`Starting local Rivet server in ${config.mode} mode.`);
    const starting=Promise.resolve().then(()=>client.start()).then(()=>{
      if (generation !== this.generation || this.blocked) return null;
      this.statusText(config.mode);
      return client;
    }).catch(error=>{
      this.report(error,generation);
      return null;
    }).finally(()=>{ if(this.starting===starting)this.starting=null; });
    this.starting=starting;
    return starting;
  }
  clearTimer(uri) {
    const timer=this.timers.get(uri);
    if(timer)clearTimeout(timer);
    this.timers.delete(uri);
  }
  schedule(doc) {
    if (!eligible(doc)) return;
    const key=doc.uri.toString();
    this.clearTimer(key);
    this.diagnostics.delete(doc.uri); // no stale markers during the debounce
    this.timers.set(key,setTimeout(()=>{
      this.timers.delete(key);
      void this.sync(doc);
    },DEBOUNCE_MS));
  }
  close(doc) {
    const uri=doc.uri.toString();
    this.clearTimer(uri);
    const old=this.opened.get(uri);
    if(old?.doc===doc) {
      this.opened.delete(uri);
      if (this.client?.ready) {
        try { this.client.notify("textDocument/didClose",{textDocument:{uri}}); }
        catch(error) { this.report(error,this.generation); }
      }
    }
    this.diagnostics.delete(doc.uri);
  }
  async sync(doc) {
    if (!eligible(doc) || !this.config().enabled || !this.vscode.workspace.isTrusted) return null;
    const generation=this.generation;
    const client=await this.ensure();
    if (!client || generation!==this.generation || !eligible(doc)) return null;
    const uri=doc.uri.toString(), text=doc.getText(), version=doc.version;
    if (Buffer.byteLength(text,"utf8")>MAX_SOURCE || uri.length>2048 ||
        !Number.isSafeInteger(version) || version<0 || version>2147483647) {
      this.close(doc);
      const warning=new this.vscode.Diagnostic(new this.vscode.Range(0,0,0,0),
        "Rivet editor analysis skipped: document, URI or version exceeds language-server limits.",
        this.vscode.DiagnosticSeverity.Information);
      warning.source="Rivet";
      this.diagnostics.set(doc.uri,[warning]);
      return null;
    }
    this.clearTimer(uri);
    let old=this.opened.get(uri);
    try {
      if (old && (old.doc!==doc || version<old.version)) {
        client.notify("textDocument/didClose",{textDocument:{uri}});
        this.opened.delete(uri);
        old=null;
      }
      if (!old) {
        if (this.opened.size>=MAX_OPEN) {
          const [oldUri,entry]=this.opened.entries().next().value;
          this.close(entry.doc);
          this.output.appendLine("Rivet analysis is limited to 16 buffers; evicted an inactive buffer.");
        }
        this.opened.set(uri,{doc,version});
        client.notify("textDocument/didOpen",{textDocument:{uri,languageId:"rivet",version,text}});
      } else {
        if(version>old.version)
          client.notify("textDocument/didChange",{textDocument:{uri,version},contentChanges:[{text}]});
        this.opened.delete(uri);
        this.opened.set(uri,{doc,version});
      }
      return client;
    } catch(error) { this.report(error,generation); return null; }
  }
  publish(params) {
    if (!params || typeof params.uri !== "string" || !Array.isArray(params.diagnostics)) return;
    const current=this.opened.get(params.uri);
    if (!current || current.doc.isClosed || params.version!==current.version ||
        params.version!==current.doc.version) return;
    const mapped=[];
    for(const item of params.diagnostics.slice(0,128)) {
      const r=range(this.vscode,current.doc,item?.range);
      if (!r || typeof item.message!=="string") continue;
      const severity=([this.vscode.DiagnosticSeverity.Error,this.vscode.DiagnosticSeverity.Warning,
        this.vscode.DiagnosticSeverity.Information,this.vscode.DiagnosticSeverity.Hint])[item.severity-1]
        ?? this.vscode.DiagnosticSeverity.Error;
      const d=new this.vscode.Diagnostic(r,item.message.slice(0,1000),severity);
      d.source="Rivet";
      if (typeof item.code==="string" || typeof item.code==="number")d.code=item.code;
      mapped.push(d);
    }
    this.diagnostics.set(current.doc.uri,mapped);
  }
  async symbols(doc,token) {
    if (token?.isCancellationRequested) return [];
    const generation=this.generation;
    const client=await this.sync(doc);
    if (!client || token?.isCancellationRequested) return [];
    const version=doc.version;
    try {
      const result=await client.request("textDocument/documentSymbol",{textDocument:{uri:doc.uri.toString()}});
      if (token?.isCancellationRequested || generation!==this.generation ||
          doc.isClosed || version!==doc.version || !Array.isArray(result)) return [];
      return result.slice(0,128).flatMap(item=>{
        const r=range(this.vscode,doc,item?.location?.range);
        if (!r || item?.location?.uri!==doc.uri.toString() || typeof item.name!=="string"
            || !Number.isInteger(item.kind) || item.kind<1 || item.kind>26) return [];
        return [new this.vscode.SymbolInformation(item.name,item.kind-1,
          item.containerName ?? "",new this.vscode.Location(doc.uri,r))];
      });
    } catch(error) {
      this.output.appendLine(String(error.message ?? error));
      return [];
    }
  }
  async restart() {
    const generation=++this.generation;
    const old=this.client;
    this.client=null;
    this.starting=null;
    this.blocked=false;
    for(const key of this.timers.keys()) this.clearTimer(key);
    this.opened.clear();
    this.diagnostics.clear();
    await old?.stop();
    if(generation!==this.generation) return;
    this.statusText(this.config().enabled?"idle":"disabled");
    const docs=this.vscode.workspace.textDocuments.filter(eligible);
    const active=this.vscode.window.activeTextEditor?.document;
    // Keep the most recently focused buffers, prioritizing the active document.
    for(const doc of docs.slice(-MAX_OPEN)) if(doc!==active) await this.sync(doc);
    if(eligible(active)) await this.sync(active);
  }
  install() {
    const v=this.vscode;
    this.context.subscriptions.push(
      v.workspace.onDidOpenTextDocument(doc=>{void this.sync(doc);}),
      v.workspace.onDidChangeTextDocument(event=>this.schedule(event.document)),
      v.workspace.onDidCloseTextDocument(doc=>this.close(doc)),
      v.workspace.onDidChangeConfiguration(event=>{
        if(event.affectsConfiguration("rivet"))void this.restart();
      }),
      v.window.onDidChangeActiveTextEditor(editor=>{
        this.statusText(this.blocked?"unavailable":this.client?.ready?this.config().mode:"idle");
        void this.sync(editor?.document);
      }),
      v.commands.registerCommand("rivet.restartServer",()=>this.restart()),
      v.commands.registerCommand("rivet.showServerOutput",()=>this.output.show(true)),
      v.languages.registerDocumentSymbolProvider({language:"rivet"},{
        provideDocumentSymbols:(doc,token)=>this.symbols(doc,token)
      })
    );
    void this.restart();
  }
  async dispose() {
    this.generation++;
    for(const timer of this.timers.values())clearTimeout(timer);
    this.timers.clear();
    const client=this.client;
    this.client=null;
    this.opened.clear();
    this.diagnostics.clear();
    await client?.stop();
  }
}
let active;
function activate(context) {
  const vscode=require("vscode");
  active=new Controller(vscode,context);
  active.install();
}
async function deactivate() { await active?.dispose();active=null; }
module.exports={activate,deactivate,Controller,eligible,settings};
