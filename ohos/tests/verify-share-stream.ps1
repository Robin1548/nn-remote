#requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateRange(1, 1000)][int]$Rounds = 10,
    [ValidateRange(1, 8192)][int]$Width = 1920,
    [ValidateRange(1, 8192)][int]$Height = 1080,
    [ValidateRange(1, 60)][int]$TimeoutSeconds = 6,
    [ValidateRange(300, 60000)][int]$IntervalMilliseconds = 500,
    [switch]$UntilFailure
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

# Take the current share link from the clipboard without logging it or placing it on a command line.
$link = $null
$linkText = ([string](Get-Clipboard -Raw)).Trim()
if (-not [uri]::TryCreate($linkText, [UriKind]::Absolute, [ref]$link) -or
    $link.Scheme -ne 'http' -or $link.HostNameType -ne [UriHostNameType]::IPv4 -or $link.Port -ne 48080 -or
    $link.AbsolutePath -ne '/' -or $link.UserInfo -or $link.Query -or
    $link.Fragment -cnotmatch '^#token=[0-9a-f]{64}$') {
    throw 'Copy the Windows share link from the running Kaihong session before starting the verifier.'
}
$token = $link.Fragment.Substring(7)
$streamUri = [uri]"ws://$($link.Host):$($link.Port)/ws/stream"
$headerBytes = 26
$maxFrameBytes = 2MB + $headerBytes
$buffer = [byte[]]::new(64KB)
$segment = [ArraySegment[byte]]::new($buffer)
$expected = "$Width x $Height"
$passed = $failed = $changedFrames = $elapsedSum = 0
$previousSequence = $minMs = $maxMs = $null

function Read-UInt16BE([byte[]]$Data, [int]$Offset) {
    return (256 * $Data[$Offset] + $Data[$Offset + 1])
}

function Read-UInt32BE([byte[]]$Data, [int]$Offset) {
    return (16777216L * $Data[$Offset] + 65536L * $Data[$Offset + 1] +
        256L * $Data[$Offset + 2] + $Data[$Offset + 3])
}

for ($round = 1; $UntilFailure -or $round -le $Rounds; ++$round) {
    $socket = [Net.WebSockets.ClientWebSocket]::new()
    $socket.Options.Proxy = [Net.WebProxy]::new()
    $socket.Options.SetRequestHeader('X-NN-Token', $token)
    $deadline = [Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds($TimeoutSeconds))
    $packet = [IO.MemoryStream]::new()
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $stage = 'connect'
    try {
        [void]$socket.ConnectAsync($streamUri, $deadline.Token).GetAwaiter().GetResult()
        $stage = 'receive'
        do {
            $read = $socket.ReceiveAsync($segment, $deadline.Token).GetAwaiter().GetResult()
            if ($read.MessageType -ne [Net.WebSockets.WebSocketMessageType]::Binary -or
                $packet.Length + $read.Count -gt $maxFrameBytes) {
                throw 'Expected a complete, bounded binary video frame.'
            }
            $packet.Write($buffer, 0, $read.Count)
        } until ($read.EndOfMessage)
        $firstFrameMs = $watch.ElapsedMilliseconds

        $stage = 'decode'
        $bytes = $packet.GetBuffer()
        if ($packet.Length -le $headerBytes -or [Text.Encoding]::ASCII.GetString($bytes, 0, 4) -ne 'NNF2' -or
            $bytes[21] -ne 2 -or (Read-UInt32BE $bytes 22) -ne $packet.Length - $headerBytes) {
            throw 'Invalid NNF2 JPEG header or payload length.'
        }
        $source = "$(Read-UInt16BE $bytes 8) x $(Read-UInt16BE $bytes 10)"
        $header = "$(Read-UInt16BE $bytes 12) x $(Read-UInt16BE $bytes 14)"
        $jpeg = [IO.MemoryStream]::new($bytes, $headerBytes, [int]($packet.Length - $headerBytes), $false)
        try {
            $image = [Drawing.Image]::FromStream($jpeg, $false, $true)
            try {
                $actual = "$($image.Width) x $($image.Height)"
                if ($image.RawFormat.Guid -ne [Drawing.Imaging.ImageFormat]::Jpeg.Guid -or
                    $actual -ne $expected -or $header -ne $actual) {
                    throw "Expected JPEG $expected; received header $header, decoded $actual (source $source)."
                }
            } finally { $image.Dispose() }
        } finally { $jpeg.Dispose() }

        $seq = Read-UInt32BE $bytes 4
        if ($null -ne $previousSequence -and $seq -ne $previousSequence) { ++$changedFrames }
        $previousSequence = $seq
        ++$passed
        $elapsedSum += $firstFrameMs
        if ($null -eq $minMs -or $firstFrameMs -lt $minMs) { $minMs = $firstFrameMs }
        if ($null -eq $maxMs -or $firstFrameMs -gt $maxMs) { $maxMs = $firstFrameMs }
        "[$round] PASS: $actual, source $source, seq $seq, first frame ${firstFrameMs} ms"
    } catch {
        ++$failed
        $reason = if ($deadline.IsCancellationRequested -and $stage -ne 'decode') {
            "Timed out after $TimeoutSeconds s."
        } else {
            $_.Exception.GetBaseException().Message -replace '(?i)[0-9a-f]{64}', '[redacted]'
        }
        "[$round] FAIL (${stage}): $reason"
    } finally {
        $packet.Dispose()
        $deadline.Dispose()
        if ($socket.State -eq [Net.WebSockets.WebSocketState]::Open) {
            $closeDeadline = [Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds(1))
            try {
                [void]$socket.CloseOutputAsync([Net.WebSockets.WebSocketCloseStatus]::NormalClosure,
                    '', $closeDeadline.Token).GetAwaiter().GetResult()
            } catch { $socket.Abort() } finally { $closeDeadline.Dispose() }
        }
        $socket.Dispose()
    }
    if ($UntilFailure -and $failed) { break }
    if ($UntilFailure -or $round -lt $Rounds) { Start-Sleep -Milliseconds $IntervalMilliseconds }
}

"Completed: $passed passed, $failed failed; frame sequence changed $changedFrames times between passes."
if ($passed) {
    $avgMs = [math]::Round($elapsedSum / $passed, 1)
    "First complete frame received (min/avg/max): $minMs/$avgMs/$maxMs ms."
}
if ($failed) { exit 1 }
