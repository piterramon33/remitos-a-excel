<#
.SYNOPSIS
    Deploys remitos-a-excel to Azure: Document Intelligence (free tier) and a Container
    App that scales to zero.

.DESCRIPTION
    Works on Windows PowerShell 5.1 and PowerShell 7. Requires the Azure CLI and a
    previous "az login". Nothing is created until you confirm.

    The container image is not built here: GitHub Actions publishes it to ghcr.io on every
    push to main. Docker is not needed.

.EXAMPLE
    .\deploy.ps1

.EXAMPLE
    .\deploy.ps1 -ResourceGroup rg-remitos-demo -Location brazilsouth

.EXAMPLE
    .\deploy.ps1 -Image ghcr.io/your-user/remitos-a-excel:latest
#>
[CmdletBinding()]
param(
    [string]$ResourceGroup = 'rg-remitos-a-excel',
    [string]$Location = 'eastus2',
    [ValidatePattern('^[a-z][a-z0-9]{2,9}$')]
    [string]$NamePrefix = 'remitos',
    # Public image on ghcr.io, with a tag. Change it to deploy your own fork.
    [ValidatePattern('^ghcr\.io/[a-z0-9._/-]+:[A-Za-z0-9._-]+$')]
    [string]$Image = 'ghcr.io/piterramon33/remitos-a-excel:latest',
    # Skip the confirmation prompt.
    [switch]$Force
)

# 'Continue', not 'Stop': az writes warnings to stderr, and when this script's output is
# redirected Windows PowerShell 5.1 turns each stderr line into an error, which 'Stop' would
# make fatal. Every az command is checked through $LASTEXITCODE instead.
$ErrorActionPreference = 'Continue'
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$template = Join-Path $repoRoot 'infra\main.bicep'

function Assert-AzSucceeded {
    param([string]$Step)
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed (exit code $LASTEXITCODE)."
    }
}

# Returns the image pinned by digest. Pinning makes a re-run pick up a newer "latest", and the
# anonymous request proves that Azure will be able to pull the image without credentials.
function Resolve-PublicImage {
    param([string]$Reference)
    $separator = $Reference.LastIndexOf(':')
    $name = $Reference.Substring(0, $separator)
    $tag = $Reference.Substring($separator + 1)
    $repository = $name.Substring('ghcr.io/'.Length)
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $accept = 'application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json'
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            $token = (Invoke-RestMethod -Uri "https://ghcr.io/token?scope=repository:${repository}:pull" -TimeoutSec 30 -ErrorAction Stop).token
            $response = Invoke-WebRequest -Uri "https://ghcr.io/v2/$repository/manifests/$tag" -Method Head `
                -Headers @{ Authorization = "Bearer $token"; Accept = $accept } `
                -UseBasicParsing -TimeoutSec 30 -ErrorAction Stop
            $digest = [string](@($response.Headers['Docker-Content-Digest'])[0])
            if ($digest -notmatch '^sha256:[0-9a-f]{64}$') { throw 'The registry did not return a digest.' }
            return "$name@$digest"
        }
        catch {
            $reason = $_.Exception.Message
            Write-Warning "Image check failed (attempt $attempt of 3): $reason"
            if ($attempt -lt 3) { Start-Sleep -Seconds 5 }
        }
    }
    throw "Could not read $Reference anonymously. Check your connection, that the image exists and that the package is public. Nothing was created."
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI (az) was not found. Install it from https://aka.ms/installazurecliwindows'
}

$pinnedImage = Resolve-PublicImage -Reference $Image

$subscription = az account show --query name --output tsv
if ($LASTEXITCODE -ne 0 -or -not $subscription) {
    throw 'You are not signed in. Run "az login" first.'
}

Write-Host ''
Write-Host "Subscription  : $subscription"
Write-Host "Resource group: $ResourceGroup"
Write-Host "Location      : $Location"
Write-Host "Image         : $pinnedImage"
Write-Host ''
Write-Host 'This creates Azure resources. At demo volume they stay within the free tiers.'
if (-not $Force) {
    $answer = Read-Host 'Continue? (y/N)'
    if ($answer -notmatch '^(y|yes|s|si)$') {
        Write-Host 'Cancelled. Nothing was created.'
        return
    }
}

Write-Host ''
Write-Host '[1/2] Creating the resource group...'
az group create --name $ResourceGroup --location $Location --tags project=remitos-a-excel --output none
Assert-AzSucceeded 'Resource group creation'

Write-Host '[2/2] Deploying Document Intelligence and the Container App (several minutes)...'
$appUrl = az deployment group create `
    --resource-group $ResourceGroup `
    --name 'remitos-a-excel' `
    --template-file $template `
    --parameters namePrefix=$NamePrefix image=$pinnedImage `
    --query 'properties.outputs.appUrl.value' `
    --output tsv
Assert-AzSucceeded 'Deployment'

Write-Host ''
Write-Host 'Done.'
Write-Host "App URL: $appUrl"
Write-Host 'The first request after a quiet period takes a few seconds (scale from zero).'
Write-Host "To remove everything: .\destroy.ps1 -ResourceGroup $ResourceGroup"
