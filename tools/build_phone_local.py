"""Build the phone APK on this PC (used when Expo's free cloud builds are used up).

Needs: D:\\AndroidBuild\\ (JDK 17 + Android SDK 37, build-tools 37.0.0, NDK 27.1, CMake 3.22.1) and
`npx expo prebuild -p android` done in mobile/ (android/ is git-ignored; its release build reads the signing key
from the environment). The keystore passwords are read from mobile/credentials.json and passed only to Gradle.
Usage: .venv\\Scripts\\python tools\\build_phone_local.py [assembleRelease]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOBILE = ROOT / "mobile"
BUILD = Path(r"D:\AndroidBuild")

# `expo prebuild` writes android/ from scratch, so everything below has to be re-applied after every prebuild.
SIGNING = """        release {
            // Nova's upload key (mobile/credentials/nova-release.jks); passwords come from the environment
            storeFile file(System.getenv("NOVA_KS_PATH") ?: "debug.keystore")
            storePassword System.getenv("NOVA_KS_PASS")
            keyAlias System.getenv("NOVA_KEY_ALIAS")
            keyPassword System.getenv("NOVA_KEY_PASS")
        }
        debug {"""
GRADLE_PROPS = """
# only 64-bit ARM: every modern phone, and half the download size of an all-architecture build
reactNativeArchitectures=arm64-v8a
org.gradle.workers.max=2
org.gradle.parallel=false
# slow / unstable phone-hotspot internet: longer timeouts and more download retries
systemProp.org.gradle.internal.http.connectionTimeout=180000
systemProp.org.gradle.internal.http.socketTimeout=180000
systemProp.org.gradle.internal.repository.max.retries=10
systemProp.org.gradle.internal.repository.initial.backoff=2000
"""


def prebuild(flavor: str) -> None:
    """Regenerate android/ for this flavour, then put back the bits prebuild doesn't know about."""
    env = {**os.environ, "NOVA_FLAVOR": flavor, "CI": "1"}
    print(f"prebuild ({flavor})…", flush=True)
    subprocess.run(["npx", "expo", "prebuild", "-p", "android", "--clean"], cwd=MOBILE, env=env,
                   check=True, shell=True)
    subprocess.run(["git", "checkout", "--", "package.json"], cwd=MOBILE)  # prebuild edits the scripts block
    gradle = MOBILE / "android" / "app" / "build.gradle"
    text = gradle.read_text(encoding="utf-8")
    if "NOVA_KS_PATH" not in text:
        text = text.replace("        debug {", SIGNING, 1)  # add a release key next to the debug one
        # Expo ships the release build type signed with the DEBUG key; point it at the release key instead.
        # Inside buildTypes the first "signingConfigs.debug" belongs to the debug type, the second to release.
        head, sep, tail = text.partition("    buildTypes {")
        marker = "signingConfig signingConfigs.debug"
        first, found, rest = tail.partition(marker)
        second, found2, after = rest.partition(marker)
        if not (found and found2):
            raise SystemExit("build.gradle looks different than expected - check the signing config by hand")
        gradle.write_text(head + sep + first + marker + second + "signingConfig signingConfigs.release" + after,
                          encoding="utf-8")
    props = MOBILE / "android" / "gradle.properties"
    if "repository.max.retries" not in props.read_text(encoding="utf-8"):
        props.write_text(props.read_text(encoding="utf-8") + GRADLE_PROPS, encoding="utf-8")


def main() -> int:
    task = sys.argv[1] if len(sys.argv) > 1 else "assembleRelease"
    flavor = os.environ.get("NOVA_FLAVOR", "full")
    # the flavour decides what goes in the manifest, so android/ must be generated for this one
    if "--prebuild" in sys.argv or not (MOBILE / "android" / "app" / "build.gradle").exists():
        prebuild(flavor)
    jdk = next(BUILD.glob("jdk-17*"))
    ks = json.loads((MOBILE / "credentials.json").read_text(encoding="utf-8"))["android"]["keystore"]
    env = {
        **os.environ,
        "JAVA_HOME": str(jdk),
        "ANDROID_HOME": str(BUILD / "sdk"),
        "ANDROID_SDK_ROOT": str(BUILD / "sdk"),
        "GRADLE_USER_HOME": str(BUILD / "gradle-home"),  # keep the big Gradle/maven cache on D:, not C:
        "NODE_ENV": "production",
        # full = the APK you install yourself (SMS, calls, Gmail); play = the Play Store build without them
        "NOVA_FLAVOR": os.environ.get("NOVA_FLAVOR", "full"),
        "NOVA_KS_PATH": str((MOBILE / ks["keystorePath"]).resolve()),
        "NOVA_KS_PASS": ks["keystorePassword"],
        "NOVA_KEY_ALIAS": ks["keyAlias"],
        "NOVA_KEY_PASS": ks["keyPassword"],
        "PATH": f"{jdk / 'bin'};{os.environ.get('PATH', '')}",
    }
    cmd = [str(MOBILE / "android" / "gradlew.bat"), task, "--no-daemon", "--console=plain"]
    print("running:", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=MOBILE / "android", env=env)


if __name__ == "__main__":
    sys.exit(main())
