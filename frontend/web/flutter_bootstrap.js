{{flutter_js}}
{{flutter_build_config}}

// WebKit 26 can leave CanvasKit frames blank after viewport changes.
// Use Flutter's supported software rasterizer on Apple WebKit only.
// Other engines retain the default renderer; no auth, network or cache policy changes.
const IAMINA_APPLE_WEBKIT =
  navigator.vendor === 'Apple Computer, Inc.' &&
  /AppleWebKit\//.test(navigator.userAgent);
if (IAMINA_APPLE_WEBKIT) {
  _flutter.loader.load({config: {canvasKitForceCpuOnly: true}});
} else {
  _flutter.loader.load();
}

const IAMINA_HOSTED_REVIEW =
  window.location.hostname === 'iamina-review.vercel.app' ||
  (window.location.hostname.startsWith('iamina-review-') &&
    window.location.hostname.endsWith('.vercel.app'));


if ('serviceWorker' in navigator) {
  if (IAMINA_HOSTED_REVIEW) {
    // Hosted Review cleanup is awaited in index.html before module import.
    // Never unregister or mutate cache state again after Flutter starts.
  } else {
    const IAMINA_FALLBACK_RELEASE = '0.1.1+2';

    const readCurrentIaminaRelease = async () => {
      try {
        const response = await fetch(
          `iamina_service_worker.js?release_probe=${Date.now()}`,
          {
            cache: 'no-store',
            credentials: 'same-origin',
          },
        );
        if (!response.ok) {
          throw new Error(`release probe HTTP ${response.status}`);
        }
        const text = await response.text();
        const match = text.match(/const IAMINA_CACHE_SCHEMA = '([^']+)';/);
        if (!match || !match[1]) {
          throw new Error('release marker missing from service worker');
        }
        return match[1];
      } catch (error) {
        console.warn(
          'IAMINA service worker release discovery failed; keeping installed release',
          error,
        );
        return IAMINA_FALLBACK_RELEASE;
      }
    };

    const registerIaminaServiceWorker = async () => {
      const release = await readCurrentIaminaRelease();
      const scriptUrl =
        `iamina_service_worker.js?release=${encodeURIComponent(release)}`;

      navigator.serviceWorker
        .register(scriptUrl, {
          scope: './',
          updateViaCache: 'none',
        })
        .then((registration) => {
          // A browser policy or headless test may resolve registration with no
          // usable service worker. Never schedule an update on undefined.
          if (!registration || typeof registration.update !== 'function') {
            console.warn('IAMINA service worker update skipped: no registration');
            return;
          }
          // Same-release changes are still checked without blocking startup.
          // Normal releases change IAMINA_CACHE_SCHEMA, which changes scriptUrl
          // and deterministically starts the browser update algorithm.
          window.setTimeout(() => {
            registration.update().catch((error) => {
              console.warn('IAMINA service worker update check failed', error);
            });
          }, 3000);
        })
        .catch((error) => {
          console.warn('IAMINA service worker registration failed', error);
        });
    };

    if (document.readyState === 'complete') {
      registerIaminaServiceWorker();
    } else {
      window.addEventListener('load', registerIaminaServiceWorker, { once: true });
    }
  }
}
