param([Parameter(Mandatory)][string]$ImagePath, [int]$SourceWidth, [int]$SourceHeight)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await-Result($operation, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'Windows OCR language pack is unavailable' }
$file = Await-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
$stream = Await-Result ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
try {
    $decoder = Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    try {
        $result = Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        if ($SourceWidth -gt 0 -and $SourceHeight -gt 0) {
            $words = @(foreach ($line in $result.Lines) {
                foreach ($word in $line.Words) {
                    $r = $word.BoundingRect
                    [ordered]@{text=$word.Text; left=[math]::Floor($r.X*$SourceWidth/$bitmap.PixelWidth);
                        top=[math]::Floor($r.Y*$SourceHeight/$bitmap.PixelHeight);
                        right=[math]::Ceiling(($r.X+$r.Width)*$SourceWidth/$bitmap.PixelWidth);
                        bottom=[math]::Ceiling(($r.Y+$r.Height)*$SourceHeight/$bitmap.PixelHeight)}
                }
            })
            [Console]::WriteLine((@{width=$SourceWidth; height=$SourceHeight; words=$words} | ConvertTo-Json -Compress -Depth 4))
        } else {
            foreach ($line in $result.Lines) { [Console]::WriteLine($line.Text) }
        }
    } finally { $bitmap.Dispose() }
} finally { $stream.Dispose() }
