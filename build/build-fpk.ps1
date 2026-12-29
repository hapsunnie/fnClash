# =============================================================================
#  fnclash fpk 打包器
#  用法: pwsh -File build\build-fpk.ps1 -Version 1.0.0 -Platform x86|arm|all [-Sign]
#  产物: dist\fnclash-<ver>-<platform>.fpk (+ .sha256 / .contents.txt)
#  说明: 内置 mihomo 内核按平台取 src\core\mihomo-amd64|mihomo-arm64，
#        面板取 src\panel（metacubexd dist）。
# =============================================================================
[CmdletBinding()]
param(
    [string]$Version  = "1.0.0",
    [ValidateSet("x86","arm","all")] [string]$Platform = "arm",
    [switch]$Sign,
    [switch]$NoCore
)

$ErrorActionPreference = "Stop"
$Root    = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$SrcDir  = Join-Path $Root "src"
$TplDir  = Join-Path $Root "build\fpk-template"
$FpkDir  = Join-Path $Root "fpk\fnclash"
$DistDir = Join-Path $Root "dist"
$Fnpack  = Join-Path $Root "build\tools\fnpack.exe"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Say([string]$m, [string]$c = "Gray") { Write-Host $m -ForegroundColor $c }
function Fail([string]$m) { Write-Host "[x] $m" -ForegroundColor Red; exit 1 }

function Write-Lf([string]$path, [string]$text) {
    $t = $text -replace "`r`n", "`n" -replace "`r", "`n"
    $t = $t.TrimStart([char]0xFEFF)
    [IO.File]::WriteAllText($path, $t, $Utf8NoBom)
}
function Copy-Lf([string]$from, [string]$to) {
    $dir = Split-Path -Parent $to
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    Write-Lf $to ([IO.File]::ReadAllText($from, [Text.Encoding]::UTF8))
}

if (-not (Test-Path -LiteralPath $Fnpack)) { Fail "缺少 build\tools\fnpack.exe" }
if (-not (Test-Path -LiteralPath $SrcDir))  { Fail "缺少 src 目录" }

# x86 / arm 包内置对应架构的内核，落成 core/mihomo；
# all 包内置双架构内核（core/mihomo-arm64 + core/mihomo-amd64），platform=all 一个包通吃，
# 装完即用、首装不再联网取内核；只有 -NoCore 才打纯在线包（包内不带内核）。
$coreNames = switch ($Platform) {
    "x86"   { @("mihomo-amd64") }
    "arm"   { @("mihomo-arm64") }
    default { @("mihomo-arm64", "mihomo-amd64") }
}
if ($NoCore) { $coreNames = @() }
$singleCore = (($Platform -ne "all") -and ($coreNames.Count -eq 1))
foreach ($cn in $coreNames) {
    $cp = Join-Path $SrcDir "core\$cn"
    if (-not (Test-Path -LiteralPath $cp)) { Fail "缺少内核 $cp" }
}

Say ""
Say "  fnclash fpk 打包  $Version / $Platform ($(if ($coreNames.Count) { $coreNames -join ' + ' } else { '纯在线·不内置内核' }))" Cyan
Say "  ------------------------------------------------"

# --- 1. 清空工作目录 --------------------------------------------------------
if (Test-Path -LiteralPath $FpkDir) { Remove-Item -Recurse -Force -LiteralPath $FpkDir }
foreach ($d in @("app", "cmd", "config", "wizard")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $FpkDir $d) | Out-Null
}

# --- 2. manifest / config / wizard / 图标 ----------------------------------
$mf = [IO.File]::ReadAllText((Join-Path $TplDir "manifest"), [Text.Encoding]::UTF8)
$mf = $mf.Replace("__VER__", $Version).Replace("__PLATFORM__", $Platform)
if (-not $coreNames.Count) {
    $mfBefore = $mf
    $mf = $mf.Replace(
        "内置官方内核与 metacubexd 面板：装完即用、首装不依赖外网；能连通 GitHub 时自动换成更新的内核，不通就用包内版本。",
        "一个安装包通吃 x86_64 / arm64：首次安装按本机架构在线取一份官方内核（约 60 MB），装完即可用；取不到时应用照常装好，页面里点「检查并更新内核」或指定本地内核文件再补。")
    if ($mf -eq $mfBefore) { Fail "manifest desc 未命中纯在线文案，模板可能已改动" }
}
Write-Lf (Join-Path $FpkDir "manifest") $mf

Copy-Lf (Join-Path $TplDir "config\privilege") (Join-Path $FpkDir "config\privilege")
Copy-Lf (Join-Path $TplDir "config\resource")  (Join-Path $FpkDir "config\resource")
Copy-Lf (Join-Path $TplDir "wizard\install")   (Join-Path $FpkDir "wizard\install")
Copy-Lf (Join-Path $TplDir "wizard\config")    (Join-Path $FpkDir "wizard\config")
foreach ($ico in @("ICON.PNG", "ICON_256.PNG")) {
    Copy-Item -LiteralPath (Join-Path $TplDir $ico) -Destination (Join-Path $FpkDir $ico) -Force
}

# --- 3. cmd 生命周期脚本 ----------------------------------------------------
$cmds = @("main","install_init","install_callback","uninstall_init","uninstall_callback",
          "upgrade_init","upgrade_callback","config_init","config_callback")
foreach ($c in $cmds) {
    $s = Join-Path $TplDir "cmd\$c"
    if (-not (Test-Path -LiteralPath $s)) { Fail "模板缺少 cmd/$c" }
    Copy-Lf $s (Join-Path $FpkDir "cmd\$c")
}

# --- 4. app/ 载荷 ----------------------------------------------------------
$appRoot = Join-Path $FpkDir "app"
foreach ($m in @(
    @{ Src = "bin\fnclash";        Dst = "bin\fnclash" },
    @{ Src = "etc\fnclash.conf";   Dst = "etc\fnclash.conf" },
    @{ Src = "systemd\fnclash.service";        Dst = "systemd\fnclash.service" },
    @{ Src = "systemd\fnclash-action.service"; Dst = "systemd\fnclash-action.service" },
    @{ Src = "systemd\fnclash-action.path";    Dst = "systemd\fnclash-action.path" },
    @{ Src = "systemd\fnclash-fallback.service"; Dst = "systemd\fnclash-fallback.service" },
    @{ Src = "systemd\fnclash-watchdog.service"; Dst = "systemd\fnclash-watchdog.service" },
    @{ Src = "systemd\fnclash-watchdog.timer";   Dst = "systemd\fnclash-watchdog.timer" },
    @{ Src = "ui\config";         Dst = "ui\config" },
    @{ Src = "ui\index.cgi";      Dst = "ui\index.cgi" },
    @{ Src = "ui\index.html";     Dst = "ui\index.html" },
    @{ Src = "README.md";         Dst = "README.md" }
)) {
    $from = Join-Path $SrcDir $m.Src
    if (-not (Test-Path -LiteralPath $from)) { Fail "缺少源文件 src\$($m.Src)" }
    Copy-Lf $from (Join-Path $appRoot $m.Dst)
}

# 二进制: 图标、内核、面板（不做行尾归一）
$uiImg = Join-Path $appRoot "ui\images"
New-Item -ItemType Directory -Force -Path $uiImg | Out-Null
Copy-Item -LiteralPath (Join-Path $TplDir "ICON.PNG")     -Destination (Join-Path $uiImg "icon-64.png")  -Force
Copy-Item -LiteralPath (Join-Path $TplDir "ICON_256.PNG") -Destination (Join-Path $uiImg "icon-256.png") -Force

if ($coreNames.Count) {
    New-Item -ItemType Directory -Force -Path (Join-Path $appRoot "core") | Out-Null
    foreach ($cn in $coreNames) {
        if ($singleCore) {
            Copy-Item -LiteralPath (Join-Path $SrcDir "core\$cn") -Destination (Join-Path $appRoot "core\mihomo") -Force
        } else {
            Copy-Item -LiteralPath (Join-Path $SrcDir "core\$cn") -Destination (Join-Path $appRoot "core\$cn") -Force
        }
    }
}

# 地理库：GEOIP 规则用（内核 -d 目录下找 country.mmdb），随包带一份，装完即可离线用 GEOIP
$geoSrc = Join-Path $SrcDir "geo"
if (Test-Path -LiteralPath $geoSrc) {
    $geoDst = Join-Path $appRoot "geo"
    New-Item -ItemType Directory -Force -Path $geoDst | Out-Null
    Get-ChildItem -LiteralPath $geoSrc -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $geoDst $_.Name) -Force
        Say ("  地理库: " + $_.Name + " (" + [math]::Round($_.Length / 1MB, 1) + " MB)") DarkGray
    }
}

$panelSrc = Join-Path $SrcDir "panel"
if (-not (Test-Path -LiteralPath $panelSrc)) { Fail "缺少面板目录 src\panel" }
$panelDst = Join-Path $appRoot "panel"
Copy-Item -LiteralPath $panelSrc -Destination $panelDst -Recurse -Force

if ($coreNames.Count) {
    foreach ($cn in $coreNames) {
        $coreSize = [math]::Round((Get-Item -LiteralPath (Join-Path $SrcDir "core\$cn")).Length / 1MB, 1)
        Say "  内核: $cn ($coreSize MB)" DarkGray
    }
} else {
    Say "  内核: 不内置（安装时按本机架构在线获取）" DarkGray
}
Say "  面板: $((Get-ChildItem -LiteralPath $panelDst -Recurse -File).Count) 个文件" DarkGray

# --- 5. 打包 --------------------------------------------------------------
Push-Location $Root
try {
    if ($Sign) {
        $st = (& $Fnpack cert status 2>&1 | Out-String)
        if ($st -notmatch "certificate is ready") { Say $st.Trim() DarkGray; Fail "本机没有可用开发者证书，先 fnpack cert import" }
        $out = & $Fnpack build -d $FpkDir 2>&1
    } else {
        $out = & $Fnpack build --nosign -d $FpkDir 2>&1
    }
} finally { Pop-Location }
$out | ForEach-Object { Say "    $_" DarkGray }
if ($LASTEXITCODE -ne 0) { Fail "fnpack build 失败" }
$produced = Join-Path $Root "fnclash.fpk"
if (-not (Test-Path -LiteralPath $produced)) { Fail "未生成 fnclash.fpk" }

# --- 6. 落 dist 并逐项校验 ------------------------------------------------
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
$final = Join-Path $DistDir ("fnclash-{0}-{1}.fpk" -f $Version, $Platform)
Copy-Item -LiteralPath $produced -Destination $final -Force
Remove-Item -LiteralPath $produced -Force

$b0 = [IO.File]::ReadAllBytes($final)
if ($b0[0] -ne 0x1F -or $b0[1] -ne 0x8B) { Fail "产物不是 gzip(tar)，fpk 外壳丢失" }
Say "  [ok] fpk 外壳 gzip 魔数正确" Green

$work = Join-Path $env:TEMP ("fnclash-check-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force -Path $work | Out-Null
& tar -xzf $final -C $work
if ($LASTEXITCODE -ne 0) { Fail "fpk 无法解包" }

$pkgManifest = [IO.File]::ReadAllText((Join-Path $work "manifest"), [Text.Encoding]::UTF8)
$declared = (($pkgManifest -split "`n" | Where-Object { $_ -match "^\s*checksum\s*=" } | Select-Object -First 1) -replace ".*=\s*", "").Trim()
$actual = (Get-FileHash -LiteralPath (Join-Path $work "app.tgz") -Algorithm MD5).Hash.ToLower()
if ($declared -ne $actual) { Fail "checksum 不符: manifest=$declared 实际=$actual" }
Say "  [ok] checksum 匹配 app.tgz" Green

$entries = & tar -tzf (Join-Path $work "app.tgz")
$needList = @("bin/fnclash","etc/fnclash.conf",
              "systemd/fnclash.service","systemd/fnclash-action.service","systemd/fnclash-action.path","systemd/fnclash-fallback.service",
              "systemd/fnclash-watchdog.service","systemd/fnclash-watchdog.timer",
              "ui/config","ui/index.cgi","ui/index.html","ui/images/icon-64.png","ui/images/icon-256.png",
              "panel/index.html","geo/country.mmdb","geo/geosite.dat")
if ($coreNames.Count) {
    if ($singleCore) { $needList += "core/mihomo" } else { foreach ($cn in $coreNames) { $needList += "core/$cn" } }
}
foreach ($need in $needList) {
    if (-not ($entries -contains $need)) { Fail "app.tgz 缺少 $need" }
}
if (-not $coreNames.Count -and ($entries -contains "core/mihomo")) { Fail "纯在线包不应包含 core/mihomo" }
Say "  [ok] app.tgz 载荷齐全 ($($entries.Count) 个条目)" Green

foreach ($c in @("main","install_callback","uninstall_callback","upgrade_callback","config_callback")) {
    $b = [IO.File]::ReadAllBytes((Join-Path $work "cmd\$c"))
    if ($b -contains 13) { Fail "cmd/$c 含 CR，会在设备上执行失败" }
}
foreach ($s in @("bin\fnclash","ui\index.cgi")) {
    $b = [IO.File]::ReadAllBytes((Join-Path $appRoot $s))
    if ($b -contains 13) { Fail "$s 含 CR，设备上会直接失败" }
}
Say "  [ok] 脚本全部 LF，无 CR" Green

# Windows 上没有 POSIX 可执行位，fnpack 打出的 app.tgz 内一律 0666；
# 设备侧由 cmd/install_callback 的 chmod 补齐，这里只做提示，不作为失败条件。
$mode_sh = (& tar -tvzf (Join-Path $work "app.tgz") | Select-String "/?bin/fnclash$").Line
if ($mode_sh -notmatch "^-rwx") {
    Say "  [i] app.tgz 内 bin/fnclash 无执行位（Windows 打包必然如此），由 install_callback 的 chmod 补齐" DarkGray
    $chmodNeed = @("bin/fnclash","ui/index.cgi")
    if ($coreNames.Count) {
        if ($singleCore) { $chmodNeed += "core/mihomo" } else { foreach ($cn in $coreNames) { $chmodNeed += "core/$cn" } }
    }
    foreach ($need in $chmodNeed) {
        $cbText = [IO.File]::ReadAllText((Join-Path $work "cmd\install_callback"), [Text.Encoding]::UTF8)
        if ($cbText -notmatch [regex]::Escape($need)) { Fail "install_callback 没有对 $need 做 chmod" }
    }
    Say "  [ok] install_callback 覆盖了全部需要执行位的文件" Green
} else {
    Say "  [ok] app.tgz 内 bin/fnclash 带可执行位" Green
}

# --- 7. 指纹 --------------------------------------------------------------
& tar -xzf (Join-Path $work "app.tgz") -C $work
if ($LASTEXITCODE -ne 0) { Fail "app.tgz 无法解包" }
$appX = $work
$lines = New-Object System.Collections.Generic.List[string]
$lines.Add("# fnclash $Version / $Platform  fpk 内容指纹")
$lines.Add("# manifest.checksum (app.tgz md5) = $actual")
$lines.Add("# 生成时间 = $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')")
$lines.Add("# 签名 = $(if($Sign){'是'}else{'否 (侧载包)'})")
$lines.Add("")
$scanDirs = @((Join-Path $appX "bin"), (Join-Path $appX "etc"), (Join-Path $appX "ui"), (Join-Path $appX "systemd"))
Get-ChildItem -LiteralPath $scanDirs -Recurse -File |
    Sort-Object FullName | ForEach-Object {
        $rel = $_.FullName.Substring($appX.Length + 1).Replace("\", "/")
        $lines.Add(("{0}  {1}  {2}" -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower(), $rel, $_.Length))
    }
if ($coreNames.Count) {
    $coreRels = if ($singleCore) { @("core/mihomo") } else { $coreNames | ForEach-Object { "core/$_" } }
    foreach ($rel in $coreRels) {
        $cp = Join-Path $appX ($rel.Replace("/", "\"))
        $lines.Add(("{0}  {1}  {2}" -f (Get-FileHash -LiteralPath $cp -Algorithm SHA256).Hash.ToLower(), $rel, (Get-Item -LiteralPath $cp).Length))
    }
} else {
    $lines.Add("# 内核：不内置（纯在线包，首次安装按本机架构在线获取）")
}
$lines.Add("# 面板文件数 = $((Get-ChildItem -LiteralPath (Join-Path $appX 'panel') -Recurse -File).Count)")
[IO.File]::WriteAllLines("$final.contents.txt", $lines, $Utf8NoBom)

$sha = (Get-FileHash -LiteralPath $final -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$final.sha256", ("{0}  fnclash-{1}-{2}.fpk`n" -f $sha, $Version, $Platform), $Utf8NoBom)

Remove-Item -Recurse -Force -LiteralPath $work

$sizeMB = [math]::Round((Get-Item -LiteralPath $final).Length / 1MB, 1)
Say ""
Say "  产物: $final"
Say "  大小: $sizeMB MB"
Say "  SHA256: $sha"
Say ""
