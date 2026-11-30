#!/usr/bin/env bash
set -euo pipefail
test "${VERCEL_ENV:-}" = preview
test "${VERCEL_PROJECT_ID:-}" = prj_AYaUi32KTDHak8I7dmdQpDrqd8SI
test ! -e api/index.js
test "$(git hash-object 'lib/core/theme/amina_visual_language.dart')" = '222399d3e6cd19ef7a988bc4ce958c052ba7ba17'
test "$(git hash-object 'lib/core/theme/app_theme.dart')" = '971b4a35b16335053ad175e6a3b8db3e2dd2ea91'
test "$(git hash-object 'lib/features/navigation/d2_guest_entry.dart')" = '3da58f0f56d5f691e561b8adcd8c0e956b935255'
test "$(git hash-object 'lib/features/navigation/d2_guest_shell.dart')" = '1a858fcd6185f43e73650afcd678ceb61f5ae94f'
test "$(git hash-object 'lib/features/navigation/d2_native_credential_fields.dart')" = '3cab205e66b8260a85cb0091e1c0f6cc4119ce78'
test "$(git hash-object 'lib/features/navigation/d2_native_credential_fields_stub.dart')" = '4855492b45cf484c3042aaffdd201d399f297bdd'
test "$(git hash-object 'lib/features/navigation/d2_native_credential_fields_web.dart')" = '862d574d28464911e047b578ce88667bcbd8fba2'
test "$(git hash-object 'pubspec.lock')" = '4fab84f1bdaa55e522131392889056a9e52e4f54'
test "$(git hash-object 'pubspec.yaml')" = '880e3fcc841bf1eeafdc979b05e9f3f5a6b32f10'
test "$(git hash-object 'web/flutter_bootstrap.js')" = '7a3e7054028c4786d94a1e5be5f0a8a87b5fd1e5'
SDK="$(mktemp -d)/flutter"
git clone --depth 1 --branch 3.41.7 https://github.com/flutter/flutter.git "$SDK"
test "$(git -C "$SDK" rev-parse HEAD)" = cc0734ac716fbb8b90f3f9db8020958b1553afa7
export PATH="$SDK/bin:$PATH"
flutter pub get --enforce-lockfile
test "$(git hash-object 'lib/core/theme/amina_visual_language.dart')" = '222399d3e6cd19ef7a988bc4ce958c052ba7ba17'
test "$(git hash-object 'lib/core/theme/app_theme.dart')" = '971b4a35b16335053ad175e6a3b8db3e2dd2ea91'
test "$(git hash-object 'lib/features/navigation/d2_guest_entry.dart')" = '3da58f0f56d5f691e561b8adcd8c0e956b935255'
test "$(git hash-object 'lib/features/navigation/d2_guest_shell.dart')" = '1a858fcd6185f43e73650afcd678ceb61f5ae94f'
test "$(git hash-object 'lib/features/navigation/d2_native_credential_fields.dart')" = '3cab205e66b8260a85cb0091e1c0f6cc4119ce78'
test "$(git hash-object 'lib/features/navigation/d2_native_credential_fields_stub.dart')" = '4855492b45cf484c3042aaffdd201d399f297bdd'
test "$(git hash-object 'lib/features/navigation/d2_native_credential_fields_web.dart')" = '862d574d28464911e047b578ce88667bcbd8fba2'
test "$(git hash-object 'pubspec.lock')" = '4fab84f1bdaa55e522131392889056a9e52e4f54'
test "$(git hash-object 'pubspec.yaml')" = '880e3fcc841bf1eeafdc979b05e9f3f5a6b32f10'
test "$(git hash-object 'web/flutter_bootstrap.js')" = '7a3e7054028c4786d94a1e5be5f0a8a87b5fd1e5'
flutter build web --release --no-pub --no-web-resources-cdn --target=tool/d2_iphone_preview.dart --output=build/web
python3 -m venv /tmp/d2-preview-fonts
/tmp/d2-preview-fonts/bin/python -m pip install --only-binary=:all: --require-hashes -r ../scripts/h4-font-requirements.txt
/tmp/d2-preview-fonts/bin/python ../scripts/prepare_d1_runtime_fonts.py build/web assets/fonts
python3 -c 'import sys; sys.path.insert(0,".."); from scripts.prepare_h4_isolated_bootstrap import prepare; prepare("build/web","web/flutter_bootstrap.js")'
node --check build/web/flutter_bootstrap.js
rm -f build/web/flutter_service_worker.js build/web/iamina_service_worker.js build/web/iamina_app_lock.js
printf '%s\n' '79eeb07c0436f5600d6f1ca9614ec8df1a90804f' > build/web/source-sha.txt
printf 'D2_IPHONE_PREVIEW_SOURCE=%s\n' '79eeb07c0436f5600d6f1ca9614ec8df1a90804f'
