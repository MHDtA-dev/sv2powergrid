"""Two-pass Yosys flow with a memory budget before bit blasting."""
from pathlib import Path
import json
import logging
import re
import shutil
import subprocess
import tempfile

from .model import DesignError

PASSES = "read_verilog hierarchy proc flatten check opt memory_collect write_json read_json fsm memory_map techmap clean stat tee expose"


def execute(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace", check=False)
    if result.returncode:
        raise DesignError(f"{Path(args[0]).name} failed:\n{result.stdout[-2400:]}")
    return result.stdout


def doctor(executable="yosys"):
    path = shutil.which(executable)
    if not path:
        raise DesignError(f"Cannot find Yosys executable {executable!r}")
    path = str(Path(path).resolve())
    version = execute([path, "-V"]).strip()
    if not re.match(r"Yosys \d+\.\d+", version):
        raise DesignError(f"Unrecognized Yosys version: {version}")
    help_text = execute([path, "-Q", "-T", "-p", "; ".join("help " + p for p in PASSES.split())])
    if "No such command" in help_text or "Unknown help command" in help_text:
        raise DesignError("Yosys lacks a required synthesis pass: " +
                          next(l for l in help_text.splitlines() if "command" in l and ("Unknown" in l or "No such" in l)))
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "probe.v").write_text("module probe(input a,b,output y);assign y=a&b;endmodule")
        try:
            log = execute([path, "-Q", "-p", "read_verilog probe.v; techmap; abc -g AND"], tmp)
            abc = "ABC RESULTS" in log
        except DesignError:
            abc = False
    return {"executable": path, "version": version, "abc": abc}


def ident(value):
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9$]*", value):
        raise DesignError(f"Expected a simple HDL identifier, got {value!r}")
    return value


def path_arg(value):
    path = Path(value).resolve(strict=True).as_posix()
    if any(c in path for c in '"\r\n;\\'):
        raise DesignError(f"Unsupported character in path {path!r}")
    return f'"{path}"'


def binding(value):
    name, sep, val = value.partition("=")
    ident(name)
    if sep and not re.fullmatch(r"[-+a-zA-Z0-9_']+", val):
        raise DesignError(f"Unsupported macro or parameter value {val!r}")
    return name, val


def synthesize(files, top, work, deps, includes=(), defines=(), parameters=(), memory_limit=256,
               profile="balanced", memory="register", external=()):
    top = ident(top)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)

    def run(name, lines):
        script = work / (name + ".ys")
        script.write_text("\n".join(lines) + "\n")
        logging.info("Running Yosys stage %s", name)
        execute([deps["executable"], "-Q", "-l", name + ".log", "-s", script.name], work)

    opts = []
    for i, directory in enumerate(includes):
        source = Path(directory).resolve(strict=True)
        if not source.is_dir():
            raise DesignError(f"Missing include directory {source}")
        # A simple local alias also handles Yosys versions with unquoted -I parsing.
        alias = work / f"include_{i}"
        alias.symlink_to(source, target_is_directory=True)
        opts.append("-I" + alias.name)
    for value in defines:
        name, val = binding(value)
        opts.append("-D" + name + ("=" + val if val else ""))
    params = []
    for value in parameters:
        name, val = binding(value)
        if not val:
            raise DesignError("Specify parameters as NAME=VALUE")
        params.extend(["-chparam", name, val])
    run("elaborate", [" ".join(["read_verilog", "-sv", "-ppdump", *opts, *map(path_arg, files)]),
                      " ".join(["hierarchy", "-check", "-top", top, *params]),
                      "proc", "flatten", "check -assert", "memory_collect", "write_json elaborated.json"])
    preprocessed = re.findall(r"-- Verilog code after preprocessor --(.*?)-- END OF DUMP --",
                              (work/"elaborate.log").read_text(), re.S)
    for unit in preprocessed:
        code = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', " ", unit, flags=re.S)
        if re.search(r"'(?:[xz]\b|s?[bodh]\s*[0-9a-f_xz?]*[xz?])", code, re.I):
            raise DesignError("Explicit X/Z and wildcard literals require four-state semantics")
        if re.search(r"\b(?:casex|casez)\b|#\s*\d", code):
            raise DesignError("Wildcard cases and explicit delays are unsupported")
    modules = json.loads((work / "elaborated.json").read_text())["modules"]
    data = modules[top]
    expose = []
    for name in external:
        ident(name)
        attrs = modules.get(name, {}).get("attributes", {})
        if not int(attrs.get("blackbox", "0"), 2):
            raise DesignError(f"External module {name} requires an explicit black-box port declaration")
        expose.append(f"expose -evert {top}/t:{name}")
    if "limited support for tri-state logic" in (work/"elaborate.log").read_text():
        raise DesignError("Tri-state logic needs an explicit external interface")
    if any("init" in n.get("attributes", {}) for n in data["netnames"].values()):
        raise DesignError("Register power-up values are unsupported; use an explicit reset")
    bits = 0
    for c in data["cells"].values():
        if c["type"] in {"$mem", "$mem_v2"}:
            p = c["parameters"]
            bits += int(p["SIZE"], 2) * int(p["WIDTH"], 2)
            if not int(p["WR_PORTS"], 2) and any(v in "xz" for v in p["INIT"]):
                raise DesignError("Read-only memory must define every stored bit")
            if memory == "rom" and int(p["WR_PORTS"], 2):
                raise DesignError("ROM strategy requires read-only memory")
            if int(p["WR_PORTS"], 2) and any(v in "01" for v in p["INIT"]):
                raise DesignError("Initialized writable memory requires a power-up mechanism")
    if bits > memory_limit:
        raise DesignError(
            f"Memory expansion needs {bits} bits (limit {memory_limit}); reduce depth or expose a memory port")
    if bits:
        logging.warning("Mapping %d memory bits using %s strategy", bits, memory)
    gates = "AND,OR,NAND,NOR,XOR,XNOR,MUX"
    flow = ["read_json elaborated.json", *expose, "opt", "fsm", "opt", "memory_map", "opt", "techmap", "opt",
            "write_json optimized.json"]
    if deps["abc"]:
        flow.append("abc -g " + gates + (" -D 1" if profile == "min-depth" else ""))
    run("map", flow + ["clean", "check -assert", "tee -o statistics.txt stat", "write_json digital.json"])
