"""Run the actual Status policy against synthetic Windows filter objects. No rule writes."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
FIREWALL = SCRIPTS / "security/firewall/IoaiEngineFirewall.ps1"
SHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")


def test_status_rejects_partial_coverage(tmp_path: Path) -> None:
    (tmp_path / "soffice.exe").touch()
    # Extract only the read-only function. The test never invokes any installation code.
    script = tmp_path / "status.ps1"
    script.write_text(r"""
param($Source, $Program)
$ErrorActionPreference = 'Stop'
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($Source, [ref]$null, [ref]$errors)
if ($errors) { throw $errors }
$fn = $ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -eq 'Show-Status'}, $true)
. ([scriptblock]::Create($fn.Extent.Text))
function Get-NetFirewallRule { $rule }
function Get-NetFirewallProfile { $profiles }
function Get-CimInstance { if ($thirdParty) { [pscustomobject]@{productState=4096} } }
function Get-NetFirewallApplicationFilter { $filters }
function Get-NetFirewallSecurityFilter { $filters }
function Get-NetFirewallServiceFilter { $filters }
function Get-NetFirewallInterfaceTypeFilter { $filters }
function Get-NetFirewallInterfaceFilter { $filters }
function Get-NetFirewallAddressFilter { $filters }
function Get-NetFirewallPortFilter { $filters }
$rule = [pscustomobject]@{Enabled='True'; PrimaryStatus='OK'; Direction='Outbound'; Action='Block'
    Profile='Any'; PolicyStoreSourceType='Local'}
$filters = [pscustomobject]@{Program=$Program; Package=''; Authentication='NotRequired'
    LocalUser='Any'; RemoteUser='Any'; RemoteMachine='Any'; Service='Any'; InterfaceType='Any'
    InterfaceAlias='Any'; LocalAddress='Any'; RemoteAddress='Any'; LocalPort='Any'; RemotePort='Any'; Protocol='Any'}
$profiles = @('Public','Domain','Private' | ForEach-Object {
    [pscustomobject]@{Name=$_; Enabled='True'; AllowLocalFirewallRules='NotConfigured'}
})
if ((Show-Status $Program) -ne $true) { throw 'control' }
foreach ($key in 'Service','InterfaceAlias','InterfaceType','LocalPort','RemotePort','RemoteMachine','Protocol') {
    $filters.$key = 'Restricted'
    if ((Show-Status $Program) -ne $false) { throw $key }
    $filters.$key = 'Any'
}
$thirdParty = $true
if ((Show-Status $Program) -ne $false) { throw 'provider' }
$thirdParty = $false
$profiles = $profiles[0..1]
if ((Show-Status $Program) -ne $false) { throw 'missing profile' }
""", encoding="ascii")
    subprocess.run(  # noqa: S603 - fixed synthetic script
        [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
         str(FIREWALL), str(tmp_path / "soffice.exe")], timeout=30, check=True,
    )


def test_harness_refuses_an_unconfirmed_run(tmp_path: Path) -> None:
    report = tmp_path / "report"
    result = subprocess.run(  # noqa: S603 - deliberately no consent switch or engine
        [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
         str(FIREWALL.with_name("Test-EditorProtection.ps1")), "-Package", str(tmp_path),
         "-TestHost", "127.0.0.1", "-Report", str(report)], timeout=30, capture_output=True, check=False,
    )
    assert result.returncode != 0 and b"This changes the firewall" in result.stderr
    assert not report.exists()


def test_engine_status_uses_only_checked_script_bytes(tmp_path: Path) -> None:
    import hashlib

    template = SCRIPTS / "packaging/engine/Install-Engine.ps1"
    installer = tmp_path / "Install-Engine.ps1"
    script = tmp_path / FIREWALL.name
    program = tmp_path / "LibreOffice/program"
    program.mkdir(parents=True)
    (program / "soffice.bin").touch()
    (program / "soffice.exe").touch()
    content = FIREWALL.read_bytes()
    pin = hashlib.sha256(content).hexdigest().upper().encode()
    installer.write_bytes(template.read_bytes().replace(b"__FIREWALL_SHA256__", pin))
    for payload, code in [(content, 12), (b"exit 0", 1)]:
        script.write_bytes(payload)
        result = subprocess.run(  # noqa: S603 - Status only, synthetic folder
            [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
             str(installer), "-Action", "Status", "-Root", str(tmp_path)], timeout=90, capture_output=True, check=False,
        )
        assert result.returncode == code, (result.stdout, result.stderr)
