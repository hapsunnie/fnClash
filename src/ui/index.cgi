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

SELF_DIR=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
TPL="$SELF_DIR/index.html"
STATE_DIR="${FC_STATE_DIR:-/var/lib/fnclash}"
TSV="$STATE_DIR/ui.tsv"
ADIR="$STATE_DIR/action"
BIN=/usr/local/fnclash/bin/fnclash
# 查询串只拆一次：避免各处 ${QS//&/ } 之后让 shell 再做通配展开
IFS='&' read -ra QP <<< "${QUERY_STRING:-}"

h() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/"/\&quot;/g'; }

udec() { local s="$1"; s=${s//+/ }; printf '%b' "${s//%/\\x}"; }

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
SUB=$(val SUB); [ -n "${SUB:-}" ] || SUB=""
SUBUPD=$(val SUBUPD)
BOOT=$(val BOOT)
COREUPD=$(val COREUPD); [ -n "${COREUPD:-}" ] || COREUPD="尚未手动更新"
FALLBACK=$(val FALLBACK); [ -n "${FALLBACK:-}" ] || FALLBACK="待命"
DNSLAN=$(val DNSLAN); [ -n "${DNSLAN:-}" ] || DNSLAN="读取中…（正在刷新状态）"
ADBLOCK=$(val ADBLOCK); [ -n "${ADBLOCK:-}" ] || ADBLOCK="读取中…（正在刷新状态）"
LANDIRECT=$(val LANDIRECT); [ -n "${LANDIRECT:-}" ] || LANDIRECT="读取中…（正在刷新状态）"
CFGMODE=$(val CFGMODE); [ -n "${CFGMODE:-}" ] || CFGMODE=auto
CFGNOTE=$(val CFGNOTE)
SUBNOTE=$(val SUBNOTE)
SUBPROTO=$(val SUBPROTO); [ -n "${SUBPROTO:-}" ] || SUBPROTO="读取中…（正在刷新状态）"
LANIP=$(val LANIP)
IPV6=$(val IPV6)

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
  now=$(date +%s 2>/dev/null); case "$now" in ''|*[!0-9]*) return 0 ;; esac
  mt=$(mtime_of "$TSV"); last=$(mtime_of "$ADIR/.ui.refresh")
  # 只在快照「缺键」或「两分钟没更新」时补刷一次：页面每 4 秒轮询一次，
  # 若按秒级阈值判过期，就会每两轮触发一次 root 动作，纯属空转（实测每 8 秒一次）
  miss=$(awk -F'\t' '{seen[$1]=1}
        END{split("RUN MIXED TUN FALLBACK DNSLAN ADBLOCK LANDIRECT LANIP IPV6",k," ")
            for(i in k) if(!(k[i] in seen)) {print 1; exit}}' "$TSV" 2>/dev/null)
  if [ "${miss:-0}" != "1" ] && [ $((now - mt)) -lt 120 ]; then return 0; fi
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
  jesc() { # 纯 bash 转义：原来每个字段 fork 一个 sed，JSON 有 17 个字段＝17 个进程
    local s="${1:-}"
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//$'\t'/ }
    printf '%s' "$s"
  }
  printf 'Content-Type: application/json; charset=utf-8\r\nCache-Control: no-store\r\n\r\n'
  printf '{"run":%s,"core":"%s","boot":"%s","coreupd":"%s","cfgmode":"%s","mixed":"%s","api":"%s","tun":"%s","fallback":"%s","dns":"%s","adblock":"%s","sub":"%s","subupd":"%s","landirect":"%s","cfgnote":"%s","subnote":"%s","subproto":"%s"}\n' \
    "$RUN" "$(jesc "$CORE")" "$(jesc "${BOOT:-}")" "$(jesc "$COREUPD")" "$(jesc "$CFGMODE")" "$MIXED" "$API" "$TUN" "$(jesc "$FALLBACK")" "$(jesc "$DNSLAN")" "$(jesc "$ADBLOCK")" "$SUB" "$(jesc "$SUBUPD")" "$(jesc "$LANDIRECT")" "$(jesc "${CFGNOTE:-}")" "$(jesc "${SUBNOTE:-}")" "$(jesc "$SUBPROTO")"
  exit 0
fi

# --- 下载当前生效配置 / 导入的原文件 -----------------------------------------
for pair in "${QP[@]}"; do
  case "$pair" in
    dl=config|dl=custom)
      which="${pair#dl=}"
      if [ "$which" = "custom" ]; then f="$STATE_DIR/custom.yaml"; nm="custom.yaml"; else f="$STATE_DIR/config.yaml"; nm="config.yaml"; fi
      if [ -r "$f" ]; then
        printf 'Content-Type: text/yaml; charset=utf-8\r\nCache-Control: no-store\r\nContent-Disposition: attachment; filename="%s"\r\n\r\n' "$nm"
        cat "$f"
        exit 0
      fi
      printf 'Content-Type: text/plain; charset=utf-8\r\n\r\n该文件尚不存在: %s\r\n' "$nm"
      exit 0 ;;
  esac
done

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
  r_verb=""; r_a1=""; r_a2=""; r_tok=""; r_cfg=""
  IFS='&' read -ra BP <<< "$body"
  for pair in "${BP[@]}"; do
    k=${pair%%=*}; v=${pair#*=}; v=$(udec "$v")
    case "$k" in
      verb) r_verb="$v" ;;
      a1)   r_a1="$v" ;;
      a2)   r_a2="$v" ;;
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
      port|apiport) case "$r_a1" in ''|*[!0-9]*) okverb=0 ;; *) [ "$r_a1" -ge 1 ] && [ "$r_a1" -le 65535 ] && okverb=1 || okverb=0 ;; esac ;;
      tun|lan|landirect|fallback|dns|adblock) case "$r_a1" in on|off) okverb=1 ;; *) okverb=0 ;; esac ;;
      coreupdate) okverb=1 ;;
      cfgyaml)  case "$r_cfg" in ''|$'\n'*|$'\r'*) okverb=0 ;; *) okverb=1 ;; esac ;;
      *) okverb=0 ;;
    esac
    if [ "$okverb" = "1" ]; then
      if [ "$r_verb" = "cfgyaml" ]; then
        # yaml 正文不由参数行承载：先落成队列目录里的 .yaml，再把文件名交给 root 侧
        ybase="$(date +%s)-$$-${RANDOM}.yaml"
        if printf '%s\n' "$r_cfg" > "$ADIR/q/$ybase" 2>/dev/null; then
          f="$ADIR/q/$(date +%s)-$$-${RANDOM}.req"
          if { printf '%s\n%s\n%s\n' "cfgyaml" "$ybase" ""; } > "$f" 2>/dev/null; then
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
        if { printf '%s\n%s\n%s\n' "$r_verb" "$r_a1" "$r_a2"; } > "$f" 2>/dev/null; then
          MSGCODE=1
        else
          MSGCODE=5
        fi
      fi
      # 队列文件已就绪但 path 单元可能没监听（首次安装），兜底异步触发一次
      [ -x "$BIN" ] && (systemctl start fnclash-action.service >/dev/null 2>&1 &)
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
  local line runword msgblock msg
  runword=$([ "$RUN" = "1" ] && echo "运行中" || echo "未运行")
  msg=$(h "$MSG")
  if [ -n "$MSG" ]; then
    msgblock="<div class=\"msg\">$msg</div>"
  else
    msgblock=""
  fi
  # 替换值先算好：每行每字段各开一个子 shell 在 ARM 上要几十秒，页面就是这段时间的白屏
  local v_runc v_core v_mixed v_api v_secret v_dns v_ad v_lan v_cfgmode v_fb v_tun v_subst v_suburl
  local v_corenote v_coreupd v_cfgnote v_subupd v_subnote v_subproto v_subnotestyle v_lanip v_v6addr
  v_runc=$([ "$RUN" = "1" ] && echo ok || echo "")
  v_core=$(h "$CORE")
  v_mixed=$(h "$MIXED")
  v_api=$(h "$API")
  v_secret=$(h "$SECRET")
  v_dns=$(h "$DNSLAN")
  v_ad=$(h "$ADBLOCK")
  v_lan=$(h "$LANDIRECT")
  v_cfgmode=$(h "$([ "$CFGMODE" = "yaml" ] && echo "自定义 yaml（导入即生效）" || echo "按订阅生成")")
  v_fb=$(h "$FALLBACK")
  v_tun=$(h "$([ "$TUN" = "on" ] && echo "开启（接管 NAS 本机流量）" || echo "关闭（只给局域网其它设备用代理端口）")")
  v_subst=$([ -n "$SUB" ] && echo "已设置" || echo "未设置")
  v_suburl=$(h "$SUB")
  v_corenote=$(h "${BOOT:-首装自检进行中…}")
  v_coreupd=$(h "$COREUPD")
  v_cfgnote=$(h "${CFGNOTE:-尚未导入}")
  v_subupd=$(h "$SUBUPD")
  v_subnote=$(h "${SUBNOTE:-}")
  v_subproto=$(h "$SUBPROTO")
  v_subnotestyle=$([ -n "${SUBNOTE:-}" ] && echo "" || echo "display:none")
  v_lanip=$(h "${LANIP:-}")
  v_v6addr=$(h "${IPV6:-}")
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line//"{{RUN}}"/$runword}
    line=${line//"{{RUN_CLASS}}"/$v_runc}
    line=${line//"{{CORE}}"/$v_core}
    line=${line//"{{MIXED}}"/$v_mixed}
    line=${line//"{{API}}"/$v_api}
    line=${line//"{{SECRET}}"/$v_secret}
    line=${line//"{{DNSLAN}}"/$v_dns}
    line=${line//"{{ADBLOCK}}"/$v_ad}
    line=${line//"{{LANDIRECT}}"/$v_lan}
    line=${line//"{{CFGMODE}}"/$v_cfgmode}
    line=${line//"{{FALLBACK}}"/$v_fb}
    line=${line//"{{TUN}}"/$v_tun}
    line=${line//"{{SUBSTATE}}"/$v_subst}
    line=${line//"{{SUBURL}}"/$v_suburl}
    line=${line//"{{CORE_NOTE}}"/$v_corenote}
    line=${line//"{{COREUPD}}"/$v_coreupd}
    line=${line//"{{CFGNOTE}}"/$v_cfgnote}
    line=${line//"{{SUBUPD}}"/$v_subupd}
    line=${line//"{{SUBNOTE}}"/$v_subnote}
    line=${line//"{{SUBPROTO}}"/$v_subproto}
    line=${line//"{{LANIP}}"/$v_lanip}
    line=${line//"{{IPV6}}"/$v_v6addr}
    line=${line//"{{SUBNOTE_STYLE}}"/$v_subnotestyle}
    line=${line//"{{TOKEN}}"/$TOKEN}
    line=${line//"{{MSG_BLOCK}}"/$msgblock}
    line=${line//"{{MSG}}"/$msg}
    printf '%s\n' "$line"
  done < "$TPL"
}

printf 'Content-Type: text/html; charset=utf-8\r\nCache-Control: no-store, no-cache\r\nX-Content-Type-Options: nosniff\r\n\r\n'
if [ -r "$TPL" ]; then
  render
else
  printf '<html><body>页面模板缺失: %s</body></html>' "$(h "$TPL")"
fi
