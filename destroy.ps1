<#
.SYNOPSIS
    Deletes everything deploy.ps1 created.

.DESCRIPTION
    Deletes the resource group and then purges the soft-deleted Document Intelligence
    account, so the free F0 tier and its name can be used again right away.
    Works on Windows PowerShell 5.1 and PowerShell 7.

.EXAMPLE
    .\destroy.ps1

.EXAMPLE
    .\destroy.ps1 -ResourceGroup rg-remitos-demo -Force
#>
[CmdletBinding()]
param(
    [string]$ResourceGroup = 'rg-remitos-a-excel',
    # Skip the confirmation prompt.
    [switch]$Force
)

# 'Continue', not 'Stop': az writes warnings to stderr, and when this script's output is
# redirected Windows PowerShell 5.1 turns each stderr line into an error, which 'Stop' would
# make fatal. Every az command that matters is checked through $LASTEXITCODE instead.
$ErrorActionPreference = 'Continue'

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI (az) was not found. Install it from https://aka.ms/installazurecliwindows'
}

$subscription = az account show --query name --output tsv
if ($LASTEXITCODE -ne 0 -or -not $subscription) {
    throw 'You are not signed in. Run "az login" first.'
}

$exists = az group exists --name $ResourceGroup
if ($LASTEXITCODE -ne 0) {
    throw 'Could not check the resource group.'
}
if ($exists -ne 'true') {
    Write-Host "Resource group '$ResourceGroup' does not exist in '$subscription'. Nothing to delete."
    return
}

$projectTag = az group show --name $ResourceGroup --query 'tags.project' --output tsv
if ($projectTag -ne 'remitos-a-excel') {
    Write-Warning "'$ResourceGroup' is not tagged project=remitos-a-excel. It may not belong to this project."
}

# Remember the Cognitive Services accounts: they are soft-deleted with the group.
$accountsJson = az cognitiveservices account list --resource-group $ResourceGroup --output json
if ($LASTEXITCODE -ne 0) {
    throw 'Could not list the Document Intelligence accounts.'
}
$accounts = @(($accountsJson | Out-String) | ConvertFrom-Json)

Write-Host ''
Write-Host "Subscription  : $subscription"
Write-Host "Resource group: $ResourceGroup"
Write-Host ''
Write-Host 'Resources that will be deleted:'
az resource list --resource-group $ResourceGroup --query '[].{name:name, type:type}' --output table
Write-Host ''
Write-Host 'This cannot be undone.'

if (-not $Force) {
    $answer = Read-Host "Type the resource group name to confirm"
    if ($answer -ne $ResourceGroup) {
        Write-Host 'Cancelled. Nothing was deleted.'
        return
    }
}

Write-Host 'Deleting the resource group (this takes a few minutes)...'
az group delete --name $ResourceGroup --yes
if ($LASTEXITCODE -ne 0) {
    throw "Resource group deletion failed (exit code $LASTEXITCODE)."
}

foreach ($account in $accounts) {
    if (-not $account) { continue }
    Write-Host "Purging soft-deleted account $($account.name)..."
    az cognitiveservices account purge `
        --name $account.name `
        --resource-group $ResourceGroup `
        --location $account.location
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Could not purge $($account.name). It is removed automatically after 48 hours."
    }
}

Write-Host ''
Write-Host "Done. '$ResourceGroup' and everything in it were deleted."
