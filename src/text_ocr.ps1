$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$fileType = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$streamType = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$engineType = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Wait-Result($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

$language = $engineType::AvailableRecognizerLanguages |
    Where-Object { $_.LanguageTag -like 'en-*' } | Select-Object -First 1
$engine = if ($language) { $engineType::TryCreateFromLanguage($language) } else {
    $engineType::TryCreateFromUserProfileLanguages()
}
if (-not $engine) { throw 'No Windows OCR language is installed.' }
$file = Wait-Result ($fileType::GetFileFromPathAsync($env:MOYE_OCR_IMAGE)) $fileType
$stream = Wait-Result ($file.OpenAsync([Windows.Storage.FileAccessMode, Windows.Storage, ContentType=WindowsRuntime]::Read)) $streamType
try {
    $decoder = Wait-Result ($decoderType::CreateAsync($stream)) $decoderType
    $bitmap = Wait-Result ($decoder.GetSoftwareBitmapAsync()) $bitmapType
    try {
        $result = Wait-Result ($engine.RecognizeAsync($bitmap)) $resultType
        $rows = @($result.Lines | ForEach-Object {
            ,@($_.Words | ForEach-Object {
                $box = $_.BoundingRect
                @{ text = $_.Text; x = $box.X; y = $box.Y; w = $box.Width; h = $box.Height }
            })
        })
        $json = ConvertTo-Json -InputObject $rows -Depth 5 -Compress
        [IO.File]::WriteAllText($env:MOYE_OCR_RESULT, $json, [Text.UTF8Encoding]::new($false))
    } finally { $bitmap.Dispose() }
} finally { $stream.Dispose() }
