<#
.SYNOPSIS
    Aplica os IDs das pastas descobertas no Google Drive ao arquivo .env de forma segura.
.DESCRIPTION
    Lê o relatório reports/shared_folders.json, lista as pastas encontradas,
    solicita confirmação do usuário e atualiza unicamente a variável GOOGLE_DRIVE_FOLDER_IDS
    no arquivo .env, mantendo todas as demais variáveis e comentários intactos e gerando backup .env.bak.
#>

[CmdletBinding()]
param (
    [string]$ReportPath = "reports/shared_folders.json",
    [string]$EnvPath = ".env",
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not (Test-Path $ReportPath)) {
    Write-Error "Relatório não encontrado em: $ReportPath. Execute o inventário com --discover-shared-folders primeiro."
    exit 1
}

if (-not (Test-Path $EnvPath)) {
    Write-Error "Arquivo de ambiente não encontrado em: $EnvPath."
    exit 1
}

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "APLICAÇÃO DE IDS DE PASTAS COMPARTILHADAS AO ARQUIVO .ENV" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan

# Carrega e valida o JSON do relatório
try {
    $rawJson = Get-Content -Path $ReportPath -Raw -Encoding UTF8
    $folders = $rawJson | ConvertFrom-Json
} catch {
    Write-Error "Erro ao ler ou processar o JSON do relatório em $ReportPath : $_"
    exit 1
}

if (-not $folders -or $folders.Count -eq 0) {
    Write-Host "AVISO: Nenhuma pasta encontrada no relatório. Nenhuma alteração será realizada no .env." -ForegroundColor Yellow
    exit 0
}

Write-Host "`nPastas encontradas no relatório ($($folders.Count)):`n" -ForegroundColor Green
$idx = 1
foreach ($f in $folders) {
    Write-Host "  [$idx] $($f.name)" -ForegroundColor White
    $idx++
}

if ($folders.Count -ne 5) {
    Write-Host "`nAVISO: Quantidade encontrada ($($folders.Count)) difere do esperado de 5 pastas." -ForegroundColor Yellow
}

# Solicitação de confirmação explícita
if (-not $Force) {
    Write-Host ""
    $confirm = Read-Host "Deseja aplicar esses $($folders.Count) IDs à variável GOOGLE_DRIVE_FOLDER_IDS no .env? (S/N)"
    if ($confirm -notmatch "^[sSyY]$") {
        Write-Host "Operação cancelada pelo usuário. Nenhuma alteração foi realizada no .env." -ForegroundColor Yellow
        exit 0
    }
}

# Executa aplicação segura via módulo Python
$pythonCmd = if (Test-Path "backend\.venv\Scripts\python.exe") { "backend\.venv\Scripts\python.exe" } else { "python" }

$scriptCode = @"
import sys
sys.path.insert(0, 'backend')
from app.ingestion.apply_folder_ids import extract_folder_ids_from_report, apply_folder_ids_to_env


try:
    ids = extract_folder_ids_from_report(r'$ReportPath')
    success, msg = apply_folder_ids_to_env(r'$EnvPath', ids, backup=True)
    print(msg)
    sys.exit(0 if success else 1)
except Exception as e:
    print(f'ERRO: {e}', file=sys.stderr)
    sys.exit(1)
"@

& $pythonCmd -c $scriptCode
if ($LASTEXITCODE -ne 0) {
    Write-Error "Falha ao aplicar IDs no .env."
    exit 1
}

Write-Host "`nSucesso: GOOGLE_DRIVE_FOLDER_IDS atualizada com $($folders.Count) IDs." -ForegroundColor Green
Write-Host "Backup criado em: $EnvPath.bak (protegido pelo .gitignore)" -ForegroundColor Gray
Write-Host "======================================================================" -ForegroundColor Cyan
