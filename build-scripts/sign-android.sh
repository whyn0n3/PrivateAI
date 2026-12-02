#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${PRIVATEAI_KEYSTORE:?}" "${PRIVATEAI_STORE_PASS:?}" "${PRIVATEAI_KEY_PASS:?}" "${PRIVATEAI_ALIAS:?}"
temp=$(mktemp -d "${RUNNER_TEMP:-/tmp}/privateai-sign-XXXXXXXX")
trap 'rm -f "$temp/key.jks" "$temp/aligned.apk"; rmdir "$temp"' EXIT
printf '%s' "$PRIVATEAI_KEYSTORE" | base64 --decode > "$temp/key.jks"
tools="$ANDROID_HOME/build-tools/36.0.0"
align="$tools/zipalign"; signer="$tools/apksigner"
if [[ ${OS:-} == Windows_NT ]]; then align+='.exe'; signer+='.bat'; fi
mkdir -p signed
"$align" -P 16 -f 4 android/app/build/outputs/apk/release/app-release-unsigned.apk "$temp/aligned.apk"
"$signer" sign --ks "$temp/key.jks" --ks-key-alias "$PRIVATEAI_ALIAS" --ks-pass env:PRIVATEAI_STORE_PASS \
  --key-pass env:PRIVATEAI_KEY_PASS --out signed/PrivateAI-Android.apk "$temp/aligned.apk"
"$signer" verify --verbose --print-certs signed/PrivateAI-Android.apk
(cd signed && sha256sum PrivateAI-Android.apk > SHA256SUMS)
