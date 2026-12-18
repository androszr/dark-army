#!/bin/bash
# Make the local code-signing identity host/build.sh signs Dark Army with.
#
# Why: an ad-hoc signed app's designated requirement is its cdhash, which
# every build changes, so macOS forgets every privacy answer tied to it — App
# Management, Documents, Photos… — after each rebuild and the person ticks the
# switch again. A self-signed certificate gives a requirement of
# `identifier … and certificate leaf = H"…"`, which stays put across builds.
#
# Run once per Mac. Idempotent: an existing identity is left alone. The key
# lives in the login keychain and only /usr/bin/codesign may use it without a
# prompt. Nothing here is trusted system-wide and nothing leaves the machine.
set -euo pipefail

NAME="${DARK_ARMY_SIGN_NAME:-Dark Army Local Signing}"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

if security find-certificate -c "$NAME" "$KEYCHAIN" >/dev/null 2>&1; then
    echo "make_signing_identity: \"$NAME\" already in the login keychain"
    exit 0
fi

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
PASS="dark-army-$$"
openssl pkcs12 -export -legacy -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
    -name "$NAME" -out "$WORK/id.p12" -passout "pass:$PASS" 2>/dev/null \
  || openssl pkcs12 -export -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
    -name "$NAME" -out "$WORK/id.p12" -passout "pass:$PASS"
security import "$WORK/id.p12" -k "$KEYCHAIN" -P "$PASS" -T /usr/bin/codesign
echo "make_signing_identity: \"$NAME\" added to the login keychain"
