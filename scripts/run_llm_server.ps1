<#
.SYNOPSIS
    Gerenciador do servidor local Qwen3 4B via Docker Compose (llama-server).
.DESCRIPTION
    Controla o ciclo de vida do serviço llm definido no docker-compose.yml,
    com suporte a polling ativo de readiness (/health HTTP 200) e tolerância
    ao cold start do modelo em CPU (até 90 segundos).
#>

param (
    [Parameter(Position=0)]
    [ValidateSet("start", "stop", "restart", "status", "logs")]
    [string]$Action = "start",

    [int]$Port = 8080,
    [string]$ModelFile = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
)

$ModelsPath = "$PSScriptRoot\..\models"
$AbsoluteModelsPath = (Resolve-Path $ModelsPath -ErrorAction SilentlyContinue)

if ($Action -eq "start") {
    if (-not (Test-Path "$ModelsPath\$ModelFile")) {
        Write-Error "Arquivo do modelo não encontrado em: $ModelsPath\$ModelFile. Execute 'python scripts/download_qwen_model.py' primeiro."
        exit 1
    }

    Write-Host "================================================================================"
    Write-Host "INICIANDO LLAMA-SERVER VIA DOCKER COMPOSE: Qwen3 4B ($ModelFile)"
    Write-Host "================================================================================"
    Write-Host "Porta:     $Port"
    Write-Host "Modelos:   $AbsoluteModelsPath"
    Write-Host "--------------------------------------------------------------------------------"

    docker compose up -d llm
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Falha ao iniciar o serviço 'llm' via Docker Compose."
        exit $LASTEXITCODE
    }

    Write-Host "`nAguardando readiness do servidor (carregamento dos tensores na RAM)..."
    $healthUri = "http://localhost:${Port}/health"
    $timeoutSeconds = 150
    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
    $isReady = $false

    while ($stopwatch.Elapsed.TotalSeconds -lt $timeoutSeconds) {
        $elapsed = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)
        try {
            $resp = Invoke-WebRequest -Uri $healthUri -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) {
                $isReady = $true
                Write-Host "`n[OK] llama-server operacional e pronto para inferência em http://localhost:${Port}/v1 (Readiness atingido em ${elapsed}s)" -ForegroundColor Green
                break
            }
        } catch {
            if ($_.Exception.Response) {
                $code = [int]$_.Exception.Response.StatusCode
                if ($code -eq 503) {
                    Write-Host -NoNewline "`rCarregando modelo GGUF na RAM... (${elapsed}s decorridos) [HTTP 503: Loading model]"
                } else {
                    Write-Host -NoNewline "`rAguardando servidor... (${elapsed}s decorridos) [HTTP $code]"
                }
            } else {
                Write-Host -NoNewline "`rAguardando inicialização da porta ${Port}... (${elapsed}s decorridos)"
            }
        }
        Start-Sleep -Milliseconds 1500
    }

    $stopwatch.Stop()
    if (-not $isReady) {
        $elapsed = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)
        Write-Host "`n[AVISO] Tempo limite de ${timeoutSeconds}s atingido sem retorno HTTP 200. Verifique os logs com: .\scripts\run_llm_server.ps1 logs" -ForegroundColor Yellow
    }
}
elseif ($Action -eq "stop") {
    Write-Host "Parando serviço 'llm' via Docker Compose..."
    docker compose stop llm
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[OK] Serviço 'llm' encerrado graciosamente."
    }
}
elseif ($Action -eq "restart") {
    Write-Host "Reiniciando serviço 'llm' via Docker Compose..."
    docker compose restart llm

    Write-Host "`nAguardando readiness do servidor pós-restart..."
    $healthUri = "http://localhost:${Port}/health"
    $timeoutSeconds = 150
    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
    $isReady = $false

    while ($stopwatch.Elapsed.TotalSeconds -lt $timeoutSeconds) {
        $elapsed = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)
        try {
            $resp = Invoke-WebRequest -Uri $healthUri -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) {
                $isReady = $true
                Write-Host "`n[OK] llama-server reiniciado e pronto para inferência (Readiness atingido em ${elapsed}s)" -ForegroundColor Green
                break
            }
        } catch {
            if ($_.Exception.Response) {
                $code = [int]$_.Exception.Response.StatusCode
                if ($code -eq 503) {
                    Write-Host -NoNewline "`rCarregando modelo GGUF na RAM... (${elapsed}s decorridos) [HTTP 503]"
                } else {
                    Write-Host -NoNewline "`rAguardando servidor... (${elapsed}s decorridos) [HTTP $code]"
                }
            } else {
                Write-Host -NoNewline "`rAguardando inicialização... (${elapsed}s decorridos)"
            }
        }
        Start-Sleep -Milliseconds 1500
    }

    $stopwatch.Stop()
    if (-not $isReady) {
        Write-Host "`n[AVISO] Tempo limite de ${timeoutSeconds}s atingido sem confirmação de prontidão." -ForegroundColor Yellow
    }
}
elseif ($Action -eq "status") {
    docker compose ps llm
}
elseif ($Action -eq "logs") {
    docker compose logs --tail 50 llm
}
