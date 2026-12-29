#!/bin/bash
# =============================================================================
#  fnclash 内嵌页面 (fnOS CGI)
#  访问路径: /cgi/ThirdParty/fnclash/index.cgi/
#  数据来源: /var/lib/fnclash/ui.tsv（由 fnclash snapshot 生成，只读）
#  写操作:   只把「动词 + 白名单参数」写成请求文件，
#            由 root 侧 fnclash-action.path 触发 fnclash action-drain 执行。
#            本 CGI 自身不执行任何提权动作。
# =============================================================================
set -u
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH
umask 022

SELF_DIR=${0%/*}
[ "$SELF_DIR" = "$0" ] && SELF_DIR=.
case "$SELF_DIR" in /*) ;; *) SELF_DIR=$PWD/$SELF_DIR ;; esac
TPL="$SELF_DIR/index.html"
STATE_DIR="${FC_STATE_DIR:-/var/lib/fnclash}"
TSV="$STATE_DIR/ui.tsv"
ADIR="$STATE_DIR/action"
BIN=/usr/local/fnclash/bin/fnclash
# 查询串只拆一次：避免各处 ${QS//&/ } 之后让 shell 再做通配展开
IFS='&' read -ra QP <<< "${QUERY_STRING:-}"

# 纯 bash 转义：原来每调一次就 fork 一个 sed，页面渲染里二十多处调用＝二十多个进程。
# bash 的 ${var//pat/rep} 里 rep 的 & 是普通字符，不像 sed 那样代表匹配原文，可以安全直写。
h() { local s="${1:-}"
      s=${s//&/&amp;}; s=${s//</&lt;}; s=${s//>/&gt;}; s=${s//\"/&quot;}
      printf '%s' "$s"; }
# esc：把转义结果直接写进调用方指定的变量，省掉每个字段一次 fork
esc() { # esc <变量名> <原文>
  local -n _e="$1"; local s="${2:-}"
  s=${s//&/&amp;}; s=${s//</&lt;}; s=${s//>/&gt;}; s=${s//\"/&quot;}
  _e="$s"; }

# 拼接式替换：bash 5.2 的 ${var//pat/rep} 里 rep 中的 & 代表「匹配到的原文」，
# 直接把含 & 的值（订阅地址、HTML 实体）塞进去会被悄悄改写，所以一律用 %% / # 拼接。
# 结果放在 sp，避免每行每键起一个子 shell（ARM 上会很慢）。
sp=""
setp() { # setp <行> <占位符> <值>
  local l="$1" ph="${2:-}" v="$3"
  case "$ph" in '') sp="$l"; return 0 ;; esac
  case "$l" in
    *"$ph"*) sp="${l%%"$ph"*}$v${l#*"$ph"}" ;;
    *)       sp="$l" ;;
  esac
}

udec() { local s="$1"; s=${s//+/ }; printf '%b' "${s//%/\\x}"; }

# 布尔项统一做成拨动开关：只有「开/关」两态，点一下提交相反状态（动词沿用 tun/fallback/dns/…）
# 开关 HTML 直接写进变量：5 个开关原来=5 个 fork
sw_set() { # sw_set <变量名> <动词> <on|off>
  local -n _s="$1"
  if [ "${3:-off}" = "on" ]; then
    _s="<input type=\"checkbox\" class=\"sw\" data-verb=\"$2\" title=\"点击关闭\" onchange=\"swGo(this)\" checked>"
  else
    _s="<input type=\"checkbox\" class=\"sw\" data-verb=\"$2\" title=\"点击开启\" onchange=\"swGo(this)\">"
  fi
}

# 一次性把快照读进内存：val() 原来每取一个键就 fork 一个 awk，单次请求要起二十多个进程
# （ARM 实测约 0.3 s / 次，页面每 10 秒轮询一次，纯属自找）
declare -A UI=()
if [ -r "$TSV" ]; then
  while IFS=$'\t' read -r _k _v || [ -n "${_k:-}" ]; do
    [ -n "${_k:-}" ] || continue
    UI["$_k"]="${_v:-}"
  done < "$TSV"
fi
val() { # 从内存快照取一个键的值
  printf '%s' "${UI[${1:-}]:-}"
}

token_make() {
  local seed mid="" bid=""
  IFS= read -r mid < /etc/machine-id 2>/dev/null || mid=""
  IFS= read -r bid < /proc/sys/kernel/random/boot_id 2>/dev/null || bid=""
  seed="$mid$bid"
  if command -v sha256sum >/dev/null 2>&1; then
    printf '%s' "$seed" | sha256sum | cut -c1-16
  else
    printf '%s' "$seed" | md5sum | cut -c1-16
  fi
}
TOKEN=$(token_make)

# --- 状态读取 -----------------------------------------------------------------
RUN=$(val RUN); [ -n "${RUN:-}" ] || RUN=0
CORE=$(val CORE); [ -n "${CORE:-}" ] || CORE="unknown"
MIXED=$(val MIXED); [ -n "${MIXED:-}" ] || MIXED=7890
API=$(val API); [ -n "${API:-}" ] || API=9090
SECRET=$(val SECRET)
TUN=$(val TUN); [ -n "${TUN:-}" ] || TUN=off
TUNSTATE=$(val TUNSTATE)
SUB=$(val SUB); [ -n "${SUB:-}" ] || SUB=""
SUBUPD=$(val SUBUPD)
BOOT=$(val BOOT)
COREUPD=$(val COREUPD); [ -n "${COREUPD:-}" ] || COREUPD="尚未手动更新"
FALLBACK=$(val FALLBACK); [ -n "${FALLBACK:-}" ] || FALLBACK="待命"
DNSLAN=$(val DNSLAN); [ -n "${DNSLAN:-}" ] || DNSLAN="读取中…（正在刷新状态）"
ADBLOCK=$(val ADBLOCK); [ -n "${ADBLOCK:-}" ] || ADBLOCK="读取中…（正在刷新状态）"
LANDIRECT=$(val LANDIRECT); [ -n "${LANDIRECT:-}" ] || LANDIRECT="读取中…（正在刷新状态）"
TUNON=$(val TUNON); [ -n "${TUNON:-}" ] || TUNON=off
FBON=$(val FBON); [ -n "${FBON:-}" ] || FBON=on
LANDON=$(val LANDON); [ -n "${LANDON:-}" ] || LANDON=on
DNSON=$(val DNSON); [ -n "${DNSON:-}" ] || DNSON=off
ADON=$(val ADON); [ -n "${ADON:-}" ] || ADON=on
CFGMODE=$(val CFGMODE); [ -n "${CFGMODE:-}" ] || CFGMODE=auto
CFGNOTE=$(val CFGNOTE)
SUBNOTE=$(val SUBNOTE)
SUBPROTO=$(val SUBPROTO); [ -n "${SUBPROTO:-}" ] || SUBPROTO="读取中…（正在刷新状态）"
LANIP=$(val LANIP)
BYPASS=$(val BYPASS); [ -n "${BYPASS:-}" ] || BYPASS="localhost,127.0.0.1,192.168.*,10.*,172.16.*,*.local,*.5ddd.com"
IPV6=$(val IPV6)

# --- 订阅源槽列表 -------------------------------------------------------------
# 每槽一行：槽号 + 名称 + 来源地址 + 【应用】；下面一行左边是状态、右边是【导出】【导入】。
# 地址填 http(s) 就是订阅源；填本机 yaml 路径就是那个文件；整份 yaml 走「导入」落到该槽。
# 数据来自 root 侧 fnclash snapshot 写的 subs.tsv（8 列，最后一列是 KIND），这里只读不写。
sub_rows() {
  local f="$STATE_DIR/subs.tsv" i flag name url nodes at note kind cls meta val r=""
  [ -r "$f" ] || return 0
  while IFS=$'\t' read -r i flag name url nodes at note kind || [ -n "${i:-}" ]; do
    [ -n "${i:-}" ] || continue
    # 空字段在表里是 "-" 占位（防制表符折叠导致列错位），这里还原成空
    [ "${name:-}" = "-" ] && name=""
    [ "${url:-}" = "-" ] && url=""
    [ "${at:-}" = "-" ] && at=""
    [ "${note:-}" = "-" ] && note=""
    cls=""; meta=""
    if [ "${flag:-0}" = "1" ]; then cls=" srow-on"; meta="当前源"; fi
    case "${nodes:-}" in ''|0|*[!0-9]*) : ;; *) meta="${meta}${meta:+ · }${nodes} 个节点" ;; esac
    [ -n "${at:-}" ] && meta="${meta}${meta:+ · }${at}"
    [ -n "${note:-}" ] && meta="${meta}${meta:+ · }${note}"
    # 导入的 yaml 槽也把来源（file:///var/lib/fnclash/subs/N.yaml）显示出来：
    # 地址栏空着会让「应用」按清空处理，用户一点就把自己刚导入的整份配置删了
    val="${url:-}"
    [ -n "$meta" ] || meta="未设置"
    esc EN "${name:-}"; esc EV "$val"; esc EM "$meta"
    r="$r<div class=\"srow$cls\">"$'\n'
    r="$r  <form method=\"post\" action=\"./\" class=\"sform\">"$'\n'
    r="$r    <input type=\"hidden\" name=\"tok\" value=\"$TOKEN\">"$'\n'
    r="$r    <input type=\"hidden\" name=\"verb\" value=\"subsave\">"$'\n'
    r="$r    <input type=\"hidden\" name=\"a1\" value=\"$i\">"$'\n'
    r="$r    <span class=\"sno\">$i</span>"$'\n'
    r="$r    <input type=\"text\" name=\"a2\" class=\"sname\" placeholder=\"名称（可留空）\" value=\"$EN\">"$'\n'
    r="$r    <input type=\"text\" name=\"a3\" class=\"surl\" placeholder=\"https://… 订阅地址\" value=\"$EV\">"$'\n'
    r="$r    <button type=\"submit\" title=\"地址改了：保存并立即生效；地址没改：切到这个槽\">应用</button>"$'\n'
    r="$r  </form>"$'\n'
    r="$r  <div class=\"smeta\"><span class=\"stxt\">$EM</span><span class=\"sops\">"$'\n'
    r="$r    <a href=\"./?dl=slot$i\">导出</a><a href=\"#\" onclick=\"toggleImp($i);return false\">导入</a>"$'\n'
    r="$r  </span></div>"$'\n'
    r="$r  <div class=\"imp\" id=\"imp$i\" style=\"display:none\">"$'\n'
    r="$r    <textarea id=\"impText$i\" spellcheck=\"false\" placeholder=\"粘贴完整的 yaml（含 proxies、proxy-groups、rules 等段），或选择 .yaml 文件；内核校验通过才替换槽 $i 的内容\"></textarea>"$'\n'
    r="$r    <div class=\"btns\">"$'\n'
    r="$r      <input type=\"file\" id=\"impFile$i\" accept=\".yaml,.yml,.txt\" style=\"display:none\" onchange=\"readImp($i, this)\">"$'\n'
    r="$r      <button type=\"button\" class=\"ghost\" onclick=\"document.getElementById('impFile$i').click()\">选择文件</button>"$'\n'
    r="$r      <button type=\"button\" onclick=\"impGo(this, $i)\">导入到槽 $i</button>"$'\n'
    r="$r    </div>"$'\n'
    r="$r  </div>"$'\n'
    r="$r</div>"$'\n'
  done < "$f"
  printf '%s' "$r"
}

# --- 状态自动刷新 --------------------------------------------------------------
# ui.tsv 由 root 侧 fnclash snapshot 生成，页面看不到它是否已经过期：升级后旧快照里
# 没有新键，页面就会一直显示默认值（DNS 开关曾经永远停在「未开启」就是这个原因）。
# 这里在快照过期时往动作队列塞一个 refresh（root 侧只补跑一次 snapshot），节流 6 秒。
mtime_of() {
  local f="$1" t=""
  [ -f "$f" ] || { printf '0'; return 0; }
  t=$(stat -c %Y "$f" 2>/dev/null || date -r "$f" +%s 2>/dev/null || echo "")
  case "$t" in ''|*[!0-9]*) t=0 ;; esac
  printf '%s' "$t"
}
ui_refresh_if_stale() {
  local now mt last miss
  [ -d "$ADIR/q" ] || return 0
  now=${EPOCHSECONDS:-}
  [ -n "$now" ] || now=$(date +%s 2>/dev/null)
  case "$now" in ''|*[!0-9]*) return 0 ;; esac
  mt=$(mtime_of "$TSV"); last=$(mtime_of "$ADIR/.ui.refresh")
  # 只在快照「缺键」或「两分钟没更新」时补刷一次：页面每 4 秒轮询一次，
  # 若按秒级阈值判过期，就会每两轮触发一次 root 动作，纯属空转（实测每 8 秒一次）
  miss=0
  for _k in RUN MIXED TUN TUNSTATE TUNON FBON LANDON DNSON ADON FALLBACK \
            DNSLAN ADBLOCK LANDIRECT LANIP BYPASS IPV6; do
    [ -n "${UI[$_k]+x}" ] || { miss=1; break; }
  done
  if [ "$miss" != "1" ] && [ $((now - mt)) -lt 120 ]; then return 0; fi
  [ $((now - last)) -lt 30 ] && return 0
  if printf 'refresh\n\n\n' > "$ADIR/q/$(date +%s)-$$-${RANDOM}.req" 2>/dev/null; then
    touch "$ADIR/.ui.refresh" 2>/dev/null
    [ -x "$BIN" ] && (systemctl start fnclash-action.service >/dev/null 2>&1 &)
  fi
  return 0
}
ui_refresh_if_stale

# --- JSON 接口（供页面轮询）---------------------------------------------------
want_json=0
for _p in "${QP[@]}"; do [ "$_p" = "fmt=json" ] && want_json=1; done
if [ "$want_json" = 1 ]; then
  # 轮询接口每 4 秒被叫一次，原来每个字段套一个 $(jesc ...)＝17 个 fork；
  # 现在统一按「算一次、放进变量」的做法，一次轮询零子进程。
  jset() { # jset <变量名> <原文>
    local -n _j="$1"; local s="${2:-}"
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//$'\t'/ }
    _j="$s"
  }
  jset j_core "$CORE";        jset j_boot "${BOOT:-}"
  jset j_coreupd "$COREUPD";  jset j_cfgmode "$CFGMODE"
  jset j_tunstate "${TUNSTATE:-}"; jset j_fallback "$FALLBACK"
  jset j_dns "$DNSLAN";       jset j_adblock "$ADBLOCK"
  jset j_subupd "$SUBUPD";    jset j_landirect "$LANDIRECT"
  jset j_cfgnote "${CFGNOTE:-}"; jset j_subnote "${SUBNOTE:-}"
  jset j_subproto "$SUBPROTO"
  printf 'Content-Type: application/json; charset=utf-8\r\nCache-Control: no-store\r\n\r\n'
  printf '{"run":%s,"core":"%s","boot":"%s","coreupd":"%s","cfgmode":"%s","mixed":"%s","api":"%s","tun":"%s","tunstate":"%s","fallback":"%s","dns":"%s","adblock":"%s","sub":"%s","subupd":"%s","landirect":"%s","tunon":"%s","fbon":"%s","landon":"%s","dnson":"%s","adon":"%s","cfgnote":"%s","subnote":"%s","subproto":"%s"}\n' \
    "$RUN" "$j_core" "$j_boot" "$j_coreupd" "$j_cfgmode" "$MIXED" "$API" "$TUN" "$j_tunstate" "$j_fallback" "$j_dns" "$j_adblock" "$SUB" "$j_subupd" "$j_landirect" "$TUNON" "$FBON" "$LANDON" "$DNSON" "$ADON" "$j_cfgnote" "$j_subnote" "$j_subproto"
  exit 0
fi

# --- 下载当前生效配置 / 导入的原文件 -----------------------------------------
DL=""
for pair in "${QP[@]}"; do
  case "$pair" in dl=*) DL="${pair#dl=}" ;; *) : ;; esac
done
if [ -n "$DL" ]; then
  f=""; nm=""
  case "$DL" in
    config) f="$STATE_DIR/config.yaml"; nm="config.yaml" ;;
    custom) f="$STATE_DIR/custom.yaml"; nm="custom.yaml" ;;
    slot*)
      DLN="${DL#slot}"
      case "$DLN" in
        ''|*[!0-9]*|0) : ;;
        *) f="$STATE_DIR/subs/$DLN.yaml"; nm="slot-$DLN.yaml" ;;
      esac ;;
    *) : ;;
  esac
  if [ -n "$f" ] && [ -r "$f" ]; then
    printf 'Content-Type: text/yaml; charset=utf-8\r\nCache-Control: no-store\r\nContent-Disposition: attachment; filename="%s"\r\n\r\n' "$nm"
    cat "$f"
    exit 0
  fi
  printf 'Content-Type: text/plain; charset=utf-8\r\n\r\n该文件尚不存在: %s\r\n' "${nm:-$DL}"
  exit 0
fi

# --- 写操作目录可写性 ---------------------------------------------------------
ACT_OK=0
if mkdir -p "$ADIR/q" 2>/dev/null && [ -w "$ADIR/q" ]; then ACT_OK=1; fi

# --- POST: 校验后只写请求文件 -------------------------------------------------
# GET 回来的提示语：POST 后用数字码跳回来，Location 头保持纯 ASCII
msg_text() {
  case "$1" in
    1) echo "已提交，稍后刷新查看结果" ;;
    2) echo "参数不合法，已拒绝" ;;
    3) echo "请求已过期，请刷新页面后重试" ;;
    4) echo "动作队列不可写（/var/lib/fnclash/action/q），请检查目录权限" ;;
    5) echo "提交失败" ;;
    6) echo "配置太大（超过 512 KB），请精简后再导入" ;;
    *) echo "$1" ;;
  esac
}
MSG=""
for pair in "${QP[@]}"; do
  case "$pair" in
    m=*) MSG=$(msg_text "$(udec "${pair#m=}")") ;;
    *) : ;;
  esac
done
MSGCODE=""
if [ "${REQUEST_METHOD:-GET}" = "POST" ]; then
  len="${CONTENT_LENGTH:-0}"
  case "$len" in ''|*[!0-9]*) len=0 ;; esac
  if [ "$len" -gt 524288 ]; then
    printf 'Status: 303 See Other\r\nLocation: ./?m=6\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\n\r\n'
    exit 0
  fi
  body=""
  [ "$len" -gt 0 ] && body=$(head -c "$len")
  r_verb=""; r_a1=""; r_a2=""; r_a3=""; r_tok=""; r_cfg=""
  IFS='&' read -ra BP <<< "$body"
  for pair in "${BP[@]}"; do
    k=${pair%%=*}; v=${pair#*=}; v=$(udec "$v")
    case "$k" in
      verb) r_verb="$v" ;;
      a1)   r_a1="$v" ;;
      a2)   r_a2="$v" ;;
      a3)   r_a3="$v" ;;
      tok)  r_tok="$v" ;;
      cfg)  r_cfg="${v%$'\n'}"; r_cfg="${r_cfg%$'\r'}" ;;
    esac
  done

  if [ "$r_tok" != "$TOKEN" ]; then
    MSGCODE=3
  elif [ "$ACT_OK" != "1" ]; then
    MSGCODE=4
  else
    case "$r_verb" in
      start|stop|restart|subupdate|cfggen) okverb=1 ;;
      sub)      case "$r_a1" in http://*|https://*) okverb=1 ;; *) okverb=0 ;; esac ;;
      # 订阅源槽：保存（槽号 + 别名 + 地址）/ 更新 / 设为当前 / 清空
      subsave)  case "$r_a1" in
                  ''|*[!0-9]*) okverb=0 ;;
                  *) case "$r_a3" in ''|http://*|https://*|file://*|/*) okverb=1 ;; *) okverb=0 ;; esac ;;
                esac ;;
      subact|subupd|subclear)
                case "$r_a1" in ''|*[!0-9]*) okverb=0 ;; *) okverb=1 ;; esac ;;
      port|apiport) case "$r_a1" in ''|*[!0-9]*) okverb=0 ;; *) [ "$r_a1" -ge 1 ] && [ "$r_a1" -le 65535 ] && okverb=1 || okverb=0 ;; esac ;;
      tun|lan|landirect|fallback|dns|adblock) case "$r_a1" in on|off) okverb=1 ;; *) okverb=0 ;; esac ;;
      coreupdate) okverb=1 ;;
      subyaml)  case "$r_a1" in ''|*[!0-9]*) okverb=0 ;;
                  *) case "$r_cfg" in ''|$'\n'*|$'\r'*) okverb=0 ;; *) okverb=1 ;; esac ;;
                esac ;;
      *) okverb=0 ;;
    esac
    if [ "$okverb" = "1" ]; then
      if [ "$r_verb" = "subyaml" ]; then
        # yaml 正文不由参数行承载：先落成队列目录里的 .yaml，再把文件名交给 root 侧
        ybase="$(date +%s)-$$-${RANDOM}.yaml"
        if printf '%s\n' "$r_cfg" > "$ADIR/q/$ybase" 2>/dev/null; then
          f="$ADIR/q/$(date +%s)-$$-${RANDOM}.req"
          if { printf '%s\n%s\n%s\n%s\n' "subyaml" "$r_a1" "$r_a2" "$ybase"; } > "$f" 2>/dev/null; then
            MSGCODE=1
          else
            rm -f "$ADIR/q/$ybase"
            MSGCODE=5
          fi
        else
          MSGCODE=4
        fi
      else
        f="$ADIR/q/$(date +%s)-$$-${RANDOM}.req"
        if { printf '%s\n%s\n%s\n%s\n' "$r_verb" "$r_a1" "$r_a2" "$r_a3"; } > "$f" 2>/dev/null; then
          MSGCODE=1
        else
          MSGCODE=5
        fi
      fi
      # 队列文件已就绪但 path 单元可能没监听（首次安装），兜底异步触发一次
      [ -x "$BIN" ] && (systemctl start fnclash-action.service >/dev/null 2>&1 &)
      # 等这条请求被 root 侧消费掉再跳回（最多约 4 秒）：否则页面重载早于新快照，
      # 首屏画的就是上一版状态——开关已拨过去、说明还停在旧值，看着就是「反的」
      if [ "${MSGCODE:-0}" = "1" ] && [ -n "${f:-}" ]; then
        # 导入整份 yaml 要走内核 -t 校验（几百 KB 配置在 ARM 上要一两秒），给到 12 秒；
        # 其它动作都是改开关/切槽，4 秒足够
        k=0; lim=40
        [ "$r_verb" = "subyaml" ] && lim=120
        while [ -f "$f" ] && [ "$k" -lt "$lim" ]; do sleep 0.1 2>/dev/null || sleep 1; k=$((k + 1)); done
      fi
    else
      MSGCODE=2
    fi
  fi
  printf 'Status: 303 See Other\r\nLocation: ./?m=%s\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\n\r\n' \
    "${MSGCODE:-2}"
  exit 0
fi

# --- GET: 渲染页面 ------------------------------------------------------------
render() {
  local line runword msg msgblock
  local v_runc="" v_core v_mixed v_api v_secret v_dns v_ad v_lan v_cfgmode v_fb v_tun
  local v_tunsw v_fbsw v_landsw v_dnssw v_adsw v_subst v_subrows v_suburl
  local v_corenote v_coreupd v_cfgnote v_subupd v_subnote v_subproto v_subnotestyle
  local v_lanip v_bypass v_v6addr
  # 取值一律「写进变量」，不再 $(h ...) / $(sw_html ...)：ARM 上每次 fork 都是毫秒级，
  # 页面里几十个字段加起来就是好几秒白屏。
  if [ "$RUN" = "1" ]; then runword="运行中"; v_runc=ok; else runword="未运行"; fi
  esc msg "$MSG"
  if [ -n "$MSG" ]; then msgblock="<div class=\"msg\">$msg</div>"; else msgblock=""; fi
  esc v_core "$CORE"
  esc v_mixed "$MIXED"
  esc v_api "$API"
  esc v_secret "$SECRET"
  esc v_dns "$DNSLAN"
  esc v_ad "$ADBLOCK"
  esc v_lan "$LANDIRECT"
  case "$CFGMODE" in
    full) esc v_cfgmode "完整配置（当前源整份生效）" ;;
    sub)  esc v_cfgmode "按订阅生成" ;;
    yaml) esc v_cfgmode "自定义 yaml（旧模式）" ;;
    *)    esc v_cfgmode "未设置源" ;;
  esac
  esc v_fb "$FALLBACK"
  if [ -n "${TUNSTATE:-}" ]; then
    esc v_tun "$TUNSTATE"
  elif [ "$TUN" = "on" ]; then
    esc v_tun "开启（接管 NAS 本机流量）"
  else
    esc v_tun "关闭（只给局域网其它设备用代理端口）"
  fi
  sw_set v_tunsw  tun      "$TUNON"
  sw_set v_fbsw   fallback "$FBON"
  sw_set v_landsw landirect "$LANDON"
  sw_set v_dnssw  dns      "$DNSON"
  sw_set v_adsw   adblock  "$ADON"
  if [ -n "${SUB:-}" ]; then esc v_subst "$SUB"; else v_subst="未设置"; fi
  v_subrows=$(sub_rows)
  esc v_suburl "$SUB"
  esc v_corenote "${BOOT:-首装自检进行中…}"
  esc v_coreupd "$COREUPD"
  esc v_cfgnote "${CFGNOTE:-尚未导入}"
  esc v_subupd "$SUBUPD"
  esc v_subnote "${SUBNOTE:-}"
  esc v_subproto "$SUBPROTO"
  if [ -n "${SUBNOTE:-}" ]; then v_subnotestyle=""; else v_subnotestyle="display:none"; fi
  esc v_lanip "${LANIP:-}"
  esc v_bypass "${BYPASS:-}"
  esc v_v6addr "${IPV6:-}"
  while IFS= read -r line || [ -n "$line" ]; do
    # 模板里绝大多数行（CSS/JS/静态结构）一个占位符都没有：
    # 直接原样输出，跳过下面三十多次 setp 的模式匹配
    case "$line" in
      *'{{'*) ;;
      *) printf '%s\n' "$line"; continue ;;
    esac
    setp "$line" "{{RUN}}" "$runword"; line=$sp
    setp "$line" "{{RUN_CLASS}}" "$v_runc"; line=$sp
    setp "$line" "{{CORE}}" "$v_core"; line=$sp
    setp "$line" "{{MIXED}}" "$v_mixed"; line=$sp
    setp "$line" "{{API}}" "$v_api"; line=$sp
    setp "$line" "{{SECRET}}" "$v_secret"; line=$sp
    setp "$line" "{{DNSLAN}}" "$v_dns"; line=$sp
    setp "$line" "{{ADBLOCK}}" "$v_ad"; line=$sp
    setp "$line" "{{LANDIRECT}}" "$v_lan"; line=$sp
    setp "$line" "{{CFGMODE}}" "$v_cfgmode"; line=$sp
    setp "$line" "{{FALLBACK}}" "$v_fb"; line=$sp
    setp "$line" "{{TUN}}" "$v_tun"; line=$sp
    setp "$line" "{{TUN_SW}}" "$v_tunsw"; line=$sp
    setp "$line" "{{FB_SW}}" "$v_fbsw"; line=$sp
    setp "$line" "{{LAND_SW}}" "$v_landsw"; line=$sp
    setp "$line" "{{DNS_SW}}" "$v_dnssw"; line=$sp
    setp "$line" "{{AD_SW}}" "$v_adsw"; line=$sp
    setp "$line" "{{SUBSTATE}}" "$v_subst"; line=$sp
    setp "$line" "{{SUBURL}}" "$v_suburl"; line=$sp
    setp "$line" "{{CORE_NOTE}}" "$v_corenote"; line=$sp
    setp "$line" "{{COREUPD}}" "$v_coreupd"; line=$sp
    setp "$line" "{{CFGNOTE}}" "$v_cfgnote"; line=$sp
    setp "$line" "{{SUBUPD}}" "$v_subupd"; line=$sp
    setp "$line" "{{SUBNOTE}}" "$v_subnote"; line=$sp
    setp "$line" "{{SUBPROTO}}" "$v_subproto"; line=$sp
    setp "$line" "{{SUBS_ROWS}}" "$v_subrows"; line=$sp
    setp "$line" "{{LANIP}}" "$v_lanip"; line=$sp
    setp "$line" "{{BYPASS}}" "$v_bypass"; line=$sp
    setp "$line" "{{IPV6}}" "$v_v6addr"; line=$sp
    setp "$line" "{{SUBNOTE_STYLE}}" "$v_subnotestyle"; line=$sp
    setp "$line" "{{TOKEN}}" "$TOKEN"; line=$sp
    setp "$line" "{{MSG_BLOCK}}" "$msgblock"; line=$sp
    setp "$line" "{{MSG}}" "$msg"; line=$sp
    printf '%s\n' "$line"
  done < "$TPL"
}

printf 'Content-Type: text/html; charset=utf-8\r\nCache-Control: no-store, no-cache\r\nX-Content-Type-Options: nosniff\r\n\r\n'
if [ -r "$TPL" ]; then
  render
else
  esc _miss "$TPL"
  printf '<html><body>页面模板缺失: %s</body></html>' "$_miss"
fi
