#!/usr/bin/env bash
# Ubuntu/WSL dependencies: mono-devel libevent-dev libsqlite3-dev liblzma-dev liblua5.4-dev
set -euo pipefail
cd "$(dirname "$0")/.."
for command in git curl tar make g++ xbuild mono python3; do
    command -v "$command" >/dev/null || { echo "Missing dependency: $command" >&2; exit 1; }
done
mkdir -p third_party/tools
checkout() {
    local repo="$1" target="$2" revision="$3"
    if [[ ! -d "$target/.git" ]]; then
        git clone "$repo" "$target"
        git -C "$target" checkout --detach "$revision"
    fi
    [[ "$(git -C "$target" rev-parse HEAD)" == "$revision" ]] || {
        echo "Unexpected revision in $target; refusing to overwrite checkout" >&2; exit 1;
    }
}
checkout https://github.com/moecube/ygopro.git third_party/ygopro 176fc60c9bb2d3ee1d984a743647629b1503d4ca
checkout https://github.com/IceYGO/windbot.git third_party/windbot dec0535f8669dca01457a898890a968139711b19
git -C third_party/ygopro submodule update --init --depth 1
if [[ ! -x third_party/tools/premake5 ]]; then
    curl -fL --retry 2 https://github.com/premake/premake-core/releases/download/v5.0.0-beta8/premake-5.0.0-beta8-linux.tar.gz -o third_party/tools/premake.tar.gz
    tar -xzf third_party/tools/premake.tar.gz -C third_party/tools
    chmod +x third_party/tools/premake5
fi
(
    cd third_party/ygopro
    ../tools/premake5 --no-build-lua --lua-include-dir=/usr/include/lua5.4 --lua-lib-name=lua5.4-c++ gmake
    make -C build config=release -j"${BUILD_JOBS:-4}"
)
if git -C third_party/windbot apply --reverse --check ../../patches/windbot-mono.patch 2>/dev/null; then
    : # Already applied.
else
    git -C third_party/windbot apply --check ../../patches/windbot-mono.patch
    git -C third_party/windbot apply ../../patches/windbot-mono.patch
fi
xbuild third_party/windbot/WindBot.csproj /p:Configuration=Release /p:Platform=AnyCPU /verbosity:quiet

# Build the lightweight ocgcore shared bridge for Python ctypes
if [[ -f csrc/ocgcore_bridge.cpp ]]; then
    g++ -std=c++17 -O2 -shared -fPIC \
        -Ithird_party/ygopro/ocgcore \
        -I/usr/include/lua5.4 \
        csrc/ocgcore_bridge.cpp \
        third_party/ygopro/ocgcore/*.cpp \
        -llua5.4-c++ -lsqlite3 \
        -o ygokit/libocgcore_bridge.so
fi
