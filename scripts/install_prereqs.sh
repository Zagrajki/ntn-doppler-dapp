#!/bin/bash
# One-time system setup on Ubuntu 22.04 (x86_64), before scripts/setup_env.sh:
#   1. system packages: compiler, CMake, Ninja, json-c (E3 agent), nlohmann-json (libe3), curl
#   2. Python 3.12 from the deadsnakes PPA (Ubuntu 22.04 ships 3.10, too old for dApp-library)
#   3. Docker Engine with the Compose plugin >= 2.36 from Docker's apt repository, user in group docker
#   4. libe3 0.7.0 (ASN.1 and JSON encodings, zmq and POSIX links), built from source into /usr/local (OAI is compiled against it)
#   5. OAI build dependencies: build_oai -I of OAI 14270b9e64 (apt packages, asn1c in /opt/asn1c, SIMDE)
# A step whose result is already present is skipped, so the script can be run again.
# Run it as your normal user, not with sudo: it asks for the sudo password itself.
#
# Usage: scripts/install_prereqs.sh           install what is missing, then print the check
#        scripts/install_prereqs.sh --check   only print the check, change nothing (exit 1 if anything is missing)
set -e
. "$(dirname "$0")/env.sh"

COMPOSE_MIN=2.36
SYS_PKGS=(git build-essential cmake ninja-build pkg-config software-properties-common
          ca-certificates curl libjson-c-dev nlohmann-json3-dev)
# What build_oai -I installs on Ubuntu (cmake_targets/tools/build_helper, check_install_oai_software)
OAI_PKGS=(automake libreadline-dev libconfig-dev libsctp-dev libssl-dev libtool zlib1g-dev xxd
          libyaml-cpp-dev bison flex)

ok()   { printf '  \e[32mok\e[0m       %s\n' "$*"; }
miss() { printf '  \e[31mmissing\e[0m  %s\n' "$*"; }
info() { printf '\n\e[1m== %s\e[0m\n' "$*"; }
ver_ge() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" = "$2" ]; }   # ver_ge A B: A >= B
pkgs_missing() { local p; for p in "$@"; do
  dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'install ok installed' || echo "$p"; done; }

# --- checks: each prints one line and returns 0 when the item is in place --------------------------
has_sys_pkgs() { local m; m=$(pkgs_missing "${SYS_PKGS[@]}")
  [ -z "$m" ] && ok "system packages" || { miss "system packages:" $m; return 1; }; }
has_python() {
  if command -v python3.12 >/dev/null && python3.12 -c 'import ensurepip, venv' 2>/dev/null; then
    ok "Python $(python3.12 -c 'import platform; print(platform.python_version())') with venv"
  else miss "Python 3.12 with venv (python3.12, python3.12-venv)"; return 1; fi; }
has_compose() { local v
  v=$(docker compose version --short 2>/dev/null | sed 's/^v//') || v=""
  if [ -n "$v" ] && ver_ge "$v" "$COMPOSE_MIN"; then ok "Docker Compose $v"
  else miss "Docker with Compose >= $COMPOSE_MIN${v:+ (found $v)}"; return 1; fi; }
has_docker_access() {
  if docker info >/dev/null 2>&1; then ok "Docker daemon reachable without sudo"
  else miss "Docker daemon reachable without sudo (daemon running? user in group docker? log in again)"; return 1; fi; }
has_libe3() { local v; v=$(pkg-config --modversion libe3 2>/dev/null) || v=""
  if [ "$v" = "$LIBE3_VERSION" ]; then ok "libe3 $v"
  else miss "libe3 $LIBE3_VERSION${v:+ (found $v)}"; return 1; fi; }
has_oai_deps() { local m; m=$(pkgs_missing "${OAI_PKGS[@]}")
  [ -x /opt/asn1c/bin/asn1c ] || m="$m /opt/asn1c"
  [ -d /usr/include/simde ] || m="$m /usr/include/simde"
  [ -z "$m" ] && ok "OAI build dependencies" || { miss "OAI build dependencies:" $m; return 1; }; }

check_all() { local bad=0
  info "Prerequisites"
  if [ "$(. /etc/os-release; echo "$ID $VERSION_ID")" = "ubuntu 22.04" ]; then ok "Ubuntu 22.04"
  else printf '  \e[33mwarning\e[0m  %s\n' "tested on Ubuntu 22.04 only, this is $(. /etc/os-release; echo "$PRETTY_NAME")"; fi
  has_sys_pkgs || bad=1; has_python || bad=1; has_compose || bad=1; has_docker_access || bad=1
  has_libe3 || bad=1; has_oai_deps || bad=1
  return $bad; }

if [ "$1" = "--check" ]; then check_all; exit $?; fi
[ -n "$1" ] && { echo "usage: $0 [--check]"; exit 1; }
[ "$EUID" -eq 0 ] && { echo "run this as your normal user, not with sudo: it asks for sudo itself"; exit 1; }
sudo -v   # ask for the password once, at the start

# --- 1. system packages ---------------------------------------------------------------------------
if ! has_sys_pkgs >/dev/null; then
  info "1/5 system packages"
  sudo apt-get update
  sudo apt-get install -y "${SYS_PKGS[@]}"
fi

# --- 2. Python 3.12 -------------------------------------------------------------------------------
if ! has_python >/dev/null; then
  info "2/5 Python 3.12 (deadsnakes PPA)"
  sudo add-apt-repository -y ppa:deadsnakes/ppa
  sudo apt-get update
  sudo apt-get install -y python3.12 python3.12-venv python3.12-dev
fi

# --- 3. Docker Engine + Compose plugin ------------------------------------------------------------
if ! has_compose >/dev/null; then
  info "3/5 Docker Engine and Compose plugin (download.docker.com)"
  conflicts=$(for p in docker.io docker-compose docker-compose-v2 podman-docker; do
                dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'install ok installed' && echo "$p"; done || true)
  if [ -n "$conflicts" ]; then
    echo "Ubuntu's own Docker packages are installed and conflict with Docker's ones:" $conflicts
    echo "remove them (containers and images in /var/lib/docker stay), then run this script again:"
    echo "  sudo apt-get remove" $conflicts
    exit 1
  fi
  sudo install -m 0755 -d /etc/apt/keyrings
  sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  sudo chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc]" \
       "https://download.docker.com/linux/ubuntu $(. /etc/os-release; echo "$VERSION_CODENAME") stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
if ! id -nG "$(id -un)" | tr ' ' '\n' | grep -qx docker; then
  # The scripts call docker without sudo (core network, UE container).
  sudo usermod -aG docker "$(id -un)"
  DOCKER_RELOGIN=1
fi

# --- 4. libe3 -------------------------------------------------------------------------------------
if ! has_libe3 >/dev/null; then
  info "4/5 libe3 $LIBE3_VERSION -> /usr/local"
  mkdir -p "$WORK"
  [ -d "$WORK/libe3" ] || git clone --branch "$LIBE3_VERSION" "$LIBE3_REPO" "$WORK/libe3"
  git -C "$WORK/libe3" checkout -q "$LIBE3_VERSION"
  cd "$WORK/libe3"
  ./build_libe3 -I                          # its build dependencies, asn1c in /opt/libe3/asn1c
  # Default encodings: ASN.1 (used here) and JSON. Not --all-encodings: protobuf needs a protoc newer than
  # Ubuntu 22.04's 3.12 ("proto3 optional fields ... --experimental_allow_proto3_optional was not set").
  # --disable-uring: the io_uring link needs a newer liburing than Ubuntu 22.04's 2.1; E3 runs over zmq here.
  ./build_libe3 --disable-uring --install   # asks for sudo, refreshes the linker cache
  sudo ldconfig
  cd "$NTNFO"
fi

# --- 5. OAI build dependencies --------------------------------------------------------------------
if ! has_oai_deps >/dev/null; then
  info "5/5 OAI build dependencies (build_oai -I)"
  mkdir -p "$WORK"
  [ -d "$WORK/oai" ] || git clone "$OAI_REPO" "$WORK/oai"
  git -C "$WORK/oai" checkout -q "$OAI_COMMIT"
  (cd "$WORK/oai/cmake_targets" && ./build_oai -I)
fi

if check_all; then
  echo; echo "All prerequisites are in place. Next: scripts/setup_env.sh"
elif [ -n "$DOCKER_RELOGIN" ]; then
  echo; echo "You were added to the group docker: log out and in again (or run 'newgrp docker'),"
  echo "then check with: scripts/install_prereqs.sh --check"
  exit 1
else
  exit 1
fi
