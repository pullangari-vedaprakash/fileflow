import axios from 'axios';
import { endpoints } from './endpoints.mjs';

export const {API_URL, WS_URL} = endpoints(import.meta.env.REACT_APP_API_URL || undefined);
const api = axios.create({ baseURL: API_URL, withCredentials: true });
let access = null;
let pending;
export const setAccess = (token) => {
  access = token;
};
export const currentToken = () => access;
export function refresh() {
  if (!pending) {
    pending = axios
      .post(API_URL + '/auth/refresh', {}, { withCredentials: true })
      .then(({ data }) => {
        setAccess(data.access_token);
        return access;
      })
      .finally(() => {
        pending = null;
      });
  }
  return pending;
}
api.interceptors.request.use((config) => {
  if (access) config.headers.Authorization = 'Bearer ' + access;
  return config;
});
api.interceptors.response.use(
  (r) => r,
  async (error) => {
    const req = error.config;
    if (
      error.response?.status === 401 &&
      access &&
      !req.retried &&
      !['/auth/login', '/auth/register'].includes(req.url)
    ) {
      req.retried = true;
      try {
        if (req.headers.Authorization === 'Bearer ' + access) await refresh();
        return api(req);
      } catch {
        setAccess(null);
        window.location.assign('/login');
      }
    }
    throw error;
  },
);
export default api;
