"""Exercise real native preview assets and the installed compiler's C ABI.

Only temporary files, an ephemeral loopback listener and a local C compiler
are used. No external network service, source-tree imports or global changes.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import socket
import sys

from .accept_preview import require

LIBRARY_SOURCE = """fn square(x:i64):i64
    requires x>=0
    return x*x
end
fn divide(a:i64,b:i64):i64
    requires b!=0
    return idiv(a,b)
end
fn in_range(x:i64,low:i64,high:i64):bool
    requires low<=high
    return low<=x and x<=high
end
fn narrow(x:i64):u8
    return u8(x)
end
"""

# Independent native host: compile against the shipping header, then load
# the shipping binary and a new one built with the fresh wheel installation.
HOST = r'''#include "rivet-checked.h"
#include <stdio.h>
#ifdef _WIN32
#include <windows.h>
#define LIB HMODULE
#define OPEN(p) LoadLibraryA(p)
#define SYM(l,n) GetProcAddress(l,n)
#define CLOSE(l) FreeLibrary(l)
#else
#include <dlfcn.h>
#define LIB void *
#define OPEN(p) dlopen(p,RTLD_NOW|RTLD_LOCAL)
#define SYM(l,n) dlsym(l,n)
#define CLOSE(l) dlclose(l)
#endif
typedef int32_t (*square_type)(int64_t,int64_t*);
typedef int32_t (*divide_type)(int64_t,int64_t,int64_t*);
typedef int32_t (*range_type)(int64_t,int64_t,int64_t,uint8_t*);
typedef int32_t (*narrow_type)(int64_t,uint8_t*);
int main(int argc,char **argv) {
    if(argc!=2)return 10;
    LIB lib=OPEN(argv[1]); if(!lib)return 11;
    square_type square=(square_type)SYM(lib,"rivet_square");
    divide_type divide=(divide_type)SYM(lib,"rivet_divide");
    range_type range=(range_type)SYM(lib,"rivet_in_range");
    narrow_type narrow=(narrow_type)SYM(lib,"rivet_narrow");
    if(!square||!divide||!range||!narrow)return 12;
    int64_t out=17;
    /* Windows RPC headers define small as a macro. */
    uint8_t rv_result_byte=99;
    if(square(12,&out)!=RIVET_ABI_OK||out!=144)return 13;
    if(square(-1,&out)!=RIVET_ABI_TRAP||out!=144)return 14;
    if(square(INT64_MAX,&out)!=RIVET_ABI_TRAP||out!=144)return 15;
    if(divide(84,0,&out)!=RIVET_ABI_TRAP||out!=144)return 16;
    if(divide(84,2,&out)!=RIVET_ABI_OK||out!=42)return 17;
    if(square(1,NULL)!=RIVET_ABI_INVALID)return 18;
    if(range(5,0,10,&rv_result_byte)!=RIVET_ABI_OK||rv_result_byte!=1)return 19;
    if(range(5,10,0,&rv_result_byte)!=RIVET_ABI_TRAP||rv_result_byte!=1)return 20;
    if(narrow(256,&rv_result_byte)!=RIVET_ABI_TRAP||rv_result_byte!=1)return 21;
    if(narrow(255,&rv_result_byte)!=RIVET_ABI_OK||rv_result_byte!=255)return 22;
    if(square(8,&out)!=RIVET_ABI_OK||out!=64)return 23;
    CLOSE(lib); puts("native C host passed"); return 0;
}
'''


def accept_files(root, asset, run):
    data=bytes(range(256)) * 8193  # multiple 64 KiB chunks, embedded NUL/high bytes
    source=root/"source.bin"
    source.write_bytes(data)
    for name, expected, rejected, missing in (
        ("copy-cli", ["0"], 8, 5),
        ("recoverable-file", [str(len(data))], 4, 3),
        ("stream-copy", [str(len(data))], 1, 1),
    ):
        target=root/(name+".bin")
        run(asset(name),source,target,expected=expected)
        require(target.read_bytes()==data,f"{name} did not copy byte-for-byte")
        # Creation is exclusive. Even after a rejected call the old file
        # must still contain every byte and the missing destination not exist.
        run(asset(name),source,target,code=rejected)
        require(target.read_bytes()==data,f"{name} damaged existing output")
        absent=root/(name+"-absent.bin")
        run(asset(name),root/"missing.bin",absent,code=missing)
        require(not absent.exists(),f"{name} created output for missing input")
    require(source.read_bytes()==data,"Input was modified")
    return len(data)


def accept_abi(root, package, suffix, run, rivet, cc):
    library_suffix=".dll" if os.name=="nt" else ".dylib" if sys.platform=="darwin" else ".so"
    shipped=package/("rivet-checked"+library_suffix)
    library=root/("shipped"+library_suffix)
    shutil.copyfile(shipped,library)
    header=package/"rivet-checked.h"
    shutil.copyfile(header, root/"rivet-checked.h")
    source=root/"checked.rvt"
    source.write_text(LIBRARY_SOURCE,encoding="utf-8")
    exports=[item for name in ("square","divide","in_range","narrow") for item in ("--export",name)]
    # Read header text using universal line endings, as subprocess does.
    require(run(rivet,"abi-header",source,*exports)==header.read_text(encoding="utf-8"),
            "Installed compiler ABI header differs from packaged header")
    new_library=root/("installed"+library_suffix)
    compiler=shutil.which(cc) if cc else next((path for name in ("clang","gcc","cc") if (path:=shutil.which(name))),None)
    require(compiler, "C compiler required for native release acceptance")
    cmd=[rivet,"build-lib",source,*exports,"-o",new_library,"--cc",compiler]
    run(*cmd)
    original=hashlib.sha256(new_library.read_bytes()).digest()
    run(*cmd,code=1,contains="Output already exists")
    require(hashlib.sha256(new_library.read_bytes()).digest()==original,"Rejected library build changed binary")
    host=root/"host.c"
    host.write_text(HOST,encoding="utf-8")
    executable=root/("abi-host"+suffix)
    flags=["-ldl"] if sys.platform.startswith("linux") else []
    run(compiler,"-std=c11","-O2",host,"-o",executable,*flags)
    for item in (library,new_library):
        # Relative ASCII path from the isolated working directory; do not
        # search the global library path or original checkout.
        local=(".\\" if os.name=="nt" else "./")+item.name
        run(executable,local,expected=["native C host passed"])


def accept_loopback(asset,run):
    request=b"Rivet native loopback"
    response=b"Rivet loopback verified"
    def serve(listener):
        with listener.accept()[0] as peer:
            peer.settimeout(10)
            received=bytearray()
            while True:
                data=peer.recv(1024)
                if not data:
                    break
                received.extend(data)
                require(len(received)<=len(request),"Unexpected TCP request size")
            require(received==request,"Native client request differs")
            # Split response to check that clients handle multiple reads.
            peer.sendall(response[:7])
            peer.sendall(response[7:])
    for name in ("tcp-client","tcp-stream"):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            listener.settimeout(10)
            port=listener.getsockname()[1]
            with ThreadPoolExecutor(max_workers=1) as pool:
                server=pool.submit(serve,listener)
                run(asset(name),"127.0.0.1",port,request.decode("ascii"),expected=[response.decode("ascii")])
                server.result(timeout=12)

def accept_udp(asset,run):
    request=b"Rivet native datagram"
    response=b"Rivet UDP verified"
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
        peer.bind(("127.0.0.1",0))
        peer.settimeout(10)
        def serve():
            data, remote=peer.recvfrom(65536)
            require(data==request,"UDP request differs")
            peer.sendto(response,remote)
        with ThreadPoolExecutor(max_workers=1) as pool:
            server=pool.submit(serve)
            run(asset("udp-client"),"127.0.0.1",peer.getsockname()[1],request.decode("ascii"),
                expected=[response.decode("ascii")])
            server.result(timeout=12)


def accept_systems(root, package, suffix, run, rivet, cc):
    def asset(name):
        return package/("rivet-"+name+suffix)
    copied=accept_files(root,asset,run)
    accept_abi(root,package,suffix,run,rivet,cc)
    accept_loopback(asset,run)
    accept_udp(asset,run)
    # Compile and execute timing through the clean installed wheel.  The
    # fixed boolean results do not require an exact platform clock value.
    source=root/"timing.rvt"
    source.write_text("""let start=monotonic_ms()
let elapsed=sleep_ms(20)
say elapsed>=20
say monotonic_ms()-start>=elapsed
say sleep_ms(0)
say unix_time_ms()>0
""",encoding="utf-8")
    timing=root/("timing"+suffix)
    run(rivet,"build",source,"-o",timing)
    run(timing,expected=["true","true","0","true"])
    source=root/"environment.rvt"
    source.write_text("""let key=bytes_from("RIVET_PREVIEW_FIXTURE")
let out=bytes_from("prior")
say env_read(&key,&mut out,2)==EnvStatus.TooLarge
say_utf8(&out)
say env_read(&key,&mut out,8)==EnvStatus.Ok
say_utf8(&out)
""",encoding="utf-8")
    binary=root/("environment"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","prior","true","verified"],
        env_overrides={"RIVET_PREVIEW_FIXTURE":"verified"})
    # Metadata of an explicit temporary fixture, no contents opened by Rivet.
    (root/"metadata-fixture.bin").write_bytes(b"metadata")
    source=root/"metadata.rvt"
    source.write_text("""let path=bytes_from("metadata-fixture.bin")
let size=-1
say path_info(&path,&mut size)==PathStatus.RegularFile
say size
let absent=bytes_from("metadata-absent.bin")
say path_info(&absent,&mut size)==PathStatus.Missing
say size
""",encoding="utf-8")
    binary=root/("metadata"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","8","true","8"])
    fixture=root/"directory-fixture"
    fixture.mkdir()
    (fixture/"abc").write_bytes(b"not read")
    source=root/"directory.rvt"
    source.write_text("""let path=bytes_from("directory-fixture")
let names=bytes_from("prior")
say dir_list(&path,&mut names,3)==DirStatus.TooLarge
say_utf8(&names)
say dir_list(&path,&mut names,4)==DirStatus.Ok
say len(names)
say names[0]
say names[1]
say names[2]
say names[3]
""",encoding="utf-8")
    binary=root/("directory"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","prior","true","4","97","98","99","0"])
    # Feed the exact listed name back to the installed compiler's native APIs.
    folder=root/"資料🌍"
    folder.mkdir()
    (folder/"β😀.txt").write_bytes(b"native")
    source=root/"path-encoding.rvt"
    source.write_text("""let path=bytes_from("資料🌍")
let names=buffer(0)
say dir_list(&path,&mut names,128)==DirStatus.Ok
let name=slice_bytes(&names,0,len(names)-1)
let slash=bytes_from("/")
append_bytes(&mut path,&slash)
append_bytes(&mut path,&name)
let size=-1
say path_info(&path,&mut size)==PathStatus.RegularFile
say size
let data=buffer(0)
say try_read_file(&path,&mut data,6)==FileStatus.Ok
say_utf8(&data)
let output=bytes_from("資料🌍/コピー😀")
say copy_file_new(&path,&output,6)==FileStatus.Ok
say try_write_file_new(&output,&data)==FileStatus.OutputCreate
""",encoding="utf-8")
    binary=root/("path-encoding"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","true","6","true","native","true","true"])
    require((folder/"コピー😀").read_bytes()==b"native","native Unicode path roundtrip")
    # Both the shipped executable and the newly installed compiler must
    # accept Unicode filenames supplied as real subprocess arguments.
    cli_source=folder/"β😀 input.bin"
    cli_source.write_bytes(b"\x00\xffnative")
    cli_target=folder/"नया copy.bin"
    run(asset("copy-cli"),cli_source,cli_target,expected=["0"])
    require(cli_target.read_bytes()==cli_source.read_bytes(),"shipped Unicode CLI copy")
    cli_target.write_bytes(b"preserve")
    run(asset("copy-cli"),cli_source,cli_target,code=8,expected=["8"])
    require(cli_target.read_bytes()==b"preserve","exclusive Unicode CLI output")
    source=root/"unicode-argv.rvt"
    source.write_text("""say arg_count()
let a=arg_bytes(0)
let b=arg_bytes(1)
let empty=arg_bytes(2)
say len(empty)
say copy_file_new(&a,&b,64)==FileStatus.Ok
""",encoding="utf-8")
    binary=root/("unicode-argv"+suffix)
    run(rivet,"build",source,"-o",binary)
    installed_target=folder/" नया installed.bin"
    run(binary,cli_source,installed_target,"",expected=["3","0","true"])
    require(installed_target.read_bytes()==cli_source.read_bytes(),"installed Unicode CLI copy")
    # Independent data and positions from the installed native compiler.
    fixture=root/"position-fixture.bin"
    fixture.write_bytes(b"abcDEFghi")
    source=root/"position.rvt"
    source.write_text("""let path=bytes_from("position-fixture.bin")
let h=file_handle()
let p:i64=-1
let data=buffer(0)
say file_open_read(&path,&mut h)==HandleStatus.Ok
say file_seek(&mut h,3)==FilePositionStatus.Ok
say file_read(&mut h,&mut data,3)==HandleStatus.Ok
say_utf8(&data)
say file_tell(&mut h,&mut p)==FilePositionStatus.Ok
say p
say file_seek(&mut h,4294967313)==FilePositionStatus.Ok
say file_tell(&mut h,&mut p)==FilePositionStatus.Ok
say p
say file_read(&mut h,&mut data,1)==HandleStatus.Eof
say file_seek(&mut h,0)==FilePositionStatus.Ok
say file_read(&mut h,&mut data,3)==HandleStatus.Ok
say_utf8(&data)
say file_close(&mut h)==HandleStatus.Ok
""",encoding="utf-8")
    binary=root/("position"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","true","true","DEF","true","6","true","true",
                         "4294967313","true","true","true","abc","true"])
    require(fixture.read_bytes()==b"abcDEFghi","read-only random access changed input")
    # Execute the actual OS provider through the freshly installed compiler.
    # No random material is printed; inspect exact lengths and a diversity smoke check.
    source=root/"entropy.rvt"
    source.write_text("""let a=bytes_from("prior")
let b=buffer(0)
say random_bytes(&mut a,65537)==RandomStatus.InvalidLimit
say_utf8(&a)
say random_bytes(&mut a,513)==RandomStatus.Ok
say random_bytes(&mut b,513)==RandomStatus.Ok
say len(a)
say len(b)
let different=false
for i in 0..len(a)
    if a[i]!=b[i]
        different=true
    end
end
say different
say random_bytes(&mut a,0)==RandomStatus.Ok
say len(a)
""",encoding="utf-8")
    binary=root/("entropy"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","prior","true","true","513","513","true","true","0"])
    # Independent file-format fixture: decode a fixed header, transform it
    # in borrowed byte views and verify exact native output bytes.
    fixture=root/"binary-fields-input.bin"
    fixture.write_bytes(bytes.fromhex("a51234785634125a"))
    source=root/"binary-fields.rvt"
    source.write_text("""let input=bytes_from("binary-fields-input.bin")
let output=bytes_from("binary-fields-output.bin")
let data=read_file(&input,8)
say load_u16_be(&data,1)
say load_u32_le(view(&data,3,7),0)
if true
    let fields=view(&mut data,1,7)
    say store_u16_le(&mut fields,0,u16(4660))
    say store_u32_be(&mut fields,2,u32(305419896))
end
say write_file_new(&output,&data)
""",encoding="utf-8")
    binary=root/("binary-fields"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["4660","305419896","2","4","8"])
    require(fixture.read_bytes()==bytes.fromhex("a51234785634125a"),"binary fields changed input file")
    require((root/"binary-fields-output.bin").read_bytes()==bytes.fromhex("a53412123456785a"),
            "installed native binary encoding differs from independent oracle")
    # Independent signed-minimum and negative-zero file fixture; convert
    # byte order with the installed compiler and verify all eight-byte fields.
    fixture=root/"wide-fields-input.bin"
    fixture.write_bytes(bytes.fromhex("800000000000000000000000000000800000000000000001"))
    source=root/"wide-fields.rvt"
    source.write_text("""let input=bytes_from("wide-fields-input.bin")
let output=bytes_from("wide-fields-output.bin")
let data=read_file(&input,24)
let n=load_i64_be(&data,0)
let zero=load_f64_le(&data,8)
let tiny=load_f64_be(view(&data,16,24),0)
say n
say store_i64_le(&mut data,0,n)
say store_f64_be(&mut data,8,zero)
say store_f64_le(view(&mut data,16,24),0,tiny)
say write_file_new(&output,&data)
""",encoding="utf-8")
    binary=root/("wide-fields"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["-9223372036854775808","8","8","8","24"])
    require(fixture.read_bytes()==bytes.fromhex("800000000000000000000000000000800000000000000001"),
            "wide fields changed input file")
    require((root/"wide-fields-output.bin").read_bytes()==bytes.fromhex("000000000000008080000000000000000100000000000000"),
            "installed native signed/finite 64-bit encoding differs from independent oracle")
    # Binary search on an installed compiler, with NUL and high bytes.
    fixture=root/"byte-search-input.bin"
    fixture.write_bytes(bytes.fromhex("00ff0080ff0080ff"))
    source=root/"byte-search.rvt"
    source.write_text("""let input=bytes_from("byte-search-input.bin")
let data=read_file(&input,8)
let pattern=view(&data,2,5)
say bytes_find(&data,&pattern,0)
say bytes_find(&data,&pattern,3)
say bytes_find(&data,&pattern,6)
say bytes_equal(&pattern,view(&data,5,8))
say bytes_compare(view(&data,0,1),view(&data,1,2))
say bytes_starts_with(&data,&pattern)
say bytes_ends_with(&data,&pattern)
""",encoding="utf-8")
    binary=root/("byte-search"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["2","5","-1","true","-1","false","true"])
    require(fixture.read_bytes()==bytes.fromhex("00ff0080ff0080ff"),"byte search changed input file")
    # Unicode fixture with independent byte and scalar expectations.
    fixture=root/"utf8-input.bin"
    fixture.write_bytes(bytes.fromhex("0041e0a4a8f09f8c8d"))
    source=root/"utf8-search.rvt"
    source.write_text("""let path=bytes_from("utf8-input.bin")
let data=read_file(&path,9)
say utf8_validate(&data)
say utf8_count(&data)
let cp=-1
let next=-1
let pos=0
while pos<len(data)
    say utf8_decode(&data,pos,&mut cp,&mut next)==Utf8Status.Ok
    say cp
    say next
    pos=next
end
say utf8_decode(&data,pos,&mut cp,&mut next)==Utf8Status.End
say cp
say next
""",encoding="utf-8")
    binary=root/("utf8-search"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","4","true","0","1","true","65","2","true","2344","5",
                         "true","127757","9","true","127757","9"])
    require(fixture.read_bytes()==bytes.fromhex("0041e0a4a8f09f8c8d"),"UTF-8 decoding changed input file")
    # Encode independent Unicode scalar values into an exact native file.
    source=root/"utf8-encode.rvt"
    source.write_text("""let data=buffer(9)
let output=bytes_from("utf8-encoded.bin")
say utf8_width(127757)
say utf8_store(&mut data,0,0)
say utf8_store(&mut data,1,65)
say utf8_store(view(&mut data,2,5),0,2344)
say utf8_store(view(&mut data,5,9),0,127757)
say utf8_validate(&data)
say write_file_new(&output,&data)
""",encoding="utf-8")
    binary=root/("utf8-encode"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["4","1","1","3","4","true","9"])
    require((root/"utf8-encoded.bin").read_bytes()==bytes.fromhex("0041e0a4a8f09f8c8d"),
            "installed Unicode scalar encoding differs from independent oracle")
    # Parse the signed minimum from a real file, format in decimal and
    # binary, and verify exact file bytes from the installed compiler.
    fixture=root/"integer-input.txt"
    fixture.write_bytes(b"-8000000000000000")
    source=root/"integer-text.rvt"
    source.write_text("""let path=bytes_from("integer-input.txt")
let data=read_file(&path,17)
let value=0
say parse_i64(&data,16,&mut value)==IntParseStatus.Ok
say value
let output=buffer(i64_text_width(value,2))
say format_i64(&mut output,0,value,2)
let dest=bytes_from("integer-output.txt")
say write_file_new(&dest,&output)
let dec=buffer(i64_text_width(value,10))
say format_i64(&mut dec,0,value,10)
say_utf8(&dec)
""",encoding="utf-8")
    binary=root/("integer-text"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["true","-9223372036854775808","65","65","20","-9223372036854775808"])
    require((root/"integer-output.txt").read_bytes()==b"-1"+b"0"*63,
            "installed integer text encoding differs from independent oracle")
    require(fixture.read_bytes()==b"-8000000000000000","integer parsing changed input")
    # Real direct child launch from the freshly installed compiler.
    # No shell, literal argument containing spaces and metacharacters.
    child_source=root/"process-child.rvt"
    child_source.write_text("""let path=bytes_from("process-output.txt")
let data=arg_bytes(0)
write_file_new(&path,&data)
exit_status(37)
""",encoding="utf-8")
    child=root/("process child"+suffix)
    run(rivet,"build",child_source,"-o",child)
    source=root/"process-parent.rvt"
    source.write_text("""let path=arg_bytes(0)
let args:Vec[bytes]=vec()
let data=bytes_from("literal ; & argument")
push(&mut args,move(data))
let code=-1
say process_run(&path,&args,10000,&mut code)==ProcessStatus.Ok
say code
""",encoding="utf-8")
    binary=root/("process-parent"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,child,expected=["true","37"])
    require((root/"process-output.txt").read_bytes()==b"literal ; & argument",
            "installed native process argv differs from independent bytes")
    # Actual joined producer/consumer over native bounded FIFO.
    source=root/"channel.rvt"
    source.write_text("""fn producer(c:&ChannelI64,n:i64):i64
    for i in 0..n
        if channel_send(&c,i,5000)!=ChannelStatus.Ok
            return -1
        end
    end
    channel_close(&c)
    return n
end
fn consumer(c:&ChannelI64,n:i64):i64
    let total=0
    let value=-1
    for i in 0..n
        if channel_receive(&c,5000,&mut value)!=ChannelStatus.Ok or value!=i
            return -1
        end
        total=total+value
    end
    return total
end
let c=channel_i64(8)
let pair=channel_pair(&c,producer,2000,consumer,2000)
say pair[0]
say pair[1]
let value=17
say channel_receive(&c,0,&mut value)==ChannelStatus.Closed
say value
""",encoding="utf-8")
    binary=root/("channel"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["2000","1999000","true","17"])
    # Actual multi-worker channel group from the installed compiler.
    source=root/"channel-group.rvt"
    source.write_text("""fn worker(c:&ChannelI64,role:i64):i64
    if role>=0
        for i in 0..100
            if channel_send(&c,role*100+i,5000)!=ChannelStatus.Ok
                return -1
            end
        end
        return 100
    end
    let total=0
    let value=-1
    for i in 0..100
        if channel_receive(&c,5000,&mut value)!=ChannelStatus.Ok
            return -1
        end
        total=total+value
    end
    return total
end
let c=channel_i64(4)
let args=[0,1,-1,-2]
let outputs=channel_group(&c,worker,view(&args,0,4))
say outputs[0]
say outputs[1]
say outputs[2]+outputs[3]
""",encoding="utf-8")
    binary=root/("channel-group"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,expected=["100","100","19900"])
    # Owned direct child handle from the freshly installed compiler.
    child_source=root/"owned-child.rvt"
    child_source.write_text("exit_status(42)\n",encoding="utf-8")
    child=root/("owned child"+suffix)
    run(rivet,"build",child_source,"-o",child)
    source=root/"owned-process.rvt"
    source.write_text("""let path=arg_bytes(0)
let args:Vec[bytes]=vec()
let h=process_handle()
let code=-1
say process_start(&mut h,&path,&args)==ProcessState.Ok
say process_is_open(&h)
say process_wait(&mut h,10000,&mut code)==ProcessState.Ok
say code
say process_is_open(&h)
say process_poll(&mut h,&mut code)==ProcessState.Closed
""",encoding="utf-8")
    binary=root/("owned-process"+suffix)
    run(rivet,"build",source,"-o",binary)
    run(binary,child,expected=["true","true","true","42","false","true"])
    run(asset("foreign-scalar"),expected=["42","5","true","7"])
    run(asset("foreign-bytes"),expected=["2","42","0","21","21","0"])
    print(f"PASS: three real file utilities copied {copied} bytes each; exclusive outputs; "
          "shipping and freshly installed compiler C ABI, both TCP loopback clients, UDP loopback client, installed native timing, environment, path metadata, directory listing, Unicode path roundtrip, Unicode CLI copy and 64-bit random-access file reads and native OS entropy and checked binary fields and signed/finite 64-bit fields and binary substring search and Unicode scalar decoding and encoding and checked integer text conversion and direct child process execution and joined FIFO channels and multi-worker channel groups and owned child process handles, two foreign adapters.")
