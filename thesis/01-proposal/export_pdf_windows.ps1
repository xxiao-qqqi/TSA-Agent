param(
    [string]$DocumentPath = (Join-Path $PSScriptRoot '开题报告_供应链风险识别_v5_适度精简稿.docx')
)
$ErrorActionPreference = 'Stop'
$sourcePath = (Resolve-Path -LiteralPath $DocumentPath).Path
$pdfPath = [IO.Path]::ChangeExtension($sourcePath, '.pdf')
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $document = $word.Documents.Open($sourcePath, $false, $true)
    try {
        $document.Repaginate()
        $document.ExportAsFixedFormat($pdfPath, 17)
        Write-Output $pdfPath
    } finally { $document.Close($false) }
} finally { $word.Quit() }
