param(
    [Parameter(Mandatory=$true)][string]$Document,
    [Parameter(Mandatory=$true)][string]$SchemaArchive
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $SchemaArchive).Path)
try {
    $entries = @($archive.Entries | Where-Object { $_.Name -ceq 'LocalEstimateResourceIndexMethod-3_01.xsd' })
    if ($entries.Count -ne 1) { throw 'Expected one LocalEstimateResourceIndexMethod-3_01.xsd' }
    $settings = [System.Xml.XmlReaderSettings]::new()
    $settings.XmlResolver = $null
    $settings.Schemas.XmlResolver = $null
    $reader = [System.Xml.XmlReader]::Create($entries[0].Open())
    try {
        $null = $settings.Schemas.Add($null, $reader)
        $settings.Schemas.Compile()
    } finally { $reader.Dispose() }
    $settings.ValidationType = [System.Xml.ValidationType]::Schema
    $doc = [System.Xml.XmlReader]::Create((Resolve-Path -LiteralPath $Document).Path, $settings)
    try {
        $null = $doc.MoveToContent()
        if ($doc.Name -cne 'Construction' -or $doc.NamespaceURI.Length -ne 0) { throw 'Expected Construction without namespace' }
        while ($doc.Read()) {}
    } finally { $doc.Dispose() }
    Write-Output "OK XSD 3.01 $Document"
} finally { $archive.Dispose() }
