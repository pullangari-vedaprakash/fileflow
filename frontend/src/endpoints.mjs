export function endpoints(raw = 'http://localhost:58080/api') {
  const url = new URL(raw)
  const local = ['localhost','127.0.0.1','[::1]'].includes(url.hostname)
  if ((url.protocol !== 'https:' && !(local && url.protocol === 'http:')) ||
      url.username || url.password || url.search || url.hash) {
    throw new Error('Use an HTTPS API endpoint without credentials or query parameters')
  }
  const API_URL = url.href.replace(/\/$/, '')
  const WS_URL = API_URL.replace(/^http/, 'ws').replace(/\/api$/, '')
  return {API_URL, WS_URL}
}

