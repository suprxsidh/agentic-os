"""Build antigravity-ext/kai-terminal-bridge-<version>.vsix with the standard library (no vsce).

A .vsix is a zip: [Content_Types].xml, extension.vsixmanifest, and extension/<files>.
"""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "antigravity-ext"
FILES = ("package.json", "extension.js", "keys.json")

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension=".json" ContentType="application/json"/>
<Default Extension=".js" ContentType="application/javascript"/>
<Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata>
<Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
<DisplayName>{display}</DisplayName>
<Description xml:space="preserve">{desc}</Description>
</Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
<Dependencies/>
<Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
</PackageManifest>
"""


def build(out_dir: Path = ROOT) -> Path:
    pkg = json.loads((ROOT / "package.json").read_text())
    out = out_dir / f"{pkg['name']}-{pkg['version']}.vsix"
    manifest = MANIFEST.format(name=pkg["name"], version=pkg["version"], publisher=pkg["publisher"],
                               display=pkg["displayName"], desc=pkg["description"])
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("extension.vsixmanifest", manifest)
        for f in FILES:
            z.write(ROOT / f, f"extension/{f}")
    return out


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT))
