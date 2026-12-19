#!/bin/bash
# Make the local code-signing identity host/build.sh signs Dark Army with.
#
# Why: an ad-hoc signed app's designated requirement is its cdhash, which
# every build changes, so macOS forgets every privacy answer tied to it — App
# Management, Documents, Photos… — after each rebuild and the person ticks the
# switch again. A self-signed certificate gives a requirement of
# `identifier … and certificate leaf = H"…"`, which stays put across builds.
#
# The identity lives in its own keychain, ~/.dark-army/signing.keychain-db,
# with a random password in ~/.dark-army/signing.keychain-pass (mode 600), so
# build.sh can unlock it and codesign can use the key from any terminal. In the
# login keychain codesign fails with errSecInternalComponent unless the
# person's login password is typed into `security set-key-partition-list`.
#
# Run once per Mac. Idempotent: an existing keychain is left alone. Nothing
# here is trusted system-wide and nothing leaves the machine.
set -euo pipefail

NAME="Dark Army Local Signing"
DIR="$HOME/.dark-army"
KEYCHAIN="$DIR/signing.keychain-db"
PASSFILE="$DIR/signing.keychain-pass"

if [ -f "$KEYCHAIN" ] && [ -f "$PASSFILE" ]; then
    echo "make_signing_identity: $KEYCHAIN already exists"
    exit 0
fi

mkdir -p "$DIR"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/dark-army-sign.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

cat >"$WORK/req.cnf" <<EOF
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = $NAME
[ext]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
EOF

openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
    -keyout "$WORK/key.pem" -out "$WORK/cert.pem" -config "$WORK/req.cnf" 2>/dev/null
# A throwaway passphrase: macOS's `security import` refuses an empty one.
P12PASS="dark-army-$$"
openssl pkcs12 -export -legacy -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
    -name "$NAME" -out "$WORK/id.p12" -passout "pass:$P12PASS" 2>/dev/null \
  || openssl pkcs12 -export -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
    -name "$NAME" -out "$WORK/id.p12" -passout "pass:$P12PASS"

umask 077
openssl rand -hex 24 >"$PASSFILE"
KPASS="$(cat "$PASSFILE")"
rm -f "$KEYCHAIN"
security create-keychain -p "$KPASS" "$KEYCHAIN"
# No auto-lock: a long build must not find the keychain locked at signing time.
security set-keychain-settings "$KEYCHAIN"
security unlock-keychain -p "$KPASS" "$KEYCHAIN"
security import "$WORK/id.p12" -k "$KEYCHAIN" -P "$P12PASS" -T /usr/bin/codesign
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KPASS" \
    "$KEYCHAIN" >/dev/null
echo "make_signing_identity: \"$NAME\" in $KEYCHAIN"
