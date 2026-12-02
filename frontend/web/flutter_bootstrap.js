{{flutter_js}}
{{flutter_build_config}}

_flutter.loader.load();

const IAMINA_HOSTED_REVIEW =
  window.location.hostname === 'iamina-review.vercel.app' ||
  (window.location.hostname.startsWith('iamina-review-') &&
    window.location.hostname.endsWith('.vercel.app'));

const cleanupHostedReviewCaches = async () => {
  try {
    const registrations = await navigator.serviceWorker.getRegistrations();
    await Promise.all(
      registrations
        .filter((registration) =>
          registration.scope.startsWith(window.location.origin),
        )
        .map((registration) => registration.unregister()),
    );
  } catch (error) {
    console.warn('IAMINA hosted-review service worker cleanup failed', error);
  }

  try {
    const names = await caches.keys();
    await Promise.all(
      names
        .filter((name) => name.startsWith('iamina-app-shell-'))
        .map((name) => caches.delete(name)),
    );
  } catch (error) {
    console.warn('IAMINA hosted-review cache cleanup failed', error);
  }
};

// Ordinary Web is online-only. Do not install a new offline app shell.
// Preserve the existing, scoped hosted-review cleanup; do not touch patient DBs.
if ('serviceWorker' in navigator && IAMINA_HOSTED_REVIEW) {
  cleanupHostedReviewCaches();
}
