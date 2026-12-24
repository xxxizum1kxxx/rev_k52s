#!/usr/bin/env bash
# Start the GhidraMCP headless server on 127.0.0.1:8089 with the K5IIs project open.
# Do not run while the same project is open in the Ghidra GUI (project lock).
set -euo pipefail
shopt -s nullglob

ROOT=$(cd "$(dirname "$0")/.." && pwd)

if [ -z "${GHIDRA_HOME:-}" ]; then
    candidates=(
        "$HOME"/tools/ghidra_*_PUBLIC
        /opt/homebrew/Caskroom/ghidra/*/ghidra_*_PUBLIC
        /usr/local/Caskroom/ghidra/*/ghidra_*_PUBLIC
        /opt/ghidra_*_PUBLIC
        /opt/ghidra
    )
    for (( i=${#candidates[@]}-1; i>=0; i-- )); do
        if [ -d "${candidates[$i]}/Ghidra" ]; then
            GHIDRA_HOME="${candidates[$i]}"
            break
        fi
    done
fi
: "${GHIDRA_HOME:?GHIDRA_HOME not set and no Ghidra installation found}"

if [ -z "${JAVA_HOME:-}" ]; then
    for candidate in /opt/homebrew/opt/openjdk@25/libexec/openjdk.jdk/Contents/Home \
                     /opt/homebrew/opt/openjdk/libexec/openjdk.jdk/Contents/Home \
                     /usr/local/opt/openjdk@25/libexec/openjdk.jdk/Contents/Home \
                     /usr/local/opt/openjdk/libexec/openjdk.jdk/Contents/Home; do
        if [ -x "$candidate/bin/java" ]; then JAVA_HOME="$candidate"; break; fi
    done
    if [ -z "${JAVA_HOME:-}" ] && [ -x /usr/libexec/java_home ]; then
        JAVA_HOME=$(/usr/libexec/java_home -v 21+ 2>/dev/null || true)
    fi
fi
JAVA="${JAVA_HOME:+$JAVA_HOME/bin/}java"

mcp_jars=("$GHIDRA_HOME"/Ghidra/Extensions/GhidraMCP/lib/GhidraMCP-*.jar)
if [ ${#mcp_jars[@]} -eq 0 ]; then
    echo "error: GhidraMCP jar not found under $GHIDRA_HOME/Ghidra/Extensions/GhidraMCP/lib/" >&2
    exit 1
fi
CP="${mcp_jars[${#mcp_jars[@]}-1]}"

for jar in "$GHIDRA_HOME"/Ghidra/{Framework,Features,Debug,Processors}/*/lib/*.jar \
           "$GHIDRA_HOME"/Ghidra/Extensions/*fr60*/lib/*.jar; do
    CP="$CP:$jar"
done

if [ ! -f "$ROOT/ghidra/K5IIs.gpr" ]; then
    echo "error: Ghidra project $ROOT/ghidra/K5IIs.gpr not found." >&2
    echo "Import the firmware with tools/firmware_setup.py and build the Ghidra project first (see notes/README.md)." >&2
    exit 1
fi

exec "$JAVA" -Xmx${GHIDRA_MCP_XMX:-8g} -XX:+UseG1GC \
    -Dghidra.home="$GHIDRA_HOME" -Dapplication.name=GhidraMCP \
    -classpath "$CP" com.xebyte.headless.GhidraMCPHeadlessServer \
    --bind 127.0.0.1 --port 8089 \
    --project "$ROOT/ghidra/K5IIs.gpr" --program fwdc218b_dec.bin "$@"
