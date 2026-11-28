param([Parameter(Mandatory)][string]$ModulePath)
$ErrorActionPreference = 'Stop'

Add-Type -TypeDefinition @'
using System;
using System.Collections.ObjectModel;
namespace Playnite.SDK.Models {
    public enum GameActionType { File }
    public sealed class GameAction {
        public GameActionType Type { get; set; }
        public string Path { get; set; }
        public string Arguments { get; set; }
        public bool IsPlayAction { get; set; }
    }
    public sealed class Game {
        public string GameId { get; set; }
        public Guid PluginId { get; set; }
        public string Name { get; set; }
        public string Notes { get; set; }
        public bool IsInstalled { get; set; }
        public ObservableCollection<GameAction> GameActions { get; set; }
    }
    public sealed class Games : Collection<Game> {
        public int Updates { get; private set; }
        public void Update(Game game) {
            if (!Contains(game)) throw new InvalidOperationException("Unknown game record");
            Updates++;
        }
    }
}
'@

function Assert-Fixture([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
    Write-Output "PASS: $Message"
}

function Invoke-RestMethod {
    param([string]$Uri, [hashtable]$Headers, [int]$TimeoutSec, [int]$MaximumRedirection)
    if ($Uri -ne 'http://playnite-fixture.invalid/api/v1/frontend/export?format=playnite' -or
        $Headers['X-Api-Key'] -ne 'fixture-key' -or $MaximumRedirection -ne 0) {
        throw 'Unexpected fixture API request'
    }
    return $script:FixtureResponse
}

$CurrentExtensionInstallPath = Join-Path ([IO.Path]::GetTempPath()) ('romarr-playnite-' + [guid]::NewGuid())
New-Item -ItemType Directory $CurrentExtensionInstallPath | Out-Null
try {
    @{ url='http://playnite-fixture.invalid'; apiKey='fixture-key' } | ConvertTo-Json |
        Set-Content (Join-Path $CurrentExtensionInstallPath 'romarr.config.json')
    $dialogs = [pscustomobject]@{}
    $dialogs | Add-Member ScriptMethod ShowMessage { param($message, $title) }
    $dialogs | Add-Member ScriptMethod ShowErrorMessage { param($message, $title) throw $message }
    $games = [Playnite.SDK.Models.Games]::new()
    $PlayniteApi = [pscustomobject]@{ Dialogs = $dialogs; Database = @{ Games = $games } }
    # Playnite evaluates its extension with these host-provided variables in scope.
    . ([scriptblock]::Create([IO.File]::ReadAllText($ModulePath)))

    $original = @{ id='fixture-42'; libraryKey='First library'; name='Original title'; romPath='C:\ROMs\original.sfc'; verified='verified' }
    $script:FixtureResponse = @{ games=@($original, $original) }
    Invoke-ROMarrSync $null
    Assert-Fixture ($games.Count -eq 1 -and $games.Updates -eq 0) 'A duplicate export entry creates just one game'
    $game = $games[0]
    $identity = $game.GameId
    Assert-Fixture ($game.Notes -eq 'ROMarr: verified against DAT') 'A new verified game gets the ROMarr verification note'

    $game.Name = 'Local Playnite title'
    $game.Notes = 'Local Playnite notes'
    $changed = @{ id='fixture-42'; libraryKey='First library'; name='New export title'; romPath='D:\ROMs\updated.sfc'; verified='unverified' }
    $script:FixtureResponse = @{ games=@($changed) }
    Invoke-ROMarrSync $null
    Assert-Fixture ($games.Count -eq 1 -and $games.Updates -eq 1 -and
        [object]::ReferenceEquals($game, $games[0]) -and $game.GameId -eq $identity -and
        $game.GameActions[0].Path -eq $changed.romPath) 'A moved ROM updates the existing game and its launch path'
    Assert-Fixture ($game.Name -eq 'Local Playnite title' -and $game.Notes -eq 'Local Playnite notes') 'Re-sync preserves the local title and notes'

    Invoke-ROMarrSync $null
    Assert-Fixture ($games.Count -eq 1 -and $games.Updates -eq 1) 'Repeating the same export writes nothing'

    $game.GameActions[0].Arguments = '--custom'
    $changed.romPath = 'E:\ROMs\alternative.sfc'
    Invoke-ROMarrSync $null
    Assert-Fixture ($game.GameActions[0].Path -eq 'D:\ROMs\updated.sfc' -and
        $game.GameActions[0].Arguments -eq '--custom' -and $games.Updates -eq 1) 'A customized launch action is preserved'

    $other = @{ id='fixture-42'; libraryKey='Other library'; name='Separate library title'; romPath='F:\ROMs\other.sfc' }
    $script:FixtureResponse = @{ games=@($changed, $other) }
    Invoke-ROMarrSync $null
    Assert-Fixture ($games.Count -eq 2 -and $games[0].GameId -ne $games[1].GameId -and
        [object]::ReferenceEquals($game, $games[0])) 'Identical export IDs in different libraries stay separate'
} finally {
    Remove-Item -LiteralPath $CurrentExtensionInstallPath -Recurse -Force
}
