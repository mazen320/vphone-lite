//! Offline extraction and integrity checks for vphone-windows v0.5.50 only.
#![forbid(unsafe_code)]

mod compact;

use lzma_rust2::LzmaReader;
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File, Metadata},
    io::{self, Read, Write},
    path::Path,
    process::ExitCode,
};

const INSTALLER_SHA: &str = "33baf504453d89bdc8e7b70e317cbb9d088cf26ee1bb2e2b9055ea10b16f6c66";
const INSTALLER_BYTES: usize = 82_198_095;
const NSIS_STREAM: usize = 338_432 + 28 + 5; // PE stub + NSIS first header + LZMA properties
const STREAM_SIZE: u64 = 478_598_731;

fn check(ok: bool, message: &str) -> io::Result<()> {
    if ok {
        Ok(())
    } else {
        Err(io::Error::other(message.to_owned()))
    }
}

fn digest(hash: Sha256) -> String {
    use std::fmt::Write;
    let mut hex = String::with_capacity(64);
    for byte in hash.finalize() {
        write!(&mut hex, "{byte:02x}").unwrap();
    }
    hex
}

struct Entry {
    pos: u64,
    size: usize,
    hash: &'static str,
    name: &'static str,
}

impl Entry {
    fn runtime_size(&self) -> usize {
        if self.name == compact::NAME {
            compact::RESULT_SIZE
        } else {
            self.size
        }
    }
}

fn manifest() -> Vec<Entry> {
    // Only compiled-in names and offsets. No file paths from the installer.
    include_str!("../runtime.tsv")
        .lines()
        .map(|line| {
            let mut cols = line.split('\t');
            Entry {
                pos: cols.next().unwrap().parse().unwrap(),
                size: cols.next().unwrap().parse().unwrap(),
                hash: cols.next().unwrap(),
                name: cols.next().unwrap(),
            }
        })
        .collect()
}

fn metadata(path: &Path) -> io::Result<Metadata> {
    let info = fs::symlink_metadata(path)?;
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        check(
            info.file_attributes() & 0x400 == 0,
            "Reparse points are not allowed",
        )?;
    }
    check(!info.is_symlink(), "Links are not allowed")?;
    Ok(info)
}

fn empty_dir(path: &Path) -> io::Result<()> {
    fs::create_dir_all(path)?;
    check(metadata(path)?.is_dir(), "Expected an output folder")?;
    check(
        fs::read_dir(path)?.next().is_none(),
        "Output folder must be empty",
    )
}

fn new_file(root: &Path, entry: &Entry) -> io::Result<File> {
    let mut dir = root.to_path_buf();
    let mut parts = entry.name.split('/').peekable();
    while let Some(part) = parts.next() {
        dir.push(part);
        if parts.peek().is_some() {
            match fs::create_dir(&dir) {
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
                res => res?,
            }
            check(metadata(&dir)?.is_dir(), "Invalid output subfolder")?;
        }
    }
    File::create_new(dir)
}

fn installer(path: &Path) -> io::Result<Vec<u8>> {
    let mut file = File::open(path)?;
    let info = file.metadata()?;
    check(
        info.is_file() && info.len() == INSTALLER_BYTES as u64,
        "Expected the 82,198,095-byte vphone-windows v0.5.50 installer",
    )?;
    // Decode this same bounded buffer after hashing to avoid a file swap
    // between the verification and extraction passes.
    let mut bytes = vec![0; INSTALLER_BYTES];
    file.read_exact(&mut bytes)?;
    check(
        digest(Sha256::new_with_prefix(&bytes)) == INSTALLER_SHA,
        "Installer SHA-256 mismatch. Expected vphone-windows v0.5.50",
    )?;
    Ok(bytes)
}

fn unpack(source: &Path, root: &Path) -> io::Result<()> {
    println!("Checking v0.5.50 installer SHA-256");
    let bytes = installer(source)?;
    empty_dir(root)?;
    let entries = manifest();
    let mut reader =
        LzmaReader::new_with_props(&bytes[NSIS_STREAM..], STREAM_SIZE, 0x5d, 1 << 26, None)?;
    let mut pos = 0;
    println!("Extracting verified application files");
    // NSIS shares identical records. Decode each distinct record exactly once.
    for group in entries.chunk_by(|a, b| a.pos == b.pos) {
        let first = &group[0];
        let gap = first
            .pos
            .checked_sub(pos)
            .ok_or_else(|| io::Error::other("Offset mismatch"))?;
        if gap != 0 {
            check(
                io::copy(&mut reader.by_ref().take(gap), &mut io::sink())? == gap,
                "Short stream",
            )?;
        }
        let mut size = [0; 4];
        reader.read_exact(&mut size)?;
        check(
            u32::from_le_bytes(size) as usize == first.size,
            "NSIS record length mismatch",
        )?;
        pos = first.pos + 4 + first.size as u64;
        if first.name == compact::NAME {
            check(
                first.size == compact::SOURCE_SIZE && group.len() == 1,
                "Invalid emulator record",
            )?;
            println!("Compact emulator: retaining code and COFF symbols");
            compact::write(&mut reader, &mut new_file(root, first)?, first.hash)?;
        } else {
            check(first.size <= 10_000_000, "Oversized dependency")?;
            let mut data = vec![0u8; first.size];
            reader.read_exact(&mut data)?;
            let hash = digest(Sha256::new_with_prefix(&data));
            for entry in group {
                check(
                    entry.hash == hash && entry.size == data.len(),
                    "Dependency hash mismatch",
                )?;
                new_file(root, entry)?.write_all(&data)?;
            }
        }
    }
    Ok(())
}

fn verify(root: &Path) -> io::Result<()> {
    println!("Verifying runtime SHA-256 hashes");
    check(metadata(root)?.is_dir(), "Expected runtime folder")?;
    let entries = manifest();
    // Inspect the folders explicitly. A matching set of file hashes alone
    // would miss an extra DLL planted beside the executable.
    let mut dirs = vec![String::new()];
    while let Some(prefix) = dirs.pop() {
        for child in fs::read_dir(root.join(&prefix))? {
            let child = child?;
            let name = format!("{}{}", prefix, child.file_name().to_string_lossy());
            let info = metadata(&child.path())?;
            if info.is_dir() {
                let dir = format!("{name}/");
                check(
                    entries.iter().any(|e| e.name.starts_with(&dir)),
                    &format!("Unexpected folder {name}"),
                )?;
                dirs.push(dir);
            } else {
                check(
                    info.is_file() && entries.iter().any(|e| e.name == name),
                    &format!("Unexpected file {name}"),
                )?;
            }
        }
    }
    let mut buf = vec![0; 256 * 1024];
    for entry in &entries {
        let path = root.join(entry.name);
        let mut input = File::open(path)
            .map_err(|e| io::Error::new(e.kind(), format!("{} ({e})", entry.name)))?;
        let mut hasher = Sha256::new();
        let mut size = 0usize;
        loop {
            let read = input.read(&mut buf)?;
            if read == 0 {
                break;
            }
            size += read;
            check(
                size <= entry.runtime_size(),
                &format!("Wrong size for {}", entry.name),
            )?;
            hasher.update(&buf[..read]);
        }
        check(
            size == entry.runtime_size() && digest(hasher) == entry.hash,
            &format!("Runtime verification failed for {}", entry.name),
        )?;
    }
    println!("Verified {} files", entries.len());
    Ok(())
}

fn run() -> io::Result<()> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    match args.as_slice() {
        [cmd, input, output] if cmd == "unpack" => {
            unpack(Path::new(input), Path::new(output))?;
            verify(Path::new(output))
        }
        [cmd, dir] if cmd == "verify" => verify(Path::new(dir)),
        _ => Err(io::Error::other(
            "Usage: lite-engine unpack <installer> <empty-directory> | lite-engine verify <runtime-directory>",
        )),
    }
}

fn main() -> ExitCode {
    if let Err(error) = run() {
        eprintln!("{error}");
        ExitCode::FAILURE
    } else {
        ExitCode::SUCCESS
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    #[test]
    fn manifest_contains_only_pinned_relative_paths() {
        let entries = manifest();
        let mut paths = HashSet::new();
        for entry in &entries {
            assert!(paths.insert(entry.name.to_ascii_lowercase()));
            assert!(!entry.name.contains([':', '\\']));
            for part in entry.name.split('/') {
                assert!(!part.is_empty() && !part.ends_with(['.', ' ']));
            }
            assert_eq!(entry.hash.len(), 64);
            assert!(entry.hash.bytes().all(|b| b.is_ascii_hexdigit()));
        }
        assert_eq!(paths.len(), 195);
        assert_eq!(
            entries.iter().map(Entry::runtime_size).sum::<usize>(),
            180_628_714
        );
        let exe = entries.iter().find(|e| e.name == compact::NAME).unwrap();
        assert_eq!(
            exe.hash,
            "fac086ffb0f52e9773354997114ddb8c929d13ee5f571ffbbbc260b210d5cf31"
        );
    }

    #[test]
    fn shared_records_are_contiguous_and_consistent() {
        let entries = manifest();
        let mut position = 93_828;
        let mut count = 0;
        for group in entries.chunk_by(|a, b| a.pos == b.pos) {
            let first = &group[0];
            assert_eq!(position, first.pos);
            assert!(
                group
                    .iter()
                    .all(|e| e.hash == first.hash && e.size == first.size)
            );
            position += 4 + first.size as u64;
            count += 1;
        }
        assert_eq!(count, 185);
        assert_eq!(position, 478_297_488);
    }
}
