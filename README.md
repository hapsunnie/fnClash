# fnClash · fnOS 上的 Clash(Mihomo) 代理应用

把原来「Docker + compose 起 clash + 一个网页面板」的玩法，做成 fnOS 原生 fpk：内核、面板、订阅管理、启停都在同一个包里，装完即用，不依赖 Docker。

- **内核随包、装完即用**：`all` 包一个包通吃 x86_64 / arm64，包内按架构各带一份 mihomo 官方内核（`core/mihomo-arm64`、`core/mihomo-amd64`），首装就地挑本机那份，不依赖外网；`x86` / `arm` 包只带对应那一份，包体更小。能连通 GitHub 且发现有更新版本时，后台自动换成在线版本。
- **桌面入口一页管完**：运行状态（TUN、兜底直连、局域网直连、局域网 DNS、广告拦截都是这一卡里的拨动开关）、订阅源槽（含整份 yaml 的导入与导出）、代理端口、内核更新，全在「Clash 代理」页面里，不用 SSH。
- **多订阅源槽**：4 个槽位，每个槽可以是一条订阅地址、一份本机 yaml 路径，或直接导入的整份配置；一行一个槽，地址栏改了（填新地址或删空）点「应用」等于入槽并立即生效，地址没改点「应用」等于切到这个槽，每槽带一对「导入 / 导出」。各槽独立拉取与校验、各自记得自己的手挑节点，切来切去不互相顶掉。
- **局域网设备直接用**：设备把 HTTP/SOCKS 代理指向 `NAS 地址:7890` 即可；面板在 `9090` 端口。
- **节点组手动 + 自动**：`节点选择` 仍是手动点，组内可挂 `自动选择` 与各地域组（香港、日本、美国…），地域组自己按延迟挑活节点；地域按订阅里的节点名自动生成，换机场不用改配置。
- **出问题自己恢复**：内置看门狗每 30 秒从代理端口真探活一次，连续两次不通就自动重启内核并留痕（`/var/lib/fnclash/events.log`）。
- **停服务不断网**：停止应用时，代理端口交给同包内核的直连兜底实例，指向它的设备不会因为停服务而断流。
- **可当局域网 DNS 用**：干净解析（DoH 上游、返回真实 IP）+ 广告/追踪域名在 DNS 层直接拒解析，设备只换解析、流量路径不变。
- **两种配置来源**：填订阅（多源可选当前源）自动生成，或直接导入机场/手写的完整 Clash yaml（导入前用内核 `-t` 校验，失败原样不动）。

## 下载

安装包只通过 **[Releases](https://github.com/hapsunnie/fnClash/releases)** 发布，每个版本附 fpk 与同名校验文件：

| 附件 | 用途 |
| --- | --- |
| `fnclash-<版本>-all.fpk` | 一个包通吃 x86_64 / arm64，包内带双架构内核，首装即用、不依赖外网（约 130 MB） |
| `fnclash-<版本>-x86.fpk` | x86_64 的 NAS，只带 amd64 内核，包体更小 |
| `fnclash-<版本>-arm.fpk` | arm64 的 NAS（RK 系列等），只带 arm64 内核 |
| `*.fpk.sha256` | 下载后校验用：`sha256sum -c fnclash-<版本>-all.fpk.sha256` |
| `*.fpk.contents.txt` | 包内每个文件的 SHA256 与大小，用来核对「这个包到底装了什么」 |

仓库里的 `dist/` 只是本地构建输出，不作为下载入口；历史版本的包都在 Releases 页的 Assets 里。

## 安装

1. 从 Releases 下载 fpk：不想分辨架构就用 `-all`（包内双架构内核，离线可装），想省包体就用 `-x86` / `-arm`，并校验一次 `.sha256`。
2. 在 fnOS 应用中心「手动安装」选择该 fpk；安装向导里只有一项 TUN 开关，默认关闭。
3. 桌面出现「Clash 代理」图标，点开就是主页面。

安装动作只做四件事：程序落位到 `/usr/local/fnclash`、写 `/etc/fnclash/fnclash.conf`、在 `/var/lib/fnclash` 放配置与面板、注册本应用自有的 systemd 单元。不碰存储空间里的数据，也不动系统其它服务。

## 三步就能上网

1. **填订阅**：页面「订阅源」里在 1 号槽粘一条 Clash / Mihomo 格式的订阅链接（或一份本机 yaml 的绝对路径），点「应用」即生效；要换机场就在别的槽再存一条并点「应用」，页面会自动切到刚保存的那一槽。整份 yaml 用该行的「导入」，导出用「导出」。
2. **选节点**：页面「控制面板 → 打开面板」（`http://NAS地址:9090/ui/`，密码就是页面上的 API 密码），在代理组里选一个节点。
3. **指向它**：手机/电脑把 HTTP 代理设成 `NAS 地址` + `7890`（HTTP 与 SOCKS 同一个端口）。需要 NAS 自己出网也走代理时，再打开 TUN。

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/使用说明.md](docs/使用说明.md) | 安装、首次配置、各客户端怎么设代理、TUN / 局域网 DNS / 停止兜底 / 自定义 yaml / 内核更新的用法与注意事项、常见问题 |
| [docs/代码说明.md](docs/代码说明.md) | 代码结构与数据流、控制脚本各子命令的实现、配置生成与合成规则、动作队列与页面 CGI、systemd 单元、fpk 打包流程、设计取舍 |
| [docs/发布流程.md](docs/发布流程.md) | 怎么发一个 Release：版本号、tag、附件清单、说明正文模板、发布前检查 |

## 仓库结构

```
src/            应用源码（打包时原样进包）
  bin/fnclash       控制脚本：启停、订阅、端口、TUN、DNS、内核更新、动作队列
  core/             两套架构的 mihomo 内核（打包时按平台取其一，改名为 core/mihomo）
  panel/            metacubexd 面板静态站点
  ui/               桌面入口页面（fnOS CGI + 模板 + 图标）
  etc/              运行配置模板 fnclash.conf
  systemd/          六个自有单元：主服务、动作队列、兜底实例、看门狗 service+timer
  geo/              country.mmdb / geosite.dat（离线也能跑 GEOIP / GEOSITE）
build/          打包脚本与 fpk 骨架（manifest、cmd 生命周期、wizard、图标、fnpack.exe）
examples/       可直接导入的完整 Clash yaml 样例
dist/           本地构建输出（安装包发布在 Releases，仓库内不作为下载入口）
fpk/            打包工作目录（每次构建重建）
```

## 从源码打包

需要 Windows + PowerShell 7、`build/tools/fnpack.exe`，以及在 fnOS 开发者平台申请的开发者证书（`fnpack cert import` 导入一次）。

```powershell
pwsh -File build\build-fpk.ps1 -Version 1.0.0 -Platform all -Sign     # 双架构内核都带上（约 130 MB）
pwsh -File build\build-fpk.ps1 -Version 1.0.0 -Platform x86 -Sign    # 只带 amd64 内核
pwsh -File build\build-fpk.ps1 -Version 1.0.0 -Platform arm -Sign    # 只带 arm64 内核
pwsh -File build\build-fpk.ps1 -Version 1.0.0 -Platform all -NoCore  # 纯在线包（不带内核，约 7 MB）
```

产物在 `dist/`：`fnclash-<版本>-<平台>.fpk` 加同名 `.sha256` 与 `.contents.txt`（包内文件指纹，用于追溯「这个包到底装了什么」）。脚本会把所有文本文件统一成 LF、检查 app.tgz 里必备条目、校验签名与包结构，任一项不通过就失败退出。

## 边界

- 只写本应用自有路径（`/usr/local/fnclash`、`/etc/fnclash`、`/var/lib/fnclash`）与自有 systemd 单元，不碰系统其它服务。
- 以 root 运行：TUN 需要 `CAP_NET_ADMIN` 与 `/dev/net/tun`，兜底与 53 端口需要绑定特权端口。
- 订阅必须是 Clash / Mihomo 格式的 yaml；只有 base64 节点列表的订阅，请先在机场侧切到「Clash」格式再复制链接。

## 第三方来源

- 内核：[MetaCubeX/mihomo](https://github.com/MetaCubeX/mihomo)
- 面板：[MetaCubeX/metacubexd](https://github.com/MetaCubeX/metacubexd)
- 地理/域名库：MetaCubeX 的 geo 数据

各组件遵循其自身许可；本仓库只做 fnOS 应用层的封装与集成。