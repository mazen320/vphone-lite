"""Optional Windows LLVM compile and packaging check. Never signs, installs or launches on iOS."""
import argparse
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import zipfile

SOURCE = Path(__file__).resolve().parent
OUT = SOURCE.parents[2] / ".build" / "orbit"
TARGET = "16.0"
# Small allowlist of imports used by the Objective-C program. The generated
# link descriptions contain symbol names only. They never enter the bundle.
IMPORTS = {
    "UIKit": ("_UIApplicationMain _OBJC_CLASS_$_UIColor _OBJC_CLASS_$_UIFont "
              "_OBJC_CLASS_$_UILabel _OBJC_CLASS_$_UIResponder _OBJC_CLASS_$_UIViewController "
              "_OBJC_CLASS_$_UIWindow _OBJC_METACLASS_$_UIResponder _OBJC_METACLASS_$_UIViewController"),
    "QuartzCore": ("_CACurrentMediaTime _OBJC_CLASS_$_CADisplayLink _OBJC_CLASS_$_CALayer "
                   "_OBJC_CLASS_$_CATransaction"),
    "Foundation": "_NSRunLoopCommonModes _OBJC_CLASS_$_NSRunLoop _OBJC_CLASS_$_NSString",
    "CoreFoundation": "___CFConstantStringClassReference",
    "libobjc.A": ("_OBJC_METACLASS_$_NSObject __objc_empty_cache _objc_alloc "
                  "_objc_autoreleasePoolPop _objc_autoreleasePoolPush _objc_autoreleaseReturnValue "
                  "_objc_claimAutoreleasedReturnValue _objc_msgSend _objc_msgSendSuper2 "
                  "_objc_release _objc_retain _objc_storeStrong"),
    "libSystem.B": "_bzero _memset _memcpy _sin _cos ___sincos_stret dyld_stub_binder",
}


def install_name(name):
    if name.startswith("lib"):
        return f"/usr/lib/{name}.dylib"
    return f"/System/Library/Frameworks/{name}.framework/{name}"


def link_description(name, symbols):
    path = OUT / (name + ".tbd")
    path.write_text(
        "--- !tapi-tbd-v3\narchs: [ arm64 ]\nplatform: ios\n"
        f"install-name: {install_name(name)}\n"
        "exports:\n  - archs: [ arm64 ]\n"
        f"    symbols: [ {', '.join(symbols.split())} ]\n...\n",
        encoding="ascii",
    )
    return path


def check_executable(data):
    magic, cpu, _, kind, commands = struct.unpack_from("<5I", data)
    if (magic, cpu, kind) != (0xFEEDFACF, 0x0100000C, 2):
        raise ValueError("Expected ARM64 Mach-O executable")
    offset, entry, ios = 32, False, False
    libraries = set()
    for _ in range(commands):
        command, size = struct.unpack_from("<2I", data, offset)
        if command == 0x32:  # LC_BUILD_VERSION
            ios = struct.unpack_from("<I", data, offset + 8)[0] == 2
        elif command == 0x80000028:  # LC_MAIN
            entry = True
        elif command == 0xC:  # LC_LOAD_DYLIB
            index = offset + struct.unpack_from("<I", data, offset + 8)[0]
            libraries.add(data[index:offset + size].split(b"\0")[0].decode())
        offset += size
    if not (entry and ios and libraries == {install_name(n) for n in IMPORTS}):
        raise ValueError("Missing iOS entry, platform or unexpected linked libraries")


def package():
    info = plistlib.loads((SOURCE / "Info.plist").read_bytes())
    info.update(MinimumOSVersion=TARGET, UIDeviceFamily=[1],
                CFBundleSupportedPlatforms=["iPhoneOS"], DTPlatformName="iphoneos")
    executable = (OUT / "Orbit").read_bytes()
    check_executable(executable)
    archive = OUT / "Orbit.ipa"
    with zipfile.ZipFile(archive, "w") as stream:
        for name, content, mode in (
            ("Orbit", executable, 0o100755),
            ("Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY), 0o100644),
        ):
            item = zipfile.ZipInfo("Payload/Orbit.app/" + name)
            item.create_system = 3
            item.external_attr = mode << 16
            stream.writestr(item, content, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(archive) as stream:
        if stream.testzip() or plistlib.loads(stream.read("Payload/Orbit.app/Info.plist")) != info:
            raise ValueError("Invalid archive or metadata")
        check_executable(stream.read("Payload/Orbit.app/Orbit"))
    print(f"Experimental archive checked ({archive.stat().st_size} bytes): {archive}")
    print("No signing, installation, or iOS runtime test performed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm", type=Path, required=True,
                        help="Directory containing clang.exe and ld64.lld.exe")
    args = parser.parse_args()
    tools = args.llvm.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"],
               TEMP=str(OUT), TMP=str(OUT), TMPDIR=str(OUT))

    def run(*args):
        subprocess.run(args, cwd=OUT, env=env, check=True)

    clang = tools / "clang.exe"
    run(clang, "-Wall", "-Werror", SOURCE / "test_logic.c", "-o", "test_logic.exe")
    run(OUT / "test_logic.exe")
    print("Native host logic tests passed.")
    run(clang, "-target", "arm64-apple-ios" + TARGET, "-fobjc-arc", "-Os", "-Werror",
        "-Wall", "-DORBIT_LOCAL_LLVM=1", "-c", SOURCE / "Orbit.m", "-o", "Orbit.o")
    stubs = [link_description(name, symbols) for name, symbols in IMPORTS.items()]
    run(tools / "ld64.lld.exe", "-arch", "arm64", "-platform_version", "ios", TARGET,
        TARGET, "-pie", "-o", "Orbit", "Orbit.o", *stubs)
    package()


if __name__ == "__main__":
    main()
