#!/bin/bash
# Sign a release with Apple's Developer ID, have Apple notarise it, staple the
# ticket and zip the result. `build.sh --notarize` calls this; no other build
# does, so a build of your own keeps the identity macOS knows it by.
#
#   notarize.sh preflight                 check what a release needs; prints the
#                                         identity to sign with, changes nothing
#   notarize.sh sign <app> <identity>     sign everything in the bundle
#   notarize.sh submit <app> <zip>        notarise, staple, check, zip
#
# The App Store Connect secret is never seen here. The person stores it once
# with `xcrun notarytool store-credentials <profile>`; this script names the
# profile: DARK_ARMY_NOTARY_PROFILE, else dark-army-notary.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENTITLEMENTS="$SCRIPT_DIR/entitlements.plist"
PROFILE="${DARK_ARMY_NOTARY_PROFILE:-dark-army-notary}"

die() {
    echo "==> REFUSED: notarisation: $*" >&2
    exit 1
}

preflight() {
    local found ids count
    found="$(security find-identity -v -p codesigning 2>/dev/null)" \
        || die "the keychain could not be asked for signing certificates"
    ids="$(printf '%s\n' "$found" \
        | sed -n 's/^ *[0-9]*) \([0-9A-F]*\) "Developer ID Application: .*/\1/p' \
        | awk '!seen[$0]++')"
    count="$(printf '%s' "$ids" | awk 'NF' | wc -l | tr -d ' ')"
    [ "$count" != 0 ] \
        || die "there is no valid \"Developer ID Application\" certificate on this Mac. Create one in Xcode: Settings, Accounts, Manage Certificates, +, Developer ID Application."
    [ "$count" = 1 ] \
        || die "there are $count valid \"Developer ID Application\" certificates and a release is signed with exactly one. Remove or revoke the others (security find-identity -v -p codesigning)."
    xcrun --find notarytool >/dev/null 2>&1 \
        || die "notarytool is missing: select Xcode with sudo xcode-select -s /Applications/Xcode.app/Contents/Developer"
    xcrun notarytool history --keychain-profile "$PROFILE" >/dev/null 2>&1 \
        || die "Apple does not accept the stored sign-in \"$PROFILE\" (or there is no network). Store it once in your own Terminal: xcrun notarytool store-credentials $PROFILE"
    printf '%s\n' "$ids"
}

# Every Mach-O file in the bundle, the deepest first.
machos() {
    find "$1" -type f -exec file --mime-type {} + \
        | sed -n 's/\( (for architecture [^)]*)\)\{0,1\}: *application\/x-mach-binary$//p' \
        | awk '!seen[$0]++ { print gsub("/", "/") "\t" $0 }' \
        | sort -rn | cut -f2-
}

sign() {
    local app="$1" identity="$2"
    local panel="$app/Contents/Resources/Dark Army.app"
    local python="$app/Contents/MacOS/python"
    local loose="$app/Contents/Resources/BobPanel"
    local file framework list
    local with=(--force --options runtime --timestamp --sign "$identity")
    [ -f "$ENTITLEMENTS" ] || die "host/entitlements.plist is missing"
    [ -d "$panel" ] && [ -x "$python" ] || die "$app is not a whole Dark Army bundle"

    # Libraries first, without entitlements. The executables that carry them,
    # and the two bundles' own main programs, are signed below: codesign signs
    # a bundle's main program by signing the bundle.
    list="$(machos "$app")"
    [ -n "$list" ] || die "found nothing to sign in $app"
    while IFS= read -r file; do
        case "$file" in
            "$app/Contents/MacOS/Dark Army"|"$panel/Contents/MacOS/Dark Army") ;;
            "$python"|"$loose") ;;
            */Python.framework/Versions/*/Python) ;;
            *) codesign "${with[@]}" "$file" ;;
        esac
    done <<<"$list"
    for framework in "$app"/Contents/Frameworks/*.framework; do
        [ -d "$framework" ] && codesign "${with[@]}" "$framework"
    done
    [ -f "$loose" ] && codesign "${with[@]}" --entitlements "$ENTITLEMENTS" "$loose"
    codesign "${with[@]}" --entitlements "$ENTITLEMENTS" "$panel"
    # The same fixed identifier every other build gives it (build.sh).
    codesign "${with[@]}" --entitlements "$ENTITLEMENTS" \
        --identifier com.bob-companion.menubar.python "$python"
    codesign "${with[@]}" --entitlements "$ENTITLEMENTS" "$app"
    codesign --verify --deep --strict "$app" || die "the signed bundle does not verify"
}

submit() {
    local app="$1" zip="$2" work status id
    work="$(mktemp -d "${TMPDIR:-/tmp}/dark-army-notary.XXXXXX")"
    ditto -c -k --keepParent "$app" "$work/submit.zip"
    echo "==> Sending the app to Apple for notarisation (usually a few minutes)..."
    xcrun notarytool submit "$work/submit.zip" --keychain-profile "$PROFILE" \
        --wait --output-format json >"$work/result.json" || true
    status="$(plutil -extract status raw -o - "$work/result.json" 2>/dev/null || true)"
    id="$(plutil -extract id raw -o - "$work/result.json" 2>/dev/null || true)"
    if [ "$status" != Accepted ]; then
        cat "$work/result.json" >&2
        case "$id" in
            ""|*[!0-9A-Za-z-]*) ;;
            *) echo "==> Apple's log:" >&2
               xcrun notarytool log "$id" --keychain-profile "$PROFILE" >&2 || true ;;
        esac
        rm -rf "$work"
        die "Apple did not accept the app (${status:-no answer}); nothing was stapled or zipped."
    fi
    rm -rf "$work"
    xcrun stapler staple "$app" || die "the ticket could not be stapled"
    xcrun stapler validate "$app" || die "the stapled ticket does not validate"
    spctl --assess --type execute --verbose=2 "$app" || die "Gatekeeper would still refuse this app"
    # Zipped after stapling, so the ticket travels with the download.
    rm -f "$zip"
    ditto -c -k --keepParent "$app" "$zip"
    echo "==> Notarised: $zip"
}

case "${1:-}" in
    preflight) preflight ;;
    sign) [ $# = 3 ] || die "usage: notarize.sh sign <app> <identity>"; sign "$2" "$3" ;;
    submit) [ $# = 3 ] || die "usage: notarize.sh submit <app> <zip>"; submit "$2" "$3" ;;
    *) die "usage: notarize.sh preflight | sign <app> <identity> | submit <app> <zip>" ;;
esac
