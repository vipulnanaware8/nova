"""Build the phone APK on this PC (used when Expo's free cloud builds are used up).

Needs: D:\\AndroidBuild\\ (JDK 17 + Android SDK 36, build-tools 36.0.0, NDK 27.1, CMake 3.22.1) and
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


def main() -> int:
    task = sys.argv[1] if len(sys.argv) > 1 else "assembleRelease"
    jdk = next(BUILD.glob("jdk-17*"))
    ks = json.loads((MOBILE / "credentials.json").read_text(encoding="utf-8"))["android"]["keystore"]
    env = {
        **os.environ,
        "JAVA_HOME": str(jdk),
        "ANDROID_HOME": str(BUILD / "sdk"),
        "ANDROID_SDK_ROOT": str(BUILD / "sdk"),
        "GRADLE_USER_HOME": str(BUILD / "gradle-home"),  # keep the big Gradle/maven cache on D:, not C:
        "NODE_ENV": "production",
        "NOVA_FLAVOR": "full",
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
