import { defineConfig, transformWithEsbuild } from 'vite';

export default defineConfig({
  envPrefix: 'REACT_APP_',
  server: { port: 3000, strictPort: true },
  build: { outDir: 'build', assetsDir: 'static' },
  plugins: [{
    name: 'existing-react-sources',
    enforce: 'pre',
    transform(code, id) {
      if (/\/src\/.*\.js$/.test(id)) {
        return transformWithEsbuild(code, id, { loader: 'jsx', jsx: 'automatic' });
      }
    }
  }],
  optimizeDeps: { esbuildOptions: { loader: { '.js': 'jsx' } } }
});
