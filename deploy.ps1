<#
.SYNOPSIS
    Deploys remitos-a-excel to Azure: Document Intelligence (free tier), a container
    registry and a Container App that scales to zero.

.DESCRIPTION
    Works on Windows PowerShell 5.1 and PowerShell 7. Requires the Azure CLI and a
    previous "az login". Nothing is created until you confirm.

.EXAMPLE
    .\deploy.ps1

.EXAMPLE
    .\deploy.ps1 -ResourceGroup rg-remitos-demo -Location brazilsouth -UseLocalDocker
#>
[CmdletBinding()]
param(
    [string]$ResourceGroup = 'rg-remitos-a-excel',
    [string]$Location = 'eastus2',
    [ValidatePattern('^[a-z][a-z0-9]{2,9}$')]
    [string]$NamePrefix = 'remitos',
    # Build with local Docker and push, instead of building in the cloud with "az acr build".
    [switch]$UseLocalDocker,
    # Skip the confirmation prompt.
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$template = Join-Path $repoRoot 'infra\main.bicep'
$imageRepository = 'remitos-a-excel'
$imageTag = Get-Date -Format 'yyyyMMddHHmmss'

function Assert-AzSucceeded {
    param([string]$Step)
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed (exit code $LASTEXITCODE)."
    }
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI (az) was not found. Install it from https://aka.ms/installazurecliwindows'
}
if ($UseLocalDocker -and -not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker was not found, but -UseLocalDocker was requested.'
}

$subscription = az account show --query name --output tsv
if ($LASTEXITCODE -ne 0 -or -not $subscription) {
    throw 'You are not signed in. Run "az login" first.'
}

Write-Host ''
Write-Host "Subscription  : $subscription"
Write-Host "Resource group: $ResourceGroup"
Write-Host "Location      : $Location"
Write-Host ''
Write-Host 'This creates billable resources (the container registry costs about 5 USD/month).'
if (-not $Force) {
    $answer = Read-Host 'Continue? (y/N)'
    if ($answer -notmatch '^(y|yes|s|si)$') {
        Write-Host 'Cancelled. Nothing was created.'
        return
    }
}

Write-Host ''
Write-Host '[1/4] Creating the resource group...'
az group create --name $ResourceGroup --location $Location --tags project=remitos-a-excel --output none
Assert-AzSucceeded 'Resource group creation'

Write-Host '[2/4] Deploying base infrastructure (registry, Document Intelligence, environment)...'
$registryName = az deployment group create `
    --resource-group $ResourceGroup `
    --name 'remitos-infra' `
    --template-file $template `
    --parameters namePrefix=$NamePrefix deployApp=false `
    --query 'properties.outputs.registryName.value' `
    --output tsv
Assert-AzSucceeded 'Infrastructure deployment'

$image = "${imageRepository}:${imageTag}"
if ($UseLocalDocker) {
    Write-Host "[3/4] Building $image with local Docker and pushing it..."
    $loginServer = az acr show --name $registryName --query loginServer --output tsv
    Assert-AzSucceeded 'Registry lookup'
    az acr login --name $registryName
    Assert-AzSucceeded 'Registry login'
    docker build --tag "$loginServer/$image" $repoRoot
    Assert-AzSucceeded 'Docker build'
    docker push "$loginServer/$image"
    Assert-AzSucceeded 'Docker push'
}
else {
    Write-Host "[3/4] Building $image in the registry (az acr build)..."
    # --no-logs is a precaution: streaming the build log has been reported to fail on some
    # Windows consoles. The check below confirms the image exists either way.
    az acr build --registry $registryName --image $image --no-logs $repoRoot --output none
    Assert-AzSucceeded 'Image build'
}

az acr repository show --name $registryName --image $image --output none
Assert-AzSucceeded "Image check ($image was not found in the registry)"

Write-Host '[4/4] Deploying the Container App...'
$appUrl = az deployment group create `
    --resource-group $ResourceGroup `
    --name 'remitos-app' `
    --template-file $template `
    --parameters namePrefix=$NamePrefix deployApp=true imageRepository=$imageRepository imageTag=$imageTag `
    --query 'properties.outputs.appUrl.value' `
    --output tsv
Assert-AzSucceeded 'Container App deployment'

Write-Host ''
Write-Host 'Done.'
Write-Host "App URL: $appUrl"
Write-Host 'The first request after a quiet period takes a few seconds (scale from zero).'
Write-Host "To remove everything: .\destroy.ps1 -ResourceGroup $ResourceGroup"
