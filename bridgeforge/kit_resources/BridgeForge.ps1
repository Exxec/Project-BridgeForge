# `BridgeForge.ps1 [-Python PATH] COMMAND ...`. No param block: with one, PowerShell took the first word of a call without -Python
# for the interpreter, and refused `-o` as short for its own -OutVariable (2027-01-01).
$Python = 'python'
$BridgeForgeArguments = $args
if ($args.Count -ge 2 -and "$($args[0])" -eq '-Python') {
    $Python = $args[1]
    $BridgeForgeArguments = @($args | Select-Object -Skip 2)
}
$priorPythonPath = $env:PYTHONPATH
try {
    & $Python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,15) else 2)'
    if ($LASTEXITCODE -ne 0) {
        Write-Error 'This trial profile requires Python 3.15.'
        exit 2
    }
    $env:PYTHONPATH = Join-Path $PSScriptRoot 'runtime'
    & $Python -m bridgeforge @BridgeForgeArguments
    $bridgeForgeExit = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $priorPythonPath
}
exit $bridgeForgeExit
