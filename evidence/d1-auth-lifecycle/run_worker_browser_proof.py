import asyncio
import hashlib
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent
WEB = Path(os.environ.get("D1_WEB_ROOT", str(ROOT / "web")))
WORKTREE = Path(os.environ.get("D1_SOURCE_ROOT", "/workspace/iamina-d1-drift-qual.gLt1IX/IAMINA_MVP"))
FLUTTER = Path(os.environ.get("D1_FLUTTER", shutil.which("flutter") or "/workspace/iamina-d1-drift-qual.gLt1IX/toolchain/flutter/bin/flutter"))
EXPECTED_SHA = os.environ.get("EXPECTED_SHA", "cb04d0691c4948b8e48a202720915a16babd4354")
BROWSER_ENGINE = os.environ.get("D1_BROWSER", "chromium")
CHROMIUM_EXECUTABLE = os.environ.get("D1_CHROMIUM_EXECUTABLE")
PROOF_DIR = Path(os.environ.get("D1_PROOF_DIR", ROOT))


def run(args):
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout or result.stderr).strip()


def inspect_storage_script():
    return """async ({runId, storageNames}) => {
      async function readFile(dbName) {
        const db = await new Promise((resolve, reject) => {
          const request = indexedDB.open(dbName);
          request.onsuccess = () => resolve(request.result);
          request.onerror = () => reject(request.error);
        });
        const names = Array.from(db.objectStoreNames);
        if (!db.objectStoreNames.contains('files') || !db.objectStoreNames.contains('blocks')) {
          db.close();
          return {error: 'expected files/blocks stores missing', objectStoreNames: names};
        }
        const bytes = await new Promise((resolve, reject) => {
          const tx = db.transaction(['files', 'blocks'], 'readonly');
          const fileStore = tx.objectStore('files');
          const blockStore = tx.objectStore('blocks');
          const filesRequest = fileStore.getAll();
          const fileKeysRequest = fileStore.getAllKeys();
          const blocksRequest = blockStore.getAll();
          const blockKeysRequest = blockStore.getAllKeys();
          tx.oncomplete = () => {
            const fileIndex = filesRequest.result.findIndex(item => item.name === '/vault.db');
            if (fileIndex < 0) return reject(new Error('vault db file entry missing'));
            const file = filesRequest.result[fileIndex];
            const fileId = fileKeysRequest.result[fileIndex];
            const chunks = [];
            for (let i = 0; i < blocksRequest.result.length; i++) {
              const key = blockKeysRequest.result[i];
              if (Array.isArray(key) && key[0] === fileId) {
                chunks.push([key[1], new Uint8Array(blocksRequest.result[i])]);
              }
            }
            chunks.sort((a, b) => a[0] - b[0]);
            const result = new Uint8Array(file.length);
            for (const [offset, chunk] of chunks) {
              result.set(chunk.subarray(0, Math.max(0, Math.min(chunk.length, file.length - offset))), offset);
            }
            db.close();
            resolve(result);
          };
          tx.onerror = () => reject(tx.error);
        });
        const latin1 = new TextDecoder('latin1').decode(bytes);
        const dekHex = window.__d1ProbeVaultDeks?.[dbName];
        const dekBytes = dekHex ? Uint8Array.from(dekHex.match(/.{2}/g), pair => parseInt(pair, 16)) : new Uint8Array();
        const dekHexBytes = dekHex ? new TextEncoder().encode(dekHex) : new Uint8Array();
        function includesBytes(haystack, needle) {
          if (!needle.length) return false;
          outer: for (let i = 0; i <= haystack.length - needle.length; i++) {
            for (let j = 0; j < needle.length; j++) if (haystack[i + j] !== needle[j]) continue outer;
            return true;
          }
          return false;
        }
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        const sha256 = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
        return {
          byteLength: bytes.length,
          hasSqliteHeader: latin1.startsWith('SQLite format 3'),
          leakedSentinelA: latin1.includes('D1_SYNTHETIC_PATIENT_A_93ad'),
          leakedSentinelB: latin1.includes('D1_SYNTHETIC_PATIENT_B_71c4'),
          leakedSyntheticKeys: latin1.includes('synthetic-key-for-vault-a') || latin1.includes('synthetic-key-for-vault-b'),
          dekAvailableForStrictLeakCheck: dekBytes.length === 32,
          leakedDekMaterial: includesBytes(bytes, dekBytes) || includesBytes(bytes, dekHexBytes),
          sha256,
        };
      }
      return {
        databases: await indexedDB.databases(),
        vaultA: await readFile(storageNames.vaultA),
        vaultB: await readFile(storageNames.vaultB),
      };
    }"""


async def run_phase(playwright, profile, base_url, phase, run_id, recovery_a, recovery_b):
    browser_type = getattr(playwright, BROWSER_ENGINE)
    launch_options = {"headless": True}
    if BROWSER_ENGINE == "chromium" and CHROMIUM_EXECUTABLE:
        launch_options["executable_path"] = CHROMIUM_EXECUTABLE
        launch_options["args"] = ["--no-sandbox"]
    context = await browser_type.launch_persistent_context(profile, **launch_options)
    browser_version = context.browser.version
    await context.add_init_script(script=(
        f"window.__d1SyntheticRecoveryA = {json.dumps(recovery_a)};"
        f"window.__d1SyntheticRecoveryB = {json.dumps(recovery_b)};"
    ))
    page = context.pages[0] if context.pages else await context.new_page()
    page_errors, requests, worker_urls, external_blocked = [], [], [], []
    async def block_external(route):
        external_blocked.append(route.request.url)
        await route.abort("blockedbyclient")
    await context.route("https://**/*", block_external)
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    page.on("request", lambda request: requests.append(request.url))
    page.on("worker", lambda worker: worker_urls.append(worker.url))
    response = await page.goto(
        f"{base_url}/flutter-build/index.html?phase={phase}&run={run_id}",
        wait_until="load",
        timeout=30_000,
    )
    await page.wait_for_function("document.body.innerText.startsWith('{')", timeout=120_000)
    result = json.loads(await page.locator("body").inner_text())
    ciphertext = None
    wrapper_storage = None
    if phase == "verify":
        ciphertext = await page.evaluate(inspect_storage_script(), {
            "runId": run_id,
            "storageNames": result["storage_names"],
        })
        wrapper_storage = await page.evaluate("""({runId, secrets}) => {
          const prefix = `${runId}-key-wrappers-`;
          const entries = Object.keys(localStorage)
            .filter(key => key.startsWith(prefix))
            .map(key => JSON.parse(localStorage.getItem(key)));
          const serialized = JSON.stringify(entries);
          const markerAbsent = secrets.every(secret => !serialized.includes(secret));
          const valid = entries.length === 2 && entries.every(entry =>
            Object.keys(entry).sort().join(',') === 'password,recovery' &&
            ['password', 'recovery'].every(purpose => {
              const item = entry[purpose];
              return item.kdf === 'Argon2id' && item.kdfVersion === 19 &&
                item.memoryKiB === 19456 && item.iterations === 2 &&
                item.parallelism === 1 && item.cipher === 'AES-256-GCM' &&
                item.vaultId && item.purpose === purpose &&
                item.salt && item.nonce && item.ciphertext && item.mac;
            }));
          const allCiphertexts = entries.flatMap(entry => [entry.password.ciphertext, entry.recovery.ciphertext]);
          return {
            recordCount: entries.length,
            expectedKdfAndCipher: valid,
            clearPassphraseAndRecoveryMarkersAbsent: markerAbsent,
            allFourWrapperCiphertextsDistinct: new Set(allCiphertexts).size === 4,
          };
        }""", {"runId": run_id, "secrets": [
            "synthetic-user-passphrase-A-2026",
            "synthetic-user-passphrase-B-2026",
            "synthetic-user-passphrase-A-rotated-2026",
            recovery_a,
            recovery_b,
        ]})
        await page.evaluate("delete window.__d1ProbeVaultDeks; delete window.__d1SyntheticRecoveryA; delete window.__d1SyntheticRecoveryB;")
    else:
        await page.goto("about:blank", wait_until="load")
    await context.close()
    return {
        "browser_version": browser_version,
        "http_status": response.status if response else None,
        "result": result,
        "page_errors": page_errors,
        "requests": requests,
        "worker_urls": worker_urls,
        "external_blocked": external_blocked,
        "indexeddb_ciphertext": ciphertext,
        "local_key_wrapper_storage": wrapper_storage,
    }


async def main():
    if BROWSER_ENGINE not in {"chromium", "webkit"}:
        raise AssertionError(f"Unsupported D1 browser engine: {BROWSER_ENGINE}")
    if BROWSER_ENGINE == "webkit":
        assert platform.system() == "Darwin", "WebKit qualification requires the macOS runner"
    assert FLUTTER.is_file(), f"Flutter executable not found: {FLUTTER}"
    PROOF_DIR.mkdir(parents=True, exist_ok=True)
    handler = lambda *args, **kwargs: SimpleHTTPRequestHandler(*args, directory=str(WEB), **kwargs)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        async with async_playwright() as playwright:
            with tempfile.TemporaryDirectory(prefix=f"d1-encrypted-worker-{BROWSER_ENGINE}-") as profile:
                run_id = uuid.uuid4().hex
                recovery_a = secrets.token_urlsafe(32)
                recovery_b = secrets.token_urlsafe(32)
                seed = await run_phase(playwright, profile, base_url, "seed", run_id, recovery_a, recovery_b)
                verify = await run_phase(playwright, profile, base_url, "verify", run_id, recovery_a, recovery_b)
                auth_lifecycle = await run_phase(playwright, profile, base_url, "authLifecycle", run_id, recovery_a, recovery_b)
        (PROOF_DIR / "worker_browser_phase_debug.json").write_text(
            json.dumps({"seed": seed, "verify": verify, "auth_lifecycle": auth_lifecycle}, indent=2) + "\n"
        )
        source_sha = run(["git", "-C", str(WORKTREE), "rev-parse", "HEAD"])
        assert source_sha == EXPECTED_SHA, f"unexpected source SHA: {source_sha}"
        report = {
            "source": {
                "branch": run(["git", "-C", str(WORKTREE), "branch", "--show-current"]),
                "sha": run(["git", "-C", str(WORKTREE), "rev-parse", "HEAD"]),
                "worktree_status": run(["git", "-C", str(WORKTREE), "status", "--short", "--branch"]),
            },
            "environment": {
                "platform": platform.platform(),
                "platform_system": platform.system(),
                "python": sys.version.split()[0],
                "flutter": run([str(FLUTTER), "--version"]).splitlines()[0],
                "dart": run([str(FLUTTER.parent / "dart"), "--version"]),
                "browser_engine": BROWSER_ENGINE,
                "browser_versions": sorted({
                    seed["browser_version"],
                    verify["browser_version"],
                    auth_lifecycle["browser_version"],
                }),
                "playwright": run([sys.executable, "-c", "from importlib.metadata import version; print(version('playwright'))"]),
                "drift": "2.31.0",
                "sqlite3": "2.9.4",
                "web": "1.1.1",
                "cryptography_poc_only": "2.9.0",
            "application_database": {
                "class": "amina.data.drift.database.AppDatabase",
                "constructor": "AppDatabase.testPatientVault",
                "scope": "PatientVaultScope.nativeDjango with synthetic owner IDs 734 and 812",
                "schema_version": 12,
                "verified_tables": ["log_entries", "patient_treatment_declarations_v1"],
                "migration_path": "encrypted synthetic v11 fixture upgraded by real AppDatabase migration to v12",
            },
                "argon2id": {"memoryKiB": 19456, "iterations": 2, "parallelism": 1, "version": 19},
            },
            "command": "python run_worker_browser_proof.py",
            "expected_source_sha": EXPECTED_SHA,
            "fixture_run_id": run_id,
            "test_phases": {
                "seed": seed,
                "verify_after_browser_process_restart": verify,
                "real_auth_service_and_session_controller": auth_lifecycle,
            },
            "sqlite3mc_wasm_sha256": hashlib.sha256((WEB / "sqlite3mc.wasm").read_bytes()).hexdigest(),
            "worker_entrypoint_sha256": hashlib.sha256((WEB / "d1_encrypted_vault_worker.dart.js").read_bytes()).hexdigest(),
            "wrapper_storage": verify["local_key_wrapper_storage"],
            "key_handoff": {
                "transport": "structured-clone message with transferred MessagePorts; unwrapped random DEK omitted from URL, localStorage envelope, and IndexedDB name",
                "scope": "one dedicated Worker per vault connection",
                "limitation": "synthetic wrappers and recovery codes; no application unlock UX or production key lifecycle",
            },
            "limitations": [
                "Isolated Dart-to-JS Drift remote-worker proof. The actual AuthService and PatientVaultSessionController are exercised with the generated AppDatabase testPatientVault constructor; the production forPatientVault factory, Flutter UI/provider wiring, and production key lifecycle remain unqualified.",
                "Runs in Chromium on Linux; macOS WebKit worker integration is a separate gate.",
            ],
        }
        checks_seed = {
            "a_random_dek_and_two_wrappers": "PASS",
            "write_a_via_app_database": "PASS",
            "b_random_dek_and_two_wrappers": "PASS",
            "write_b_via_app_database": "PASS",
            "app_database_schema_v12": "PASS",
        }
        checks_verify = {
            "envelopes_persisted_locally_with_bounded_argon2id_params": "PASS",
            "passphrase_unlock_a_b": "PASS",
            "clear_dek_not_in_wrapper_storage": "PASS",
            "reopen_a_first": "PASS",
            "encrypted_app_database_v11_to_v12_migration": "PASS",
            "v11_declaration_preserved_with_pending_defaults": "PASS",
            "reopen_b": "PASS",
            "no_cross_vault_declaration_leak_to_b": "PASS",
            "lifecycle_a_b_a": "PASS",
            "synthetic_restore": "PASS",
            "wrong_passphrase_rejected": "PASS",
            "wrong_recovery_code_rejected": "PASS",
            "recovery_unwrap_matches_original_dek": "PASS",
            "recovery_rewrapped_to_new_passphrase": "PASS",
            "old_passphrase_rejected_after_rotation": "PASS",
            "recovery_survives_rotation_and_data_restores": "PASS",
            "cross_vault_dek_rejected": "PASS",
            "correct_dek_after_wrong_key": "PASS",
        }
        checks_auth = {
            "no_active_vault_without_authenticated_owner": "PASS",
            "authenticated_a_opens_only_a_vault": "PASS",
            "logout_a_retires_vault_before_async_completion": "PASS",
            "identity_change_a_to_b_isolates_writes_and_reads": "PASS",
            "b_logout_then_a_restore_preserves_owner_data": "PASS",
            "all_identity_api_calls_fully_mocked_and_expected": "PASS",
            "all_worker_connections_closed_at_logout": "PASS",
        }
        assert seed["http_status"] == 200 and verify["http_status"] == 200
        assert seed["result"]["status"] == "PASS" and seed["result"]["phase"] == "seed"
        assert seed["result"]["checks"] == checks_seed
        assert verify["result"]["status"] == "PASS" and verify["result"]["phase"] == "verify"
        assert verify["result"]["checks"] == checks_verify
        assert auth_lifecycle["http_status"] == 200
        assert auth_lifecycle["result"]["status"] == "PASS"
        assert auth_lifecycle["result"]["phase"] == "authLifecycle"
        assert auth_lifecycle["result"]["checks"] == checks_auth
        assert auth_lifecycle["result"]["synthetic_api_requests"] == [
            "POST /api/v1/auth/login", "POST /api/v1/auth/logout",
            "POST /api/v1/auth/login", "POST /api/v1/auth/logout",
            "POST /api/v1/auth/login", "POST /api/v1/auth/logout",
        ]
        assert seed["result"]["storage_names"] == verify["result"]["storage_names"]
        assert verify["result"]["storage_names"] == auth_lifecycle["result"]["storage_names"]
        names = verify["result"]["storage_names"]
        assert names["vaultA"] != names["vaultB"]
        assert names["vaultA"] == "amina_vault_v1_native_734"
        assert names["vaultB"] == "amina_vault_v1_native_812"
        assert not seed["page_errors"] and not verify["page_errors"] and not auth_lifecycle["page_errors"]
        all_requests = seed["requests"] + verify["requests"] + auth_lifecycle["requests"]
        nonlocal_requests = [url for url in all_requests if not url.startswith(base_url + "/")]
        blocked_resources = seed["external_blocked"] + verify["external_blocked"] + auth_lifecycle["external_blocked"]
        assert set(nonlocal_requests) == set(blocked_resources)
        assert all("/api/v1/auth/" not in url for url in nonlocal_requests)
        report["external_browser_resources"] = {
            "attempted_and_blocked": blocked_resources,
            "completed_external_requests": 0,
            "application_auth_calls": "MockClient only; exact synthetic trace asserted in Dart and runner",
        }
        assert all("synthetic-key" not in url for url in all_requests)
        assert seed["worker_urls"] and verify["worker_urls"] and auth_lifecycle["worker_urls"]
        assert all(url == base_url + "/flutter-build/d1_encrypted_vault_worker.dart.js" for url in seed["worker_urls"] + verify["worker_urls"] + auth_lifecycle["worker_urls"])
        wrappers = verify["local_key_wrapper_storage"]
        assert wrappers == {
            "recordCount": 2,
            "expectedKdfAndCipher": True,
            "clearPassphraseAndRecoveryMarkersAbsent": True,
            "allFourWrapperCiphertextsDistinct": True,
        }
        raw = verify["indexeddb_ciphertext"]
        indexed_names = {item["name"] for item in raw["databases"]}
        assert names["vaultA"] in indexed_names and names["vaultB"] in indexed_names
        assert raw["vaultA"]["byteLength"] > 0 and raw["vaultB"]["byteLength"] > 0
        for vault in (raw["vaultA"], raw["vaultB"]):
            assert vault["hasSqliteHeader"] is False
            assert vault["leakedSentinelA"] is False and vault["leakedSentinelB"] is False
            assert vault["leakedSyntheticKeys"] is False
            assert vault["dekAvailableForStrictLeakCheck"] is True
            assert vault["leakedDekMaterial"] is False
        assert raw["vaultA"]["sha256"] != raw["vaultB"]["sha256"]
        report["check_counts"] = {"PASS": len(checks_seed) + len(checks_verify) + len(checks_auth), "FAIL": 0, "SKIP": 0}
        report["overall"] = "PASS"
        (PROOF_DIR / "worker_browser_phase_debug.json").write_text(json.dumps({"seed": seed, "verify": verify, "auth_lifecycle": auth_lifecycle}, indent=2) + "\n")
        (PROOF_DIR / "worker_browser_proof.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    asyncio.run(main())
