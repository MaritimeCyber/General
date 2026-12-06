#!/bin/bash
# =============================================================================
#  ShipPaulJobs Asset Inventory  (macOS / Linux)            version 1.0
#  https://www.shippauljobs.com/p/visitor-intel.html
#
#  Builds a local asset list of THIS computer and the devices it already
#  knows on the same network. Read-only: it changes nothing, installs nothing
#  and sends nothing anywhere. The report stays on your computer.
#
#  Usage:   bash spj-inventory.sh            # this computer + known neighbours
#           bash spj-inventory.sh --sweep    # also ping the local /24 first
#                                            # (only on networks you manage)
#           bash spj-inventory.sh --out DIR  # where to write the report
#           bash spj-inventory.sh --no-open  # do not open the report afterwards
#  Output:  spj-inventory-<host>-<date>.html  and  .csv  (Desktop if present)
# =============================================================================
set -u
VERSION="1.0"
SWEEP=0
OPEN=1
OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --sweep) SWEEP=1 ;;
    --no-open) OPEN=0 ;;
    --out) shift; OUT="${1:-}" ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
  shift
done

OS="$(uname -s)"
case "$OS" in Darwin) PLAT=mac ;; Linux) PLAT=linux ;; *) echo "Unsupported OS: $OS (use spj-inventory.ps1 on Windows)"; exit 1 ;; esac
HOST="$(hostname 2>/dev/null | cut -d. -f1)"
STAMP="$(date +%Y%m%d-%H%M)"
if [ -z "$OUT" ]; then if [ -d "$HOME/Desktop" ]; then OUT="$HOME/Desktop"; else OUT="$(pwd)"; fi; fi
mkdir -p "$OUT" || exit 1
BASE="$OUT/spj-inventory-${HOST:-host}-$STAMP"
TMP="$(mktemp -d 2>/dev/null || mktemp -d -t spjinv)"
trap 'rm -rf "$TMP"' EXIT

say(){ printf '  %s\n' "$*"; }
have(){ command -v "$1" >/dev/null 2>&1; }
# section files: one "key<TAB>value" per line
kv(){ printf '%s\t%s\n' "$2" "$3" >> "$TMP/$1"; }
first(){ "$@" 2>/dev/null | head -n 1; }

echo "ShipPaulJobs Asset Inventory $VERSION ($PLAT)"
say "Read-only. Nothing is sent anywhere."

# ---------------------------------------------------------------- system ----
say "Reading this computer..."
kv system "Host name" "$HOST"
if [ $PLAT = mac ]; then
  kv system "Operating system" "$(sw_vers -productName 2>/dev/null) $(sw_vers -productVersion 2>/dev/null) (build $(sw_vers -buildVersion 2>/dev/null))"
  kv system "Model" "$(first sysctl -n hw.model)"
  kv system "Processor" "$(first sysctl -n machdep.cpu.brand_string) - $(first sysctl -n hw.ncpu) cores - $(uname -m)"
  MEM=$(sysctl -n hw.memsize 2>/dev/null || echo 0); kv system "Memory" "$((MEM/1073741824)) GB"
else
  . /etc/os-release 2>/dev/null; kv system "Operating system" "${PRETTY_NAME:-Linux}"
  kv system "Model" "$(cat /sys/devices/virtual/dmi/id/product_name 2>/dev/null || echo n/a)"
  kv system "Processor" "$(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | sed 's/^ *//') - $(nproc 2>/dev/null) cores - $(uname -m)"
  kv system "Memory" "$(awk '/MemTotal/{printf "%d GB", $2/1048576}' /proc/meminfo 2>/dev/null)"
fi
kv system "Kernel" "$(uname -sr)"
kv system "Disk (system volume)" "$(df -h / 2>/dev/null | awk 'NR==2{print $2" total, "$4" free ("$5" used)"}')"
kv system "Up since" "$(uptime 2>/dev/null | sed 's/.*up \([^,]*\),.*/\1/')"
kv system "Signed-in user" "$(id -un)"

# -------------------------------------------------------------- security ----
say "Reading security settings..."
if [ $PLAT = mac ]; then
  kv security "Disk encryption (FileVault)" "$(first fdesetup status)"
  FW=$(first /usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate); kv security "Firewall" "${FW:-n/a}"
  kv security "System Integrity Protection" "$(first csrutil status | sed 's/System Integrity Protection status: //')"
  kv security "Gatekeeper" "$(first spctl --status)"
  AU=$(defaults read /Library/Preferences/com.apple.SoftwareUpdate AutomaticallyInstallMacOSUpdates 2>/dev/null)
  kv security "Automatic macOS updates" "$( [ "$AU" = 1 ] && echo On || echo 'Off or not set')"
  kv security "Remote login (SSH)" "$( (systemsetup -getremotelogin 2>/dev/null || echo 'needs admin to read') | sed 's/Remote Login: //')"
else
  if have ufw; then kv security "Firewall (ufw)" "$(first ufw status 2>/dev/null || echo 'needs root to read')"; fi
  if have lsblk; then kv security "Encrypted volumes (LUKS)" "$(lsblk -o TYPE 2>/dev/null | grep -c crypt)"; fi
  kv security "SSH server" "$( (have systemctl && systemctl is-active ssh sshd 2>/dev/null | grep -q '^active') && echo Running || echo 'Not running')"
  if have apt; then kv security "Pending updates (apt)" "$(apt list --upgradable 2>/dev/null | grep -c upgradable)"; fi
fi

# --------------------------------------------------------------- network ----
say "Reading network adapters..."
printf 'Interface\tIP address\tMAC address\tStatus\n' > "$TMP/nics"
if [ $PLAT = mac ]; then
  for IF in $(ifconfig -l); do
    case "$IF" in lo*|gif*|stf*|anpi*|ap*|awdl*|llw*|bridge*|utun*) continue ;; esac
    INFO="$(ifconfig "$IF" 2>/dev/null)"
    IP=$(echo "$INFO" | awk '/inet /{print $2}' | head -n1)
    MAC=$(echo "$INFO" | awk '/ether /{print $2}' | head -n1)
    ST=$(echo "$INFO" | awk '/status:/{print $2}' | head -n1)
    [ -z "$IP$MAC" ] && continue
    printf '%s\t%s\t%s\t%s\n' "$IF" "${IP:--}" "${MAC:--}" "${ST:-n/a}" >> "$TMP/nics"
  done
  GW=$(route -n get default 2>/dev/null | awk '/gateway:/{print $2}')
  GWIF=$(route -n get default 2>/dev/null | awk '/interface:/{print $2}')
  DNS=$(scutil --dns 2>/dev/null | awk '/nameserver\[/{print $3}' | sort -u | tr '\n' ' ')
else
  for IF in $(ls /sys/class/net 2>/dev/null); do
    [ "$IF" = lo ] && continue
    IP=$(ip -4 -o addr show "$IF" 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1)
    MAC=$(cat /sys/class/net/$IF/address 2>/dev/null)
    ST=$(cat /sys/class/net/$IF/operstate 2>/dev/null)
    printf '%s\t%s\t%s\t%s\n' "$IF" "${IP:--}" "${MAC:--}" "${ST:-n/a}" >> "$TMP/nics"
  done
  GW=$(ip route 2>/dev/null | awk '/^default/{print $3; exit}')
  GWIF=$(ip route 2>/dev/null | awk '/^default/{print $5; exit}')
  DNS=$(awk '/^nameserver/{print $2}' /etc/resolv.conf 2>/dev/null | tr '\n' ' ')
fi
MYIP=""
if [ -n "${GWIF:-}" ]; then MYIP=$(awk -F'\t' -v i="$GWIF" '$1==i{print $2}' "$TMP/nics"); fi
kv netsum "Default gateway (router)" "${GW:-none}"
kv netsum "Active interface" "${GWIF:-none} ${MYIP:+($MYIP)}"
kv netsum "DNS servers" "${DNS:-n/a}"

# --------------------------------------------------------- neighbours ------
if [ $SWEEP = 1 ] && [ -n "$MYIP" ] && [ "$MYIP" != "-" ]; then
  NET=$(echo "$MYIP" | cut -d. -f1-3)
  say "Sweep: pinging $NET.1-254 once each (about 10 s)..."
  i=1
  while [ $i -le 254 ]; do
    if [ $PLAT = mac ]; then ping -c1 -W 500 -q "$NET.$i" >/dev/null 2>&1 & else ping -c1 -W1 -q "$NET.$i" >/dev/null 2>&1 & fi
    [ $((i % 64)) = 0 ] && wait
    i=$((i+1))
  done
  wait
fi
say "Reading devices this computer already knows on the network..."
printf 'IP address\tName\tMAC address\tInterface\tNote\n' > "$TMP/nbr"
if [ $PLAT = mac ]; then
  arp -a 2>/dev/null | awk '{n=$1; ip=$2; gsub(/[()]/,"",ip); mac=$4; ifc=$6; print ip"\t"n"\t"mac"\t"ifc}'
else
  if have ip; then ip neigh 2>/dev/null | awk '{mac="-"; for(i=1;i<=NF;i++) if($i=="lladdr") mac=$(i+1); print $1"\t?\t"mac"\t"$3}'
  else arp -a 2>/dev/null | awk '{n=$1; ip=$2; gsub(/[()]/,"",ip); print ip"\t"n"\t"$4"\t"$NF}'; fi
fi | while IFS="$(printf '\t')" read -r IP NAME MAC IFC; do
  case "$MAC" in ""|"(incomplete)"|incomplete|ff:ff:ff:ff:ff:ff|-) continue ;; esac
  case "$IP" in 224.*|239.*|255.*|*.255) continue ;; esac
  MAC=$(echo "$MAC" | awk -F: '{for(i=1;i<=NF;i++){if(length($i)==1)$i="0"$i}; OFS=":"; $1=$1; print tolower($0)}')
  NOTE=""
  [ "$IP" = "${GW:-x}" ] && NOTE="Router / gateway"
  SECOND=$(echo "$MAC" | cut -d: -f1 | sed 's/^.*\(.\)$/\1/' | tr 'a-f' 'A-F')
  case "$SECOND" in 2|6|A|E) NOTE="${NOTE:+$NOTE; }Private (randomised) MAC - phone or laptop privacy mode" ;; esac
  [ "$NAME" = "?" ] && NAME="-"
  printf '%s\t%s\t%s\t%s\t%s\n' "$IP" "$NAME" "$MAC" "$IFC" "${NOTE:--}"
done | sort -t. -k1,1n -k2,2n -k3,3n -k4,4n -u >> "$TMP/nbr"
NBR=$(($(wc -l < "$TMP/nbr")-1))

# -------------------------------------------------------------- software ----
say "Listing installed software..."
printf 'Name\tVersion\tSource\n' > "$TMP/sw"
if [ $PLAT = mac ]; then
  for APP in /Applications/*.app /Applications/*/*.app "$HOME/Applications"/*.app; do
    [ -d "$APP" ] || continue
    V=$(/usr/libexec/PlistBuddy -c "Print CFBundleShortVersionString" "$APP/Contents/Info.plist" 2>/dev/null | head -n1)
    printf '%s\t%s\t%s\n' "$(basename "$APP" .app)" "${V:--}" "App" >> "$TMP/sw"
  done
  if have brew; then brew list --versions 2>/dev/null | awk '{print $1"\t"$2"\tHomebrew"}' >> "$TMP/sw"; fi
elif have dpkg-query; then
  dpkg-query -W -f='${Package}\t${Version}\tdpkg\n' 2>/dev/null >> "$TMP/sw"
elif have rpm; then
  rpm -qa --qf '%{NAME}\t%{VERSION}-%{RELEASE}\trpm\n' 2>/dev/null >> "$TMP/sw"
fi
if have snap; then snap list 2>/dev/null | awk 'NR>1{print $1"\t"$2"\tsnap"}' >> "$TMP/sw"; fi
if have flatpak; then flatpak list --columns=application,version 2>/dev/null | awk -F'\t' '{print $1"\t"$2"\tflatpak"}' >> "$TMP/sw"; fi
SWN=$(($(wc -l < "$TMP/sw")-1))

# ----------------------------------------------------------------- report ---
say "Writing report..."
h(){ sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/"/\&quot;/g'; }
kvtable(){ [ -f "$TMP/$1" ] || return; echo '<table class="kv">'; h < "$TMP/$1" | awk -F'\t' '{print "<tr><th>"$1"</th><td>"$2"</td></tr>"}'; echo '</table>'; }
grid(){ echo '<table class="g">'; h < "$1" | awk -F'\t' 'NR==1{printf "<tr>"; for(i=1;i<=NF;i++) printf "<th>%s</th>",$i; print "</tr>"; next} {printf "<tr>"; for(i=1;i<=NF;i++) printf "<td>%s</td>",$i; print "</tr>"}'; echo '</table>'; }
{
cat <<HTML
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Asset inventory - $(echo "$HOST" | h)</title>
<style>
body{font:14px/1.55 -apple-system,'Segoe UI',Arial,sans-serif;color:#1f2d3d;background:#f4f7fb;margin:0;padding:24px}
.w{max-width:1000px;margin:auto}.hd{background:linear-gradient(135deg,#0a2342,#154f7a,#1a9e82);color:#fff;border-radius:14px;padding:22px 24px;margin-bottom:18px}
.hd h1{margin:0 0 6px;font-size:22px}.hd p{margin:0;color:#cfe3f1;font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:0 0 18px}
.c{background:#fff;border:1px solid #d8e4ef;border-radius:10px;padding:12px 14px}.c b{display:block;font-size:22px;color:#0a2342}.c span{font-size:12px;color:#5a7088}
section{background:#fff;border:1px solid #d8e4ef;border-radius:12px;padding:6px 18px 16px;margin-bottom:16px}
h2{font-size:16px;color:#0a2342;border-left:4px solid #1a9e82;padding-left:10px;margin:14px 0 10px}
table{border-collapse:collapse;width:100%;font-size:13px}.kv th{text-align:left;width:34%;color:#5a7088;font-weight:600;padding:6px 8px;vertical-align:top}.kv td{padding:6px 8px}
.kv tr,.g tr{border-top:1px solid #edf2f7}.g th{text-align:left;background:#eef4f9;color:#154f7a;padding:7px 8px;font-size:12px}.g td{padding:6px 8px;font-family:ui-monospace,Menlo,monospace;font-size:12px}
.note{font-size:12px;color:#5a7088}.ft{font-size:12px;color:#7a8ea3;text-align:center;margin-top:20px}
</style></head><body><div class="w">
<div class="hd"><h1>Asset inventory &middot; $(echo "$HOST" | h)</h1><p>Created $(date '+%Y-%m-%d %H:%M %Z') by ShipPaulJobs Asset Inventory $VERSION ($PLAT). Read-only scan; this file never left your computer.</p></div>
<div class="cards"><div class="c"><b>1</b><span>this computer</span></div><div class="c"><b>$NBR</b><span>other devices seen on the network</span></div><div class="c"><b>$SWN</b><span>software items installed</span></div><div class="c"><b>$(($(wc -l < "$TMP/nics")-1))</b><span>network adapters</span></div></div>
<section><h2>This computer</h2>$(kvtable system)</section>
<section><h2>Security settings</h2>$(kvtable security)<p class="note">Check these against your company or fleet policy. On ships, IACS UR E26 expects them to be documented for every computer-based system.</p></section>
<section><h2>Network</h2>$(kvtable netsum)<h2>Network adapters</h2>$(grid "$TMP/nics")</section>
<section><h2>Other devices on the same network ($NBR)</h2>$(grid "$TMP/nbr")<p class="note">From this computer's neighbour (ARP) table: devices it has talked to recently. $( [ $SWEEP = 1 ] && echo 'A ping sweep of the local /24 ran first.' || echo 'Run with --sweep on a network you manage to find quiet devices too.') Devices that never answer, or sit behind another router, do not appear.</p></section>
<section><h2>Installed software ($SWN)</h2>$(grid "$TMP/sw")</section>
<p class="ft">ShipPaulJobs &middot; shippauljobs.com/p/visitor-intel.html &middot; Keep this report private: it lists addresses and software that help an attacker plan.</p>
</div></body></html>
HTML
} > "$BASE.html"

{
  echo "section,field1,field2,field3,field4,field5"
  for S in system security netsum; do [ -f "$TMP/$S" ] && awk -F'\t' -v s="$S" '{gsub(/"/,"\"\""); print s",\""$1"\",\""$2"\""}' "$TMP/$S"; done
  awk -F'\t' 'NR>1{gsub(/"/,"\"\""); print "adapter,\""$1"\",\""$2"\",\""$3"\",\""$4"\""}' "$TMP/nics"
  awk -F'\t' 'NR>1{gsub(/"/,"\"\""); print "device,\""$1"\",\""$2"\",\""$3"\",\""$4"\",\""$5"\""}' "$TMP/nbr"
  awk -F'\t' 'NR>1{gsub(/"/,"\"\""); print "software,\""$1"\",\""$2"\",\""$3"\""}' "$TMP/sw"
} > "$BASE.csv"

echo
echo "Done: 1 computer, $NBR other devices, $SWN software items."
echo "Report: $BASE.html"
echo "CSV:    $BASE.csv"
if [ $OPEN = 0 ]; then :; elif [ $PLAT = mac ]; then open "$BASE.html" 2>/dev/null; elif have xdg-open; then xdg-open "$BASE.html" >/dev/null 2>&1 & fi
case "$0" in *.command) if [ -t 0 ]; then echo; echo "The report is open in your browser. You can close this window."; read -r -p "Press Return to close... " _; fi ;; esac
exit 0
