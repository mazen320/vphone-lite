use std::{
    env, fs,
    path::{Path, PathBuf},
    process::{self, Command, Output},
};

const TOOL: &str = env!("CARGO_BIN_EXE_lite-engine");

fn run(cmd: &str, args: &[&Path]) -> Output {
    Command::new(TOOL).arg(cmd).args(args).output().unwrap()
}

fn rejects(result: Output, expected: &str) {
    assert!(!result.status.success());
    let output = String::from_utf8_lossy(&result.stderr);
    assert!(output.contains(expected), "Unexpected error {output}");
}

fn scratch(name: &str) -> PathBuf {
    let path = Path::new(TOOL)
        .parent()
        .unwrap()
        .join(format!("test {name} {}", process::id()));
    fs::create_dir(&path).unwrap();
    path
}

#[test]
fn invalid_input_never_creates_output() {
    let path = scratch("bad installer");
    let input = path.join("bad.dat");
    let output = path.join("output");
    fs::write(&input, b"short").unwrap();
    rejects(run("unpack", &[&input, &output]), "82,208,308");
    assert!(!output.exists());
    fs::File::create(&input)
        .unwrap()
        .set_len(82_208_308)
        .unwrap();
    rejects(run("unpack", &[&input, &output]), "SHA-256 mismatch");
    assert!(!output.exists());
    fs::remove_dir_all(path).unwrap();
}

#[test]
fn unexpected_file_and_missing_payload_fail_verification() {
    let root = scratch("unknown file");
    fs::write(root.join("side.dll"), b"extra").unwrap();
    rejects(run("verify", &[&root]), "Unexpected file");
    fs::remove_file(root.join("side.dll")).unwrap();
    rejects(run("verify", &[&root]), "LICENSE");
    fs::remove_dir(root).unwrap();
}

#[test]
fn unknown_command_fails() {
    rejects(run("run", &[]), "Usage");
}

#[test]
#[ignore = "needs the pinned installer as VPHONE_TEST_INSTALLER"]
fn full_install_and_tamper_check() {
    let input = PathBuf::from(env::var_os("VPHONE_TEST_INSTALLER").unwrap());
    let root = scratch("full runtime");
    assert!(run("unpack", &[&input, &root]).status.success());
    assert!(run("verify", &[&root]).status.success());
    rejects(run("unpack", &[&input, &root]), "must be empty");
    let file = root.join("VERSION");
    let mut content = fs::read(&file).unwrap();
    content[0] ^= 1;
    fs::write(file, content).unwrap();
    rejects(run("verify", &[&root]), "verification failed for VERSION");
    fs::remove_dir_all(root).unwrap();
}
