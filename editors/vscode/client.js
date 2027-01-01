"use strict";
const { spawn } = require("node:child_process");
const { EventEmitter } = require("node:events");
const path = require("node:path");
const fs = require("node:fs");

const MAX_FRAME = 512 * 1024;
const MAX_HEADER = 4096;
const MAX_SOURCE = 64 * 1024;
const MAX_PENDING = 64;

class FrameParser {
  constructor(onMessage) {
    this.onMessage = onMessage;
    this.buffer = Buffer.alloc(0);
    this.length = null;
  }
  push(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    while (true) {
      if (this.length === null) {
        const end = this.buffer.indexOf("\r\n\r\n");
        if (end === -1) {
          if (this.buffer.length > MAX_HEADER) throw Error("Invalid LSP header");
          return;
        }
        if (end + 4 > MAX_HEADER) throw Error("Invalid LSP header");
        const lines = this.buffer.subarray(0, end).toString("ascii").split("\r\n");
        const fields = new Map();
        for (const line of lines) {
          const colon = line.indexOf(":");
          if (colon <= 0) throw Error("Invalid LSP header");
          const key = line.slice(0,colon).trim().toLowerCase();
          if (!key || fields.has(key)) throw Error("Duplicate LSP header");
          fields.set(key, line.slice(colon+1).trim());
        }
        const value = fields.get("content-length") ?? "";
        if (!/^\d{1,7}$/.test(value)) throw Error("Invalid LSP Content-Length");
        this.length = Number(value);
        if (this.length < 1 || this.length > MAX_FRAME) throw Error("LSP frame exceeds limit");
        this.buffer = this.buffer.subarray(end+4);
      }
      if (this.buffer.length < this.length) return;
      const body = this.buffer.subarray(0,this.length);
      this.buffer = this.buffer.subarray(this.length);
      this.length = null;
      const result = JSON.parse(body.toString("utf8"));
      if (!result || typeof result !== "object" || Array.isArray(result) || result.jsonrpc !== "2.0") {
        throw Error("Invalid LSP response");
      }
      this.onMessage(result);
    }
  }
}
function frame(message) {
  const data = Buffer.from(JSON.stringify(message),"utf8");
  if (!data.length || data.length > MAX_FRAME) throw Error("LSP message exceeds frame limit");
  return Buffer.concat([Buffer.from(`Content-Length: ${data.length}\r\n\r\n`,"ascii"),data]);
}

// Never run a shell. The default imports only an installed module in isolated Python.
// An explicit machine-scoped checkout path is the sole source-based alternative.
function launchSpec({ pythonPath, sourceDirectory, workingDirectory }) {
  if (typeof pythonPath !== "string" || !pythonPath.trim() || pythonPath.includes("\0"))
    throw Error("Set rivet.pythonPath to a Python executable, not a command line.");
  if (typeof sourceDirectory !== "string" || sourceDirectory.includes("\0"))
    throw Error("Invalid rivet.sourceDirectory.");
  let args = ["-I", "-m", "rivet.lsp"];
  if (sourceDirectory) {
    if (!path.isAbsolute(sourceDirectory) ||
        !fs.statSync(path.join(sourceDirectory,"rivet","lsp.py"),{throwIfNoEntry:false})?.isFile())
      throw Error("Set rivet.sourceDirectory to a trusted absolute Rivet checkout containing rivet/lsp.py.");
    args = ["-I","-c","import sys; sys.path.insert(0, sys.argv[1]); from rivet.lsp import main; raise SystemExit(main())",sourceDirectory];
  }
  // Relative paths involving a directory cannot be substituted by workspace code.
  if (!path.isAbsolute(pythonPath) && /[\\/]/.test(pythonPath))
    throw Error("Use an absolute rivet.pythonPath or an executable name on PATH.");
  return { command:pythonPath, args, options:{cwd:workingDirectory, shell:false, windowsHide:true, stdio:["pipe","pipe","pipe"]} };
}

class LspClient extends EventEmitter {
  constructor(options) {
    super();
    this.options=options;
    this.nextId=1;
    this.pending=new Map();
    this.closed=false;
    this.stopping=false;
    this.ready=false;
    this.child=null;
    this.ended=null;
  }
  start() {
    if(this.closed || this.stopping) throw Error("Rivet client stopped before initialization.");
    const {command,args,options}=launchSpec(this.options);
    this.child=spawn(command,args,options);
    this.ended=new Promise(resolve=>this.child.once("close",resolve));
    const receiver=new FrameParser(message=>this.receive(message));
    this.child.stdout.on("data",chunk=>{
      try { receiver.push(chunk); }
      catch (error) { this.fail(error); }
    });
    this.child.stderr.on("data",chunk=>this.emit("stderr",chunk.toString("utf8")));
    this.child.stdin.on("error",error=>this.fail(error));
    this.child.on("error",error=>this.fail(error));
    this.child.on("close",(code,signal)=>{
      this.closed=true;
      this.ready=false;
      this.rejectPending(Error(`Rivet language server exited (${code ?? signal ?? "unknown"}).`));
      if (!this.stopping) this.emit("failure",Error("Rivet language server stopped. See Rivet output for details."));
    });
    return this.request("initialize",{
      processId:process.pid,
      rootUri:null,
      capabilities:{general:{positionEncodings:["utf-16"]},textDocument:{documentSymbol:{hierarchicalDocumentSymbolSupport:false}}},
      initializationOptions:{mode:this.options.mode}
    }).then(result=>{
      if (this.closed || this.stopping) throw Error("Rivet language server closed during initialization.");
      if (!result?.capabilities?.documentSymbolProvider ||
          result.capabilities.textDocumentSync?.change !== 1)
        throw Error("Incompatible Rivet language server. Install a supported compiler preview.");
      this.notify("initialized",{});
      this.ready=true;
      return result;
    }).catch(error=>{ this.fail(error); throw error; });
  }
  receive(message) {
    if (message.method && Object.hasOwn(message,"id")) {
      this.send({jsonrpc:"2.0",id:message.id,error:{code:-32601,message:"Client method not supported"}});
    } else if (message.method === "textDocument/publishDiagnostics") {
      this.emit("diagnostics",message.params);
    } else if (this.pending.has(message.id)) {
      const entry=this.pending.get(message.id);
      this.pending.delete(message.id);
      clearTimeout(entry.timer);
      if (message.error) entry.reject(Error(String(message.error.message ?? "LSP request failed")));
      else entry.resolve(message.result);
    }
  }
  send(message) {
    if (this.closed || !this.child?.stdin.writable) throw Error("Rivet language server is unavailable.");
    this.child.stdin.write(frame(message));
  }
  notify(method,params) { this.send({jsonrpc:"2.0",method,params}); }
  request(method,params={},ms=8000) {
    if (this.pending.size >= MAX_PENDING) return Promise.reject(Error("Too many pending Rivet requests."));
    const id=this.nextId++;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{
        this.pending.delete(id);
        reject(Error(`Rivet language server timed out during ${method}.`));
      },ms);
      this.pending.set(id,{resolve,reject,timer});
      try { this.send({jsonrpc:"2.0",id,method,params}); }
      catch (error) { clearTimeout(timer); this.pending.delete(id); reject(error); }
    });
  }
  rejectPending(error) {
    for (const entry of this.pending.values()) {
      clearTimeout(entry.timer);
      entry.reject(error);
    }
    this.pending.clear();
  }
  fail(error) {
    if (this.closed) return;
    this.closed=true;
    this.ready=false;
    this.rejectPending(error);
    if (!this.stopping) this.emit("failure",error);
    this.child?.kill();
  }
  async stop() {
    this.stopping=true;
    this.ready=false;
    if (!this.child || this.closed) return;
    try {
      await this.request("shutdown",{},1000);
      this.notify("exit",{});
      this.child.stdin.end();
    } catch {} // an unresponsive or exited child is killed below
    let timer;
    await Promise.race([this.ended,new Promise(resolve=>{timer=setTimeout(resolve,500)})]);
    clearTimeout(timer);
    if (!this.closed) this.child.kill();
    this.closed=true;
    this.rejectPending(Error("Rivet language server stopped."));
  }
}

module.exports={FrameParser,frame,launchSpec,LspClient,MAX_FRAME,MAX_SOURCE};
