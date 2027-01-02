#!/usr/bin/env bash
# 发版时打 Intel 版的 macOS 安装包：取回 GitHub 的 Intel 机器上编好、没有正式签名的 Captae.app，在维护者的 Mac 上签名、公证、做成 dmg 和更新包。
# 证书和更新签名的私钥只在维护者的 Mac 上，GitHub 上没有（docs/DESIGN.md 第 12 节）。
#
#   1. 从 release-winlinux.yml 那次运行取 captae-macos-intel-unsigned
#   2. 和那次运行的日志对照：编的是标签那个提交（CAPTAE-COMMIT）、取到的是它编出来的那一份（CAPTAE-SHA256）
#   3. 交给 scripts/build-release.sh --prebuilt：签名、公证、dmg、更新包、检查
#
# 产物：target/release/bundle/dmg/Captae_<版本>_x64.dmg、target/release/bundle/updater/Captae_<版本>_x64.app.tar.gz（和 .sig）。
# dmg 要自己传到草稿 Release 上（和 Apple 芯片的那个一样），更新包由 scripts/release-sign-updates.sh 传。
#
# 用法：scripts/release-macos-intel.sh <标签，比如 v1.1.0> [--run <release-winlinux.yml 的运行编号>]
#   --run  用哪一次运行（不给就从最近几次成功的里面找编了这个标签的）
# 需要：gh（登录过）、build-release.sh 要的签名和公证那几样、Rosetta（Apple 芯片的 Mac 上：softwareupdate --install-rosetta）。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="${CAPTAE_REPO:-sol1560/Captae}"
usage="用法：release-macos-intel.sh <标签> [--run <编号>]"
TAG="${1:?$usage}"
shift
RUN=""
if [[ $# -gt 0 ]]; then
  [[ "$1" == "--run" && $# == 2 ]] || { echo "$usage" >&2; exit 2; }
  RUN="$2"
fi

VER="${TAG#v}"
CONF_VER="$(plutil -extract version raw -o - "$ROOT/apps/desktop/src-tauri/tauri.conf.json")"
if [[ "$VER" != "$CONF_VER" ]]; then
  echo "标签 $TAG 和 tauri.conf.json 的版本 $CONF_VER 对不上" >&2
  exit 1
fi
COMMIT="$(git -C "$ROOT" rev-parse "$TAG^{commit}")"
# 签名用的权限文件和 dmg 的版式取自当前的工作区，要和标签那个提交一样（脚本可以比标签新：标签打好以后才改好的检查脚本照样能用）
# sign-macos.sh 按程序名在 entitlements 里找 .plist，没提交的也会用上，所以多出来的也算不一样
ENT_DIR="apps/desktop/src-tauri/entitlements"
if ! git -C "$ROOT" diff --quiet "$COMMIT" -- "$ENT_DIR" apps/desktop/src-tauri/dmg || [[ -n "$(git -C "$ROOT" ls-files --others -- "$ENT_DIR/*.plist")" ]]; then
  echo "apps/desktop/src-tauri 里的 entitlements 或 dmg 和标签 ${TAG} 的不一样，先换回标签那一版再签" >&2
  exit 1
fi
PKG="Captae_${VER}_x64-unsigned.app.tar.gz"
DIR="$ROOT/target/release/intel-$VER"
mkdir -p "$DIR"

if [[ -n "$RUN" ]]; then
  runs="$RUN"
else
  runs="$(gh run list --repo "$REPO" --workflow release-winlinux.yml --status success --limit 10 --json databaseId --jq '.[].databaseId')"
fi
found=""
want=""
for r in $runs; do
  # 只认手动运行的 release-winlinux.yml：别的流水线、别人的 PR 也能在日志里打出同样的几行，那种编出来的不能签
  # 也只认从 main 或这个标签运行的：别的分支上的流水线文件可能改过
  from="$(gh api "repos/$REPO/actions/runs/$r" --jq '.path + " " + .event + " " + .head_branch')"
  if [[ "$from" != ".github/workflows/release-winlinux.yml workflow_dispatch main" && "$from" != ".github/workflows/release-winlinux.yml workflow_dispatch $TAG" ]]; then
    echo "第 $r 次运行不是从 main 或 ${TAG} 手动运行的 release-winlinux.yml（是 ${from}），不用" >&2
    continue
  fi
  log="$(gh run view "$r" --repo "$REPO" --log 2>/dev/null | grep -oE 'CAPTAE-(COMMIT [0-9a-f]{40}|SHA256 [0-9a-f]{64}  [^ ]+)' || true)"
  want="$(awk -v f="$PKG" '$1 == "CAPTAE-SHA256" && $3 == f {print $2; exit}' <<<"$log")"
  if [[ -n "$want" ]] && grep -qx "CAPTAE-COMMIT $COMMIT" <<<"$log"; then
    found="$r"
    break
  fi
done
if [[ -z "$found" ]]; then
  echo "没找到编了 ${TAG}（${COMMIT}）Intel 版的运行：先手动运行 release-winlinux.yml（填标签，平台选 all 或 macos-intel），或者用 --run 指定" >&2
  exit 1
fi
echo "用 release-winlinux.yml 第 $found 次运行编的（提交 ${COMMIT}）"

sum() { shasum -a 256 "$1" | awk '{print $1}'; }
if [[ ! -f "$DIR/$PKG" || "$(sum "$DIR/$PKG")" != "$want" ]]; then
  rm -f "$DIR/$PKG"
  gh run download "$found" --repo "$REPO" --name captae-macos-intel-unsigned --dir "$DIR"
fi
got="$(sum "$DIR/$PKG")"
if [[ "$got" != "$want" ]]; then
  echo "$PKG 和日志里的不一样（日志里 ${want}，取到的 ${got}），不签" >&2
  exit 1
fi
echo "  ${PKG} 和 CI 编出来的一样（${got}）"

exec "$ROOT/scripts/build-release.sh" --prebuilt "$DIR/$PKG"
