# fnclash · Clash(Mihomo) 代理（fnOS fpk）

把原来「Docker + compose 起 clash + yacd」的玩法换成原生应用包：内核、面板、订阅管理都在同一个 fpk 里，装完即用，不再依赖 Docker。

## 包内结构（设备侧落位）

| 路径 | 内容 |
| --- | --- |
| `/usr/local/fnclash/bin/fnclash` | 控制脚本（启停/订阅/端口/TUN/内核更新） |
| `/usr/local/fnclash/core/mihomo` | 实际运行的内核（安装/启动时就地挑本机架构那一份放到这里） |
| `/usr/local/fnclash/core/mihomo-arm64`、`core/mihomo-amd64` | `all` 包按架构各带一份内核；`core/mihomo` 缺失时先就地挑一份，不再联网等超时 |
| `/usr/local/fnclash/panel/` | metacubexd 面板静态文件 |
| `/usr/local/fnclash/ui/` | 桌面入口页面（fnOS CGI，路径 `/cgi/ThirdParty/fnclash/index.cgi/`） |
| `/etc/fnclash/fnclash.conf` | 运行配置（端口、密钥、订阅、TUN） |
| `/var/lib/fnclash/` | 运行状态：`config.yaml`、`sub.yaml`（当前源那一份）、`subs/`（各源缓存与选点）、`ui/`、`action/` |

## 端口

- `7890`：HTTP/SOCKS 混合代理端口（局域网可用）
- `9090`：面板与 RESTful API（面板地址 `http://NAS:9090/ui/`；经飞牛远程打开时面板端口不在隧道里，页面会直接给出局域网 / IPv6 两个直连地址）

## 内核配置怎么来

内核配置由控制脚本全量生成，订阅只作为一份本地 `proxy-providers`（`type: file`，读 `sub.yaml`）使用 —— 这样机场订阅里的端口、密钥、模式都覆盖不了本机设置，内核也不需要自己联网：

```
mixed-port / external-controller / secret / external-ui  ← 本机 fnclash.conf
proxy-providers.sub = file → ./sub.yaml                  ← 当前生效那一槽的内容
proxy-groups / rules                                    ← 固定在生成的 config.yaml
```

各订阅槽在页面上管理（4 个槽，各有缓存与选点记忆），`sub.yaml` 由控制脚本从「当前源」复制而来，不手改。

## 配置来源：按订阅生成 / 当前源整份生效

配置来源不是单独的一张卡片，而是由「当前源」那一槽的内容决定（页面「订阅源」卡片顶部有「配置来源」一行实时显示）：

| 形态 | 内核读的 `config.yaml` | 怎么来的 |
| --- | --- | --- |
| 按订阅生成 | 脚本全量生成，订阅取「当前源」的 `subs/<槽号>.yaml` | 该槽是订阅地址，或本机 yaml 只提供节点（没有 `proxy-groups` / `rules`） |
| 完整配置（当前源整份生效） | 该槽缓存的原文 + 自动补的接入行 | 该槽是导入的整份 yaml，或本机 yaml 自带 `proxy-groups` / `rules` |
| 未设置源 | 直连兜底的空跑配置 | 四个槽都空着 |

判断规则：槽的 `KIND`（`sub` / `file` / `yaml`）为 `file` 或 `yaml`，且文件里有顶层 `proxy-groups:` 或 `rules:`，就整份生效；否则仍按订阅生成。旧版的「导入配置文件」独立模式在安装/升级时自动迁进第一个空槽（名称「自定义配置」），`custom.yaml` 原文保留不再参与生成。

导入流程（每槽状态行右侧的「导入」：可粘贴，也可选 `.yaml` 文件）：

1. 正文落到队列目录，请求文件里带上槽号、名称与正文文件名
2. 拼一份候选配置：原文照用，只在缺 `external-controller` / `secret` / `external-ui` 时补上，保证面板与 API 仍可登录
3. 用内核自带 `-t` 校验候选配置，不通过就原样不动（该槽旧内容与状态保持不变），页面写清失败原因
4. 通过后存为该槽缓存 `subs/<槽号>.yaml`（600），`KIND=yaml`，并立即切到该槽生效

「导出」下发该槽当前的 yaml（`./?dl=slot<槽号>`）；卡片底部另有「下载当前生效配置」（`./?dl=config`）。

机场给的完整配置（`port` / `socks-port` / `redir-port` / `mixed-port` 那一套）可直接导入，参考 `examples/clash-fnos-ready.yaml`：端口收敛成 `mixed-port: 7890`、`allow-lan: true` 加 `bind-address: "*"`、`external-controller` 绑 `0.0.0.0:9090`（不写死 IP，NAS 换地址也不用改），面板地址就是 `http://<NAS-IP>:9090/ui/`。这份示例的节点、策略组、规则原样保留，只去掉 Clash-for-Android 专用键、修掉 sniffer 里 HTTP 误写成 443 的端口。

## 常用命令（SSH）

```bash
fnclash status                 # 运行状态
fnclash restart                # 重启内核
fnclash sub list                # 4 个槽：槽号 / 是否当前 / 名称 / 地址 / 类型
fnclash sub set "https://…"     # 写进 1 号槽、拉取校验并立即生效（地址留空即清空该槽）
fnclash sub update [槽号]       # 拉取指定槽（默认当前源），合格才换缓存
fnclash sub use 2               # 切换当前源到 2 号槽
fnclash port 7891              # 改代理端口
fnclash tun on|off             # TUN 接管本机流量（分流规则不变）
fnclash cfg set /root/my.yaml  # 导入完整 yaml（校验后生效）
fnclash cfg clear              # 回到按订阅生成
fnclash cfg show               # 打印当前生效的 config.yaml
fnclash cfg test /root/my.yaml # 只校验不生效
fnclash core update            # 拉最新内核（直连→镜像依次试）
fnclash core update v1.19.36   # 指定版本
fnclash core bootstrap         # 手动跑一次“首装自检”（在线优先、离线保底）
fnclash core install /path/mihomo-arm64        # 离线文件替换（.gz 或裸二进制都行）
fnclash core mirrors           # 看当前配置的镜像
fnclash dns on|off           # 是否对外提供 DNS（53 端口，干净解析 + 广告拦截）
fnclash dns adblock on|off     # 广告/追踪域名是否在 DNS 层拒解析
fnclash fallback on|off       # 停服务时是否用直连兜底占住代理端口（默认 on）
fnclash uninstall              # 卸载（保留订阅与选点记录）
fnclash uninstall --purge      # 连订阅一起清掉
```

## 内核更新：首装自检 + 三条通道（首装不怕被墙）

包内自带内核，所以安装与首启完全不需要外网。装好后脚本会在后台自动做一次**首装自检**：查 GitHub 最新版本，能连通且有比内置更新的版本就直接换成在线版本，任何一步失败（不可达、超时、架构不符、文件坏）都保留包内内核，安装结果不受网络影响。自检结果写在页面「运行状态 → 内核来源」一行（`已在线更新到 vX` / `GitHub 不可达，使用内置内核 vX`），日志在 `/var/lib/fnclash/core-bootstrap.log`。

需要手动换版本时，走下面三条通道，按顺序自动尝试：

1. 直连 GitHub：`mihomo-linux-<arch>-v<tag>.gz`
2. 镜像前缀：`FC_GH_MIRRORS` 默认已配（`/etc/fnclash/fnclash.conf`，空格分隔，如 `https://ghproxy.net/ https://ghfast.top/ https://gh-proxy.com/`，末尾斜杠必需）；直连不通就逐个套前缀重试，查版本用的 api.github.com 同样走镜像。单次超时压缩到查版本 8 秒、下载 20 秒
3. 离线文件：任意能上网的机器下载 `.gz` 或裸二进制后传到 NAS，执行 `fnclash core install <文件>`；脚本先试跑 `-v` 确认架构与可执行性，再原子替换并重启，旧内核留作 `core/mihomo.bak`

替换前都会校验新二进制在本机能否执行，所以拿错架构的文件不会把服务搞挂。

## 局域网 DNS：干净解析 + 去广告

开关在页面「局域网 DNS」两张下拉，对应 `FC_DNS_LAN`（默认 off）与 `FC_ADBLOCK`（默认 on）。开启后内核在 53 端口对外提供 DNS，路由器的 DHCP 把下发 DNS 改成本机地址，局域网设备就来这儿解析：

- `enhanced-mode: normal`，返回**真实 IP**，不是 `198.18.x.x` 假地址——fake-ip 模式下设备拿到假地址，除了走代理之外哪儿也去不了，所以不提供这个选项。
- 上游优先 DoH（`doh.pub` / `dns.alidns.com`），回落到 `223.5.5.5`、`119.29.29.29`：解析不被投毒，这是「干净解析」的部分。
- 广告/追踪域名用随包的 `geosite.dat`（`category-ads-all`，917 条规则集）在 DNS 层直接回 `REFUSED`，设备连地址都拿不到、也就不会发起连接；自动生成模式下还会额外加一条 `GEOSITE,category-ads-all,REJECT` 兜住域名之外的请求。
- 只换解析，不换路径：设备流量该直连还是直连、该走代理还走代理。改 DNS 不会让设备翻墙，也不改变 `allow-lan` 的语义。
- 53 被别的服务占用时不抢占，只在页面提示「端口被占用（未监听）」，内核照常启动，不会因为 DNS 起不来把代理一起搞挂。
- 导入了自定义 yaml 时，`dns` 与 `hosts` 两段由应用统一接管（和端口/TUN 一样），原文不改；`proxy-server-nameserver` 用公共 DNS 而不是指向自己的 53，避免 TUN 的 `dns-hijack any:53` 把这条查询劫回自己形成回环。
- 本机暂停服务时，兜底实例会一起接住 53（只做直连解析、不再拦广告），指向它的设备不会因为停服务解析不了。

## 停止兜底：停服务不把局域网设备弄断网

局域网设备把代理指向 NAS 的 7890 后，服务一停端口就没了，设备侧表现为“整网断流”。所以停服务时应用会用一个同包内核的极简实例（`fnclash-fallback.service`）继续占住 7890，只做**直连转发**：不接管流量、不按规则分流、不走任何节点，连接按本机默认路由（路由器）出去。也就是说停掉的是“翻墙”，不是“网络”。

- 服务重新启动或重启时，兜底实例先被撤下，再起主实例；两个单元互相 `Conflicts`，同一时刻只占一个端口。
- 开关在页面「端口与模式 → 应用停止策略」，对应 `FC_FALLBACK=on|off`（默认 on）。页面「运行状态 → 停止时兜底直连」随时显示是待命还是已接管。
- 兜底配置每次停服务时重新生成在 `/var/lib/fnclash/fallback/config.yaml`，跟随当前的代理端口与 `allow-lan` 设置；卸载时随程序一起清掉。

## 边界与注意事项

- 只写本应用自有路径与自有 systemd 单元（`fnclash.service`、`fnclash-action.path/.service`、`fnclash-fallback.service`、`fnclash-watchdog.service/.timer`），不碰系统其它服务。
- TUN 需要 root 与 `/dev/net/tun`；关闭 TUN 时只提供代理端口（默认 7890，可在页面改），不接管本机流量。
- 订阅必须是 Clash / Mihomo 格式的 yaml；只有 base64 节点列表的订阅需先在机场侧选「Clash」格式。
- 面板密码 = `/etc/fnclash/fnclash.conf` 的 `FC_SECRET`，页面里可直接复制。
- 地理库：包内带 `country.mmdb`（`/usr/local/fnclash/geo/`），安装时放到 `/var/lib/fnclash/`，`GEOIP,CN` 这类规则离线也能用；`geox-url` 只在该文件缺失时兜底下载（走镜像）。`cfg test` / 导入校验都用内核 `-t -d /var/lib/fnclash`，和运行时的查找路径一致。
