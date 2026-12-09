// The service worker can serve the app shell for /full/ without following the
// server redirect. This runtime script runs before GeoLibre reads the URL.
(() => {
  const url = new URL(window.location.href);
  const launchParameters = ['url', 'project', 'projectUrl', 'project_url', 'data', 'service', 'stac', 'tool'];
  if (!['/full', '/full/', '/full/index.html'].includes(url.pathname) || url.hash
      || launchParameters.some((key) => url.searchParams.get(key)?.trim())
      || /^\?https?(?::|%3a)/i.test(url.search)) return;

  url.pathname = '/full/index.html';
  url.searchParams.set('url', new URL('/full/project.geolibre.json', url.origin).href);
  if (!url.searchParams.has('theme')) url.searchParams.set('theme', 'dark');
  window.history.replaceState(window.history.state, '', url.href);
})();
