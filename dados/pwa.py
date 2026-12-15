"""PWA do painel: manifest e service worker servidos na raiz (o escopo do SW precisa ser '/')."""
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.templatetags.static import static
from django.views.decorators.cache import cache_control

SW = """// Service worker do painel: só guarda arquivos estáticos (CSS, ícones, bibliotecas).
// Páginas com dados financeiros sempre vêm da rede e nunca ficam salvas no aparelho.
const CACHE = 'painel-v1';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(
  caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET') return;
  const estatico = (u.origin === location.origin && u.pathname.startsWith('%(static)s')) ||
    ['unpkg.com', 'cdn.jsdelivr.net', 'fonts.googleapis.com', 'fonts.gstatic.com'].includes(u.hostname);
  if (estatico) {
    e.respondWith(caches.open(CACHE).then((c) => c.match(r).then((hit) => hit || fetch(r).then((res) => {
      if (res.ok || res.type === 'opaque') c.put(r, res.clone());
      return res;
    }))));
  } else if (r.mode === 'navigate') {
    e.respondWith(fetch(r).catch(() => new Response(
      '<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">' +
      '<body style="font-family:system-ui;background:#17140f;color:#fff;display:grid;place-items:center;height:100vh;margin:0;text-align:center">' +
      '<div><h2>Sem conexão</h2><p style="color:#c9c2b0">Conecte-se à internet para ver o painel.</p></div>',
      { headers: { 'Content-Type': 'text/html; charset=utf-8' } })));
  }
});
"""


@cache_control(max_age=0, no_cache=True)
def service_worker(request):
    resp = HttpResponse(SW % {"static": settings.STATIC_URL if settings.STATIC_URL.startswith("/") else "/" + settings.STATIC_URL},
                        content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    return resp


@cache_control(max_age=3600)
def manifest(request):
    nome = getattr(settings, "LOJA_NOME", "Painel")
    return JsonResponse({
        "name": nome, "short_name": nome, "lang": "pt-BR",  # só o nome da loja, sem sufixo
        "start_url": "/inicio/", "scope": "/", "display": "standalone",
        "background_color": "#17140f", "theme_color": "#17140f",
        "icons": [
            {"src": static("dados/pwa/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("dados/pwa/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": static("dados/pwa/maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, content_type="application/manifest+json", json_dumps_params={"ensure_ascii": False})
