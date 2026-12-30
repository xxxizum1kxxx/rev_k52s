// Configure K-5 IIs SRAM, SDRAM pools and IO, then apply names from a TSV file.
// @category K5IIs
import java.nio.file.Files;
import java.nio.file.Path;

import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;

public class SetupK5MemoryAndNames extends GhidraScript {
	private void ensureBlock(String name, long start, long length, boolean read, boolean write, boolean execute)
			throws Exception {
		Memory mem = currentProgram.getMemory();
		if (mem.getBlock(name) != null) {
			println("Block already exists: " + name);
			return;
		}
		Address addr = toAddr(start);
		if (mem.intersects(addr, addr.add(length - 1))) {
			println("Existing block overlaps " + name + " @ " + addr);
			return;
		}
		MemoryBlock block = mem.createUninitializedBlock(name, addr, length, false);
		block.setRead(read);
		block.setWrite(write);
		block.setExecute(execute);
		block.setVolatile(name.startsWith("IO_"));
		println(String.format("Created block %-10s @ 0x%08X size=0x%X", name, start, length));
	}

	@Override
	protected void run() throws Exception {
		ensureBlock("IO_LO", 0x00000000L, 0x00001000L, true, true, false);
		// Static kernel objects, stacks and the regions described at 0x106F1D90.
		ensureBlock("SRAM", 0x6A000000L, 0x00030000L, true, true, false);
		ensureBlock("SDRAM_POOLS", 0x80200000L, 0x00700000L, true, true, false);
		ensureBlock("SDRAM_WORK", 0xC0000000L, 0x01000000L, true, true, false);
		ensureBlock("IO_HI", 0xFFF00000L, 0x00100000L, true, true, false);

		String[] args = getScriptArgs();
		if (args.length == 0) {
			println("No names TSV argument provided; skipping symbol import.");
			return;
		}
		Path namesFile = Path.of(args[0]);
		if (!Files.exists(namesFile)) {
			println("Names file not found: " + namesFile);
			return;
		}

		int renamed = 0;
		int created = 0;
		int dataLabels = 0;
		for (String raw : Files.readAllLines(namesFile)) {
			monitor.checkCancelled();
			String line = raw.trim();
			if (line.isEmpty() || line.startsWith("#")) {
				continue;
			}
			String[] parts = line.split("\\t");
			if (parts.length < 2 || parts[0].equals("-")) {
				continue;
			}
			long addrVal = Long.parseUnsignedLong(parts[0].replaceFirst("^0[xX]", ""), 16);
			String name = parts[1].trim();
			Address addr = toAddr(addrVal);
			if (!currentProgram.getMemory().contains(addr)) {
				continue;
			}
			// Data can decode as valid FR instructions. Do not disassemble tables
			// or rename an existing function that overlaps a user-defined label.
			// port_names.py retains the original six report columns.
			if ((parts.length >= 3 && "data".equals(parts[2].trim()))
					|| (parts.length >= 7 && "data".equals(parts[6].trim()))) {
				if (getFunctionContaining(addr) != null) {
					printerr("Existing function covers data at " + addr + " (" + name + ")");
					continue;
				}
				createLabel(addr, name, true, SourceType.USER_DEFINED);
				dataLabels++;
				continue;
			}
			if (getInstructionAt(addr) == null) {
				new DisassembleCommand(addr, null, true).applyTo(currentProgram, monitor);
			}
			Function fn = getFunctionAt(addr);
			if (fn == null) {
				fn = createFunction(addr, name);
				if (fn != null) {
					created++;
				}
			} else {
				fn.setName(name, SourceType.USER_DEFINED);
				renamed++;
			}
		}
		println("SetupK5MemoryAndNames: created=" + created + " renamed=" + renamed + " data=" + dataLabels);
	}
}
