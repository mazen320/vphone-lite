//! Reproduce llvm-objcopy --strip-debug for one SHA-pinned v0.5.50 image.
//! The layout is fixed. There is deliberately no general PE rewriting API.
use crate::{check, digest};
use sha2::{Digest, Sha256};
use std::io::{self, Read, Write};

pub const NAME: &str = "bin/qemu-system-aarch64.exe";
pub const SOURCE_SIZE: usize = 394_787_328;
pub const RESULT_SIZE: usize = 96_969_728;
const EXE_SHA: &str = "5e59fb1be383a1c596e51391a0593ae057441d89fde0b7c0e1365d5322b80ffe";
const DEBUG_START: usize = 74_027_520;
const COFF_START: usize = 371_845_120;
const STRINGS: usize = 248_567 * 18; // COFF symbols, all without auxiliary entries.
const REMOVED: &[u8] = b".debug_abbrev\0.debug_aranges\0.debug_ranges\0.debug_str\0.debug_info\0.debug_line\0.debug_loc\0";

fn compact_symbols(coff: &mut [u8]) -> io::Result<()> {
    let (symbols, strings) = coff.split_at_mut(STRINGS);
    check(strings[4..].starts_with(REMOVED), "Unexpected COFF strings")?;
    let delta = REMOVED.len() as u32;
    for sym in symbols.as_chunks_mut::<18>().0 {
        check(sym[17] == 0, "Unexpected COFF auxiliary record")?;
        if sym[..4] == [0; 4] {
            let offset = u32::from_le_bytes(sym[4..8].try_into().unwrap());
            check(offset >= 4 + delta, "Unexpected COFF long name")?;
            sym[4..8].copy_from_slice(&(offset - delta).to_le_bytes());
        }
    }
    let length = u32::from_le_bytes(strings[..4].try_into().unwrap());
    check(length == 18_467_596, "Unexpected COFF table size")?;
    strings[..4].copy_from_slice(&(length - delta).to_le_bytes());
    strings.copy_within(4 + REMOVED.len().., 4);
    strings[(length - delta) as usize..].fill(0);
    Ok(())
}

pub fn write(reader: &mut impl Read, writer: &mut impl Write, expected: &str) -> io::Result<()> {
    // The caller has already authenticated the complete installer in memory.
    let mut source = Sha256::new();
    let mut result = Sha256::new();
    let mut header = [0; 1024];
    reader.read_exact(&mut header)?;
    source.update(header);
    header[126..128].copy_from_slice(&8u16.to_le_bytes()); // NumberOfSections
    header[132..136].copy_from_slice(&(DEBUG_START as u32).to_le_bytes()); // PointerToSymbolTable
    header[152..156].copy_from_slice(&0x01a34600u32.to_le_bytes()); // SizeOfInitializedData
    header[200..204].copy_from_slice(&0x047cd000u32.to_le_bytes()); // SizeOfImage
    header[704..984].fill(0); // Seven 40-byte DWARF section headers
    writer.write_all(&header)?;
    result.update(header);

    // Keep the loaded section bytes and their offsets identical. Hash and discard
    // the debug data as it streams past, without ever writing it to disk.
    let mut buf = vec![0u8; 256 * 1024];
    let mut position = header.len();
    for stop in [DEBUG_START, COFF_START] {
        while position < stop {
            let count = buf.len().min(stop - position);
            let chunk = &mut buf[..count];
            reader.read_exact(chunk)?;
            source.update(&*chunk);
            if stop == DEBUG_START {
                writer.write_all(chunk)?;
                result.update(&*chunk);
            }
            position += count;
        }
    }
    let mut coff = vec![0; SOURCE_SIZE - COFF_START];
    reader.read_exact(&mut coff)?;
    source.update(&coff);
    check(
        digest(source) == EXE_SHA,
        "Unexpected original emulator hash",
    )?;
    compact_symbols(&mut coff)?;
    result.update(&coff);
    check(digest(result) == expected, "Compact emulator hash mismatch")?;
    writer.write_all(&coff)
}
