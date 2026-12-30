#!/usr/bin/env python3
"""Print the function containing each address (GhidraMCP, needs GHIDRA_MCP_ALLOW_SCRIPTS=1).

  containing.py ADDR... [--create]

With --create, an address outside any function gets a function created at the
nearest preceding FR prologue within 0x2000 bytes, including leading register saves.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gh

JAVA = """
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
public class McpContaining extends GhidraScript {
  private int word(Address a) throws Exception {
    if (!currentProgram.getMemory().contains(a, a.add(1))) return -1;
    return getShort(a) & 0xffff;
  }
  private boolean saved(int op) {
    return op >= 0x1704 && op <= 0x1708;
  }
  public void run() throws Exception {
    boolean create = %s;
    for (String s : "%s".split(",")) {
      var a = toAddr(Long.parseUnsignedLong(s, 16));
      Function f = getFunctionContaining(a);
      if (f == null && create) {
        for (long back = 0; back < 0x2000 && back <= a.getOffset() && f == null; back += 2) {
          var p = a.subtract(back);
          if (getFunctionContaining(p) != null) break;
          int op = word(p);
          if (op < 0) break;
          if (op == 0x1781 || (op >> 8) == 0x0f || (op >> 8) == 0x8f ||
              (saved(op) && word(p.add(2)) == 0x1781)) {
            // ENTER or STM1 may follow ST RP. Include both stack saves, e.g. 1049C14C.
            if (op != 0x1781 && p.getOffset() >= 2 && word(p.subtract(2)) == 0x1781 &&
                getFunctionContaining(p.subtract(2)) == null) p = p.subtract(2);
            if (word(p) == 0x1781 && p.getOffset() >= 2 && saved(word(p.subtract(2))) &&
                getFunctionContaining(p.subtract(2)) == null) p = p.subtract(2);
            disassemble(p);
            f = createFunction(p, null);
          }
        }
      }
      println(s + "\\t" + (f == null ? "-" : f.getEntryPoint() + "\\t" + f.getName()));
    }
  }
}
"""


def containing(addrs, create=False):
    hexes = ",".join(gh.hex_address(a) for a in addrs)
    if not hexes:
        return []
    out = json.loads(gh.post("run_script_inline", code=JAVA % ("true" if create else "false", hexes)))
    text = out.get("console_output", str(out))
    text = text.split("--- SCRIPT OUTPUT ---\n", 1)[-1].split("\n\n=== SCRIPT", 1)[0]
    rows = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            rows.append(parts)
    return rows


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--create"]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        raise SystemExit(0)
    for r in containing(args, "--create" in sys.argv):
        print("\t".join(r))
